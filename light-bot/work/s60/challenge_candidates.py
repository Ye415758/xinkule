"""Run independent six-bot challenges on shared league maps."""
import argparse
from collections import Counter
from functools import partial
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from league import POOL, at_seat, compile_driver, random_cases, run_match
from matchup_benchmark import FEATURES, FOLLOWUPS, export, source_record
from rule_benchmark import VARIANTS as RULE_VARIANTS

ROUTE_CANDIDATES = {
    "Python-Bait-Bends": ("bait", "bends"),
    "Python-Bait-Frontier": ("bait", "frontier"),
    "Python-Bait-Defense": ("bait", "long-defense"),
}

BENDS_CANDIDATES = {
    "Python-Bends-Commit": ("bait", "bends", "commit-safe"),
    "Python-Bends-Frontier": ("bait", "bends", "frontier"),
    "Python-Bends-Combined": ("bait", "bends", "frontier", "commit-safe"),
}


def report(rows, active, candidate):
    stats = {name: Counter(wins=0, losses=0, draws=0, margin=0, above_200ms=0)
             for name in (*active, candidate)}
    direct = {name: Counter(wins=0, losses=0, draws=0) for name in active}
    for row in rows:
        names = row["participants"]
        if any(name not in stats for name in names):
            continue
        for seat, name in enumerate(names):
            result = ("draws" if row["winner"] is None else
                      "wins" if row["winner"] == seat else "losses")
            stats[name][result] += 1
            stats[name]["margin"] += row["score"][seat] - row["score"][1 - seat]
            stats[name]["above_200ms"] += row["act_timing"][seat]["above_200ms"]
            if name == candidate:
                direct[names[1 - seat]][result] += 1
    assert all(sum(s[k] for k in ("wins", "losses", "draws")) == 36 for s in stats.values())
    rank = sorted(stats, key=lambda k: (stats[k]["wins"], k in active, stats[k]["margin"]), reverse=True)
    return {"rank": rank.index(candidate) + 1, "standings": {k: stats[k] for k in rank}, "direct": direct}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    suites = parser.add_mutually_exclusive_group()
    suites.add_argument("--route-tests", action="store_true")
    suites.add_argument("--bends-tests", action="store_true")
    suites.add_argument("--rule-tests", action="store_true")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    active = json.loads((POOL / "standings.json").read_text())["active"]
    candidates = {name: (name,) for name in FEATURES + FOLLOWUPS}
    if args.route_tests:
        candidates = ROUTE_CANDIDATES
    elif args.bends_tests:
        candidates = BENDS_CANDIDATES
    elif args.rule_tests:
        candidates = {"Python-Bends-Retain": RULE_VARIANTS["retention"],
                      "Python-Bends-NoBait": RULE_VARIANTS["no-bait"]}
    cases = random_cases(args.seed)
    with TemporaryDirectory() as temp, args.out.open("x", encoding="utf-8") as log:
        root = Path(temp)
        specs = {}
        sources = {}
        for name in active:
            directory = POOL / "versions" / name
            filename, mode = json.loads((directory / "spec.json").read_text())
            source = directory / filename
            sources[name] = source_record(source)
            if source.suffix == ".hpp":
                binary = compile_driver(source, root / name, mode, os.environ.get("CXX", "g++"), [])
                specs[name] = name, "cpp", str(binary)
            else:
                specs[name] = name, "python", str(source)
        for name in candidates:
            source = root / f"{name}.py"
            export(source, candidates[name])
            sources[name] = source_record(source)
            specs[name] = name, "python", str(source)

        def record(row):
            print(json.dumps(row), file=log, flush=True)

        record({"type": "setup", "active": active, "candidates": list(candidates), "features": candidates, "seed": args.seed,
                "cases": cases, "sources": sources})
        pairs = [*combinations(active, 2), *((c, a) for c in candidates for a in active)]
        jobs = [
            ("challenge", at_seat(specs[a], specs[b], seat), seat, seed, profile, turns, turns, 1.5, size)
            for a, b in pairs for seed, profile, turns, size in cases for seat in (0, 1)
        ]
        rows = []
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for row in pool.map(partial(run_match, track_experiment=args.route_tests or args.bends_tests or args.rule_tests), jobs):
                if not row["completed"]:
                    raise RuntimeError("incomplete challenge match")
                rows.append(row)
                record({"type": "match", **row})
        result = {name: report(rows, active, name) for name in candidates}
        record({"type": "summary", "results": result})


if __name__ == "__main__":
    main()
