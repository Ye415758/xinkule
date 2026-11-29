"""固定测试集基准：候选策略 vs 对手，双座位，逐局写入 JSONL。

用法：
  CLAUDE_OPS_LIMIT=<N> python3 claude/bench.py --candidate claude/versions/v15.py \
      --label v15 --suite full --out claude/bench/v15.jsonl

- 候选策略设置 CLAUDE_OPS_LIMIT 时使用确定性预算（只由候选评估次数决定，与时钟无关）。
- 对手（榜首 Python-Directional-Combined）仍使用其自带的时间预算，因此存在对手侧噪声。
- 每局以 (对手, 地图, 座位) 作为稳定键，便于 compare.py 做成对比较。
- suite=screen：4 张图 × 2 座位 = 8 局；suite=full：9 张图 × 2 座位 = 18 局。
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(HERE), str(ROOT / "work" / "s60"), str(ROOT / "work")]

from head_to_head import run_match  # noqa: E402
from evaluate import resolve  # noqa: E402

OPPONENT = "Python-Directional-Combined"

SUITES = {
    # 普通随机图 + 三张压力图（来自正式联赛）
    "full": [
        ("42", "native"), ("43", "native"), ("44", "native"),
        ("45", "native"), ("46", "native"), ("47", "native"),
        ("604137313", "wind-teeth"), ("1490843597", "broken-gates"),
        ("2429264768", "nested-chambers"),
    ],
    "screen": [
        ("42", "native"), ("43", "native"),
        ("604137313", "wind-teeth"), ("2429264768", "nested-chambers"),
    ],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--suite", choices=sorted(SUITES), default="screen")
    ap.add_argument("--opponent", default=OPPONENT)
    ap.add_argument("--turns", type=int, default=600)
    ap.add_argument("--only", default="", help="只跑键包含该子串的局，用于分批执行")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    cand_path = str(Path(args.candidate).resolve())
    cand = (args.label, "python", cand_path)
    opp = (args.opponent, "python", resolve(args.opponent))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    done = set()
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            if line.strip():
                done.add(json.loads(line)["key"])

    with open(out, "a", encoding="utf-8") as fh:
        for seed, profile in SUITES[args.suite]:
            for seat in (0, 1):
                key = f"{args.opponent}|{profile}|{seed}|seat{seat}"
                if key in done or (args.only and args.only not in key):
                    continue
                parts = [cand, opp] if seat == 0 else [opp, cand]
                job = (args.opponent, parts, seat, int(seed), profile, args.turns, args.turns, 5.0)
                res = run_match(job)
                me = seat
                t = res["act_timing"][me]
                row = {
                    "key": key,
                    "label": args.label,
                    "opponent": args.opponent,
                    "profile": profile,
                    "seed": int(seed),
                    "seat": seat,
                    "win": int(res["winner"] == me),
                    "loss": int(res["winner"] is not None and res["winner"] != me),
                    "me_score": res["score"][me],
                    "opp_score": res["score"][1 - me],
                    "margin": res["score"][me] - res["score"][1 - me],
                    "me_down": res["events"]["down"][me],
                    "opp_down": res["events"]["down"][1 - me],
                    "p95_ms": round(t["p95_us"] / 1000, 2),
                    "max_ms": round(t["max_us"] / 1000, 2),
                    "ops_limit": os.environ.get("CLAUDE_OPS_LIMIT", ""),
                }
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                print(f"{key:58s} {'WIN ' if row['win'] else 'LOSS' if row['loss'] else 'TIE '} "
                      f"{row['me_score']}:{row['opp_score']} margin={row['margin']:+d} "
                      f"max={row['max_ms']}ms", flush=True)


if __name__ == "__main__":
    main()
