"""Compare individual rule changes with frozen Bait-Bends."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from head_to_head import at_seat, run_match
from league import POOL
from matchup_benchmark import export, fixed_search_source, paired_report, source_record
from wind_arena import REFERENCE_SOURCES


VARIANTS = {
    "gap": ("bait", "bends", "gaps"),
    "wind-close": ("bait", "bends", "wind-close"),
    "retention": ("bait", "bends", "retain"),
    "wind-timing": ("bait", "bends", "wind-timing"),
    "sync-close": ("bait", "bends", "sync"),
    "steal-landing": ("bait", "bends", "landing"),
    "continuity": ("bait", "bends", "commit-safe"),
    "no-bait": ("bends",),
}
BASE = POOL / "versions/Python-Bait-Bends/Python-Bait-Bends.py"
FRONTIER = POOL / "versions/Python-Frontier/strategy_frontier.py"
CASES = {
    "history": ((352953824, "vertical", 600, 25), (198061603, "native", 600, 35)),
    "fresh": ((608531917, "vertical", 600, 41), (3902100453, "native", 600, 41)),
    "holdout": ((679922514, "horizontal", 600, 41), (891079276, "native", 600, 41)),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=CASES)
    parser.add_argument("--variants", choices=VARIANTS, nargs="+", default=tuple(VARIANTS))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--fixed-search", action="store_true", help="diagnose without wall-clock cutoffs")
    args = parser.parse_args()
    if args.jobs < 1 or len(set(args.variants)) != len(args.variants):
        parser.error("use positive workers and distinct variants")
    historic = args.suite == "history"
    rivals = {"Python-Frontier": FRONTIER}
    if not historic:
        rivals["forcing-rival"] = Path(REFERENCE_SOURCES["forcing-rival"])
    with TemporaryDirectory() as tmp, args.out.open("x", encoding="utf-8") as out:
        sources = {"escape": BASE}
        for name in args.variants:
            path = Path(tmp) / f"{name}.py"
            export(path, VARIANTS[name])
            sources[name] = path

        if args.fixed_search:
            sources = {name: fixed_search_source(path, Path(tmp) / f"fixed-{name}.py")
                       for name, path in sources.items()}
            rivals = {name: fixed_search_source(path, Path(tmp) / f"fixed-rival-{name}.py")
                      for name, path in rivals.items()}

        def emit(row):
            print(json.dumps(row), file=out, flush=True)

        metadata = {key: source_record(path) for key, path in (sources | rivals).items()}
        emit({"type": "setup", "suite": args.suite, "cases": CASES[args.suite],
              "fixed_search": args.fixed_search, "hashes": metadata})
        jobs = []
        for seed, profile, turns, size in CASES[args.suite]:
            for rival, rival_file in rivals.items():
                for seat in ((0,) if historic else (0, 1)):
                    for name, path in sources.items():
                        participants = at_seat((name, "python", str(path)), (rival, "python", str(rival_file)), seat)
                        jobs.append(("references", participants, seat, seed, profile, turns, turns, 1.5, size))
        run = partial(run_match, track_territory=True, track_experiment=True, record_commands=historic)
        rows = []
        with ProcessPoolExecutor(max_workers=args.jobs) as workers:
            for row in workers.map(run, jobs):
                if not row["completed"]:
                    raise RuntimeError("benchmark game incomplete")
                rows.append(row)
                emit({"type": "match", **row})
        results = paired_report(rows)
        emit({"type": "summary", "results": results})
        for name in args.variants:
            print(name, results[name])


if __name__ == "__main__":
    main()
