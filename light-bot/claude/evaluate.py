"""对照评测：候选策略与指定对手在同一批地图上换座对战。

用法：
  python3 claude/evaluate.py --candidate claude/strategy.py \
      --opponents Python-Directional-Combined greedy --maps 604137313:wind-teeth 42:native \
      --turns 600 --out /tmp/x.jsonl
对手可写现役版本名（自动定位 versions/ 下的源码）、greedy/hunter/sample，或策略文件路径。
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "work" / "s60"))
sys.path.insert(0, str(ROOT / "work"))

from head_to_head import run_match  # noqa: E402

VERSIONS = ROOT / "output" / "bot_league" / "versions"


def resolve(name):
    if name in ("greedy", "hunter", "sample", "former", "boxer", "pressure-rival", "forcing-rival"):
        return name
    folder = VERSIONS / name
    if folder.is_dir():
        py = sorted(folder.glob("*.py"))
        if py:
            return str(py[0])
        raise SystemExit(f"{name} is a C++ version; not supported here")
    return str(Path(name).resolve())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", default=str(HERE / "strategy.py"))
    ap.add_argument("--label", default="claude")
    ap.add_argument("--opponents", nargs="+", required=True)
    ap.add_argument("--maps", nargs="+", required=True, help="seed:profile")
    ap.add_argument("--seats", nargs="+", type=int, default=[0, 1])
    ap.add_argument("--turns", type=int, default=600)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    cand = (args.label, "python", str(Path(args.candidate).resolve()))
    rows = []
    with open(args.out, "a", encoding="utf-8") as fh:
        for opp in args.opponents:
            other = (opp, "python", resolve(opp))
            for spec in args.maps:
                seed, profile = spec.split(":")
                for seat in args.seats:
                    parts = [cand, other] if seat == 0 else [other, cand]
                    job = (opp, parts, seat, int(seed), profile, args.turns, args.turns, 5.0)
                    row = run_match(job)
                    me = seat
                    row["me"] = me
                    row["margin"] = row["score"][me] - row["score"][1 - me]
                    rows.append(row)
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                    fh.flush()
                    t = row["act_timing"][me]
                    print(f"{opp:30s} {profile:16s} seat={seat} "
                          f"{'WIN ' if row['winner'] == me else 'LOSS' if row['winner'] is not None else 'TIE '} "
                          f"score={row['score'][me]}:{row['score'][1-me]} "
                          f"down={row['events']['down'][me]}:{row['events']['down'][1-me]} "
                          f"cut={row['events']['cut'][me]}:{row['events']['cut'][1-me]} "
                          f"p95={t['p95_us']/1000:.1f}ms max={t['max_us']/1000:.1f}ms",
                          flush=True)
    wins = sum(r["winner"] == r["me"] for r in rows)
    losses = sum(r["winner"] is not None and r["winner"] != r["me"] for r in rows)
    print(json.dumps({"games": len(rows), "wins": wins, "losses": losses,
                      "margin": sum(r["margin"] for r in rows),
                      "max_ms": max(r["act_timing"][r["me"]]["max_us"] for r in rows) / 1000}))


if __name__ == "__main__":
    main()
