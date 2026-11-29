"""校准虚拟时钟：真实时钟下数 perf_counter 调用，得到每个策略的 秒/次，写入 lab/clock.json。

用法：python claude/lab/calibrate.py            # 校准 dev+holdout 全部对手与当前候选
      python claude/lab/calibrate.py --bots Python-Wave
方法：策略与自己对战 600 回合（native 地图），tick = 整局墙钟 / 时钟调用次数。
"""
import argparse
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter as real

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from lab import vclock, pool  # noqa: E402,F401


class Counting:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return real()


def calibrate_one(name):
    import arena
    import head_to_head
    from evaluate import resolve
    original = arena.load_strategy
    counters = []

    def load(n):
        cls = original(n)
        if n in ("sample", "greedy", "hunter"):
            return cls
        c = Counting()
        counters.append(c)
        vclock._patch_class(cls, c, vars(arena))
        return cls

    head_to_head.load_strategy = load
    path = resolve(name)
    label = Path(name).stem
    parts = [(label, "python", path), (label, "python", path)]
    t0 = real()
    head_to_head.run_match((label, parts, 0, 44, "native", 600, 600, 5.0))
    wall = real() - t0
    calls = sum(c.calls for c in counters)
    stem = Path(path).stem if Path(path).exists() else name
    return stem, (wall / calls if calls else None), calls, wall


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bots", nargs="*")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    names = args.bots or [n for p in ("dev", "holdout") for n, _ in pool.pool_entries(p)]
    names = list(dict.fromkeys(names + ([] if args.bots else [str(HERE.parent / "strategy.py")])))
    names = [n for n in names if n not in ("greedy", "hunter")]
    out = HERE / "clock.json"
    ticks = json.loads(out.read_text(encoding="utf-8-sig")) if out.exists() else {"default": 0.0005}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for stem, tick, calls, wall in ex.map(calibrate_one, names):
            print(f"{stem:36s} calls={calls:7d} wall={wall:6.1f}s tick={tick}")
            if tick:
                ticks[stem] = round(tick, 7)
    ticks["candidate"] = 0.0   # 候选的预算由 CLAUDE_OPS_LIMIT 决定，时钟冻结使其与机器速度无关
    out.write_text(json.dumps(ticks, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()



