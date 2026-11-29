"""v18 vs v21 锁步硬种子对照：验证 v21 确定性锁步破局是否降低死亡数/打破平局。

用法: python claude/lab/check_v21_lockstep.py [--workers N]
复现 gate_v18.log2 尾部的锁步局（raider native TIE 9:9 down=40 等），
用 head_to_head.run_match（经 runner._play）对 v18 与 v21 各跑一次，对比死亡数与比分。
默认 2 进程并行，与 smoke 一致，避免过度占用机器。
"""
import os
import sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed

os.environ.setdefault("CLAUDE_OPS_LIMIT", "3000")

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "work" / "s60", ROOT / "work", ROOT / "claude", ROOT / "claude" / "lab"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lab import runner  # noqa: E402

V18 = str(ROOT / "claude" / "versions" / "v18.py")
V21 = str(ROOT / "claude" / "versions" / "v21.py")
SMALLLOOP = str(ROOT / "claude" / "lab" / "archetypes" / "smallloop.py")
RAIDER = str(ROOT / "claude" / "lab" / "archetypes" / "raider.py")

# 硬种子：任务指定 + raider holdout native（pool.stage_maps("holdout", raider) 的前三枚 native）
CASES = [
    ("hunter", 1823015290, "native", 0),
    ("hunter", 1823015290, "native", 1),
    ("smallloop", 1218349879, "native", 0),
    ("smallloop", 1218349879, "native", 1),
    ("smallloop", 1495821963, "native", 0),
    ("raider", 1267789108, "native", 1),  # gate_v18.log2: TIE 9:9 down=40（锁步局）
    ("raider", 1267789108, "native", 0),  # gate_v18.log2: WIN 90:9 down=25
    ("raider", 342548993, "native", 0),   # gate_v18.log2: WIN 268:75 down=22（非锁步，v21 不得误触发）
]


def opp_spec(name):
    return {"hunter": "hunter", "smallloop": SMALLLOOP, "raider": RAIDER}[name]


def main():
    workers = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].lstrip("-").isdigit() else 2
    workers = max(1, min(workers, 8))
    ticks = dict(runner.load_ticks())
    ticks["_candidates"] = ["v18", "v21"]

    # 每个 (case × version) 一条任务；按 (case_index, version) 回填结果
    tasks = []
    for ci, (name, seed, profile, seat) in enumerate(CASES):
        opp = opp_spec(name)
        tasks.append((ci, 0, (V18, "v18", opp, seed, profile, seat, 600)))
        tasks.append((ci, 1, (V21, "v21", opp, seed, profile, seat, 600)))

    results = {}
    out_path = ROOT / "claude" / "lab" / "check_v21_lockstep.jsonl"
    with ProcessPoolExecutor(max_workers=workers, initializer=runner._init_worker,
                             initargs=(ticks, 3000)) as ex:
        futs = {ex.submit(runner._play, task): (ci, ver) for ci, ver, task in tasks}
        with open(out_path, "w", encoding="utf-8") as out:
            for fut in as_completed(futs):
                ci, ver = futs[fut]
                try:
                    results[(ci, ver)] = fut.result()
                except Exception as exc:  # noqa: BLE001
                    results[(ci, ver)] = {"error": repr(exc)[:120]}
                name, seed, profile, seat = CASES[ci]
                rec = results[(ci, ver)]
                out.write(f"{ver}\t{name}\t{seed}\t{profile}\t{seat}\t{rec!r}\n")
                out.flush()
                print(f"[done] {'v18' if ver == 0 else 'v21'} {name:10s} {seed:10d} s{seat} -> "
                      f"{rec.get('me_down') if isinstance(rec, dict) else rec}",
                      flush=True)

    print()
    hdr = (f"{'opponent':10s} {'seed':>10s} {'s':>1s} | "
           f"{'v18 down':>7s} {'v18 score':>9s} | "
           f"{'v21 down':>7s} {'v21 score':>9s} | d_down")
    print(hdr)
    print("-" * len(hdr))
    for ci, (name, seed, profile, seat) in enumerate(CASES):
        a, b = results.get((ci, 0)), results.get((ci, 1))
        if a is None or b is None or "error" in a or "error" in b:
            print(f"{name:10s} {seed:10d} {seat:1d} | ERROR "
                  f"v18={a and a.get('error')} v21={b and b.get('error')}")
            continue
        dd = b["me_down"] - a["me_down"]
        note = ""
        if a["me_score"] == a["opp_score"] and b["me_score"] != b["opp_score"]:
            note = "  <-- v21 broke tie"
        elif a["me_score"] == a["opp_score"] and b["me_score"] == b["opp_score"]:
            note = "  (still tie)"
        print(f"{name:10s} {seed:10d} {seat:1d} | "
              f"{a['me_down']:7d} {a['me_score']:4d}:{a['opp_score']:<4d} | "
              f"{b['me_down']:7d} {b['me_score']:4d}:{b['opp_score']:<4d} | {dd:+d}{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
