"""并行对局执行器：确定性时钟 + 断点续跑 + 按源码哈希失效的缓存。"""
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from lab import pool, vclock  # noqa: E402

RUNS = HERE / "runs"
CLOCK_FILE = HERE / "clock.json"
CFG_VERSION = 1          # 评测语义变化时递增，使旧缓存失效


def load_ticks():
    try:
        return json.loads(CLOCK_FILE.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {"default": 0.0005}


def display(name):
    return Path(name).stem if (os.sep in name or "/" in name or name.endswith(".py")) else name


def _init_worker(ticks, ops):
    if ops:
        os.environ["CLAUDE_OPS_LIMIT"] = str(ops)
    else:
        os.environ.pop("CLAUDE_OPS_LIMIT", None)
    from lab import vclock as vc
    vc.install_ticks(ticks)


def _play(task):
    import head_to_head
    from evaluate import resolve
    cand_path, label, opp, seed, profile, seat, turns = task
    opp_path = resolve(opp)
    cand = (label, "python", cand_path)
    other = (display(opp), "python", opp_path)
    parts = [cand, other] if seat == 0 else [other, cand]
    t0 = time.time()
    job = (display(opp), parts, seat, seed, profile, turns, turns, 5.0)
    res = head_to_head.run_match(job)
    me = seat
    t = res["act_timing"][me]
    ev = res["events"]
    return {
        "winner_is_me": None if res["winner"] is None else int(res["winner"] == me),
        "reason": res["reason"],
        "me_score": res["score"][me], "opp_score": res["score"][1 - me],
        "me_down": ev["down"][me], "opp_down": ev["down"][1 - me],
        "me_cut": ev["cut"][me], "opp_cut": ev["cut"][1 - me],
        "me_close": ev["close"][me], "opp_close": ev["close"][1 - me],
        "p95_ms": round(t["p95_us"] / 1000, 2), "max_ms": round(t["max_us"] / 1000, 2),
        "over200": t["above_200ms"],
        "checkpoints": {str(k): v[me] - v[1 - me] for k, v in res["checkpoints"].items()},
        "wall_s": round(time.time() - t0, 1),
    }


def _row(base, out):
    w = out["winner_is_me"]
    me, opp = out["me_score"], out["opp_score"]
    row = dict(base)
    row.update(out)
    row["win"] = 0.5 if w is None else float(w)
    row["margin"] = me - opp
    row["share"] = round((me - opp) / (me + opp), 4) if (me + opp) > 0 else 0.0
    return row


def run_stage(cand_path, label, stage, ops=3000, turns=600, workers=10, extra_games=None, quiet=False):
    """跑一个阶段；返回该候选在该阶段的全部有效行（含缓存）。"""
    RUNS.mkdir(exist_ok=True)
    out_file = RUNS / f"{label}.jsonl"
    cand_path = str(Path(cand_path).resolve())
    cand_sha = pool.file_sha(cand_path)
    games = extra_games if extra_games is not None else pool.stage_games(stage)
    sha_cache = {}

    def opp_sha(name):
        if name not in sha_cache:
            from evaluate import resolve
            p = resolve(name)
            sha_cache[name] = pool.file_sha(p) if Path(p).exists() else name
        return sha_cache[name]

    cfg = {"v": CFG_VERSION, "ops": ops, "turns": turns}
    cached = {}
    if out_file.exists():
        for line in out_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if r.get("cand_sha") == cand_sha and r.get("cfg") == cfg:
                    cached[r["key"]] = r
    todo, rows = [], []
    for name, group, seed, profile, seat in games:
        key = f"{stage}|{display(name)}|{profile}|{seed}|seat{seat}"
        base = {"key": key, "stage": stage, "label": label, "opponent": display(name), "group": group,
                "profile": profile, "seed": seed, "seat": seat, "cand_sha": cand_sha,
                "opp_sha": opp_sha(name), "cfg": cfg}
        if key in cached and cached[key].get("opp_sha") == base["opp_sha"]:
            rows.append(cached[key])
        else:
            todo.append((base, (cand_path, label, name, seed, profile, seat, turns)))
    if not quiet:
        print(f"[{label}/{stage}] 共 {len(games)} 局，缓存 {len(rows)}，待跑 {len(todo)}（{workers} 进程）", flush=True)
    if todo:
        ticks = load_ticks()
        ticks = dict(ticks)
        ticks["_candidates"] = [Path(cand_path).stem]
        done = 0
        t0 = time.time()
        with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker,
                                 initargs=(ticks, ops)) as ex, open(out_file, "a", encoding="utf-8") as fh:
            futs = {ex.submit(_play, task): base for base, task in todo}
            for fut in as_completed(futs):
                base = futs[fut]
                try:
                    row = _row(base, fut.result())
                except Exception as exc:  # 非法响应等：按技术判负处理并记录
                    row = dict(base, error=repr(exc)[:200], win=0.0, margin=-1000, share=-1.0, me_score=0,
                               opp_score=0, me_down=0, opp_down=0, p95_ms=0, max_ms=0, over200=0)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                rows.append(row)
                done += 1
                if not quiet:
                    print(f"  {done}/{len(todo)} {row['opponent']:28s} {row['profile']:15s} s{row['seat']} "
                          f"{'WIN ' if row['win'] == 1 else 'TIE ' if row['win'] == 0.5 else 'LOSS'} "
                          f"{row['me_score']}:{row['opp_score']} down={row['me_down']} max={row['max_ms']}ms "
                          f"[{int(time.time() - t0)}s]", flush=True)
    order = {f"{stage}|{display(n)}|{p}|{s}|seat{st}": i for i, (n, g, s, p, st) in enumerate(games)}
    rows.sort(key=lambda r: order.get(r["key"], 0))
    return rows



