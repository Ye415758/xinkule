"""v18 vs v20 终局保地对照：跑分析报告里 3 个"t450 领先、t600 输"的硬种子。

用法: python claude/lab/check_v20_endgame.py [--workers 2] [--ops 3000]
结果通过 runner.run_stage 缓存到 claude/lab/runs/<label>.jsonl（stage=endgame），重复运行直接读缓存。
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from lab import runner  # noqa: E402

# (opponent, group, seed, profile, seat) —— 来自 analysis_2026-11-29.md 第 3 节
HARD_SEEDS = [
    ("Python-Directional-Reply-Escape", "lineage", 544593162, "native", 0),
    ("Python-Diverse-Routes", "lineage", 156138175, "broken-gates", 1),
    ("Python-Directional-Combined", "lineage", 1688745181, "native", 1),
]
CANDS = [("v18", ROOT / "claude" / "versions" / "v18.py"),
         ("v20", ROOT / "claude" / "versions" / "v20.py")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--ops", type=int, default=3000)
    a = ap.parse_args()
    rows = {}
    for name, path in CANDS:
        out = runner.run_stage(str(path), f"{name}-endgame-check", "endgame", ops=a.ops,
                               workers=a.workers, extra_games=HARD_SEEDS)
        for r in out:
            rows[(name, r["opponent"], r["seed"], r["seat"])] = r

    hdr = f"{'对手':34s} {'profile':13s} {'seed':>11s} st  ver   结果  比分        t300   t450   t600  Δ450→600  down  close(me/opp)"
    print()
    print(hdr)
    print("-" * len(hdr))
    summary = {}
    for opp, _, seed, profile, seat in HARD_SEEDS:
        for name, _ in CANDS:
            r = rows.get((name, opp, seed, seat))
            if r is None or r.get("error"):
                print(f"{opp:34s} {profile:13s} {seed:>11d} {seat}   {name}  ERROR {r and r.get('error')}")
                continue
            cp = {int(k): v for k, v in r["checkpoints"].items()}
            d300, d450, d600 = cp.get(300), cp.get(450), cp.get(600)
            drop = d600 - d450
            res = "WIN " if r["win"] == 1 else "TIE " if r["win"] == 0.5 else "LOSS"
            print(f"{opp:34s} {profile:13s} {seed:>11d} {seat}   {name}  {res}  "
                  f"{r['me_score']:4d}:{r['opp_score']:<4d}  {d300:+5d}  {d450:+5d}  {d600:+5d}  {drop:+8d}  "
                  f"{r['me_down']:4d}  {r['me_close']}/{r['opp_close']}")
            summary.setdefault(name, []).append(drop)
    print()
    for name, drops in summary.items():
        print(f"{name}: t450→t600 跌幅 {drops}  均值 {sum(drops) / len(drops):+.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
