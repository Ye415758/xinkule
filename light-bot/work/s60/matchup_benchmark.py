"""Export standalone matchup candidates and run matched, swapped-seat comparisons."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fixed_benchmark import fixed_case, source_record
from head_to_head import at_seat, margin, run_match
from s60_arena import ROOT
from wind_arena import REFERENCE_SOURCES


FEATURES = ("opening", "bait", "frontier", "reset")
FOLLOWUPS = ("first-circle", "two-circles", "trail-timing", "protect-lead")
BASELINE = ROOT / "output/bot_league/versions/Python-Escape/strategy_escape.py"
CORE = ROOT / "output/strategy_escape.py"
EXTENSION = Path(__file__).with_name("matchup_strategy.py")
CONTINUATION = Path(__file__).with_name("continuation_strategy.py")
ROUTE_EXTENSION = Path(__file__).with_name("route_strategy.py")
OPPONENTS = {**REFERENCE_SOURCES, "greedy": "greedy"}


def export(path, features):
    source = CORE.read_text(encoding="utf-8")
    source += "\n\n" + EXTENSION.read_text(encoding="utf-8")
    parent = "MatchupStrategy"
    if set(features).intersection(FOLLOWUPS):
        source += "\n\n" + CONTINUATION.read_text(encoding="utf-8")
        parent = "ContinuationStrategy"
    if set(features).intersection(("bends", "long-defense")):
        source += "\n\n" + ROUTE_EXTENSION.read_text(encoding="utf-8")
        parent = "RouteStrategy"
    if "commit-safe" in features:
        source += "\n\n" + Path(__file__).with_name("route_commitment.py").read_text(encoding="utf-8")
        parent = "CommitmentStrategy"
    if set(features).intersection(("gaps", "wind-close", "wind-timing", "retain", "sync", "landing")):
        source += "\n\n" + CONTINUATION.read_text(encoding="utf-8")
        source += "\n\n" + Path(__file__).with_name("rule_strategy.py").read_text(encoding="utf-8")
        parent = "RuleStrategy"
    source += f"\n\nclass Strategy({parent}):\n    features = frozenset({tuple(features)!r})\n"
    path.write_text(source, encoding="utf-8")


def fixed_search_source(source, destination):
    # Keep explicit expansion limits. Remove wall-clock cutoffs inside each
    # strategy so this comparison can isolate decisions from CPU scheduling.
    body = Path(source).read_text(encoding="utf-8")
    destination.write_text(body + "\n\nperf_counter = lambda: 0.0\n", encoding="utf-8")
    return destination


def paired_report(rows):
    controls = {}
    results = defaultdict(Counter)
    counters = defaultdict(Counter)
    for row in rows:
        seat = row["seat"]
        name, rival = row["participants"][seat], row["participants"][1 - seat]
        key = row["size"], row["seed"], row["profile"], rival, seat
        if name == "escape":
            controls[key] = row
            continue
        base = controls[key]
        for group in (name, f"{name} vs {rival}"):
            result = results[group]
            result["games"] += 1
            result["wins"] += row["winner"] == seat
            result["escape_wins"] += base["winner"] == seat
            result["draws"] += row["winner"] is None
            result["escape_draws"] += base["winner"] is None
            result["margin_delta"] += margin(row, seat) - margin(base, seat)
            for turn, scores in row["checkpoints"].items():
                previous = base["checkpoints"][turn]
                result[f"margin_delta_{turn}"] += scores[seat] - scores[1 - seat] - previous[seat] + previous[1 - seat]
                result[f"front_delta_{turn}"] += row["front"][turn][seat] - base["front"][turn][seat]
            for event in ("cut", "down"):
                result[f"{event}_delta"] += row["events"][event][seat] - base["events"][event][seat]
            result["max_us"] = max(result["max_us"], row["act_timing"][seat]["max_us"])
            result["over_200ms"] += row["act_timing"][seat]["above_200ms"]
            result["escape_over_200ms"] += base["act_timing"][seat]["above_200ms"]
            for key in ("owned", "eligible"):
                for prefix, match in (("", row), ("escape_", base)):
                    result[f"{prefix}retention25_{key}"] += match["territory"][seat]["retention"]["25"][key]
            counters[group].update(row["experiment"][seat])
    return {key: {**stats, "triggers": dict(counters[key])} for key, stats in results.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", nargs="+", default=FEATURES,
                        help="each argument is a feature or a + separated combination")
    parser.add_argument("--cases", choices=("screen", "holdout", "fresh"), default="screen")
    parser.add_argument("--opponents", choices=OPPONENTS, nargs="+", default=tuple(OPPONENTS))
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--fixed-search", action="store_true", help="diagnostic without wall-clock search cutoffs")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--export", type=Path, help="write one standalone Python variant and exit")
    args = parser.parse_args()
    variants = {name: name.split("+") for name in args.variants}
    if (len(variants) != len(args.variants)
            or any(set(features) - set(FEATURES + FOLLOWUPS) or len(features) != len(set(features))
                   for features in variants.values())):
        parser.error("provide distinct features from " + ", ".join(FEATURES + FOLLOWUPS))
    if args.export:
        if len(variants) != 1:
            parser.error("--export requires one variant")
        export(args.export, next(iter(variants.values())))
        return
    if args.out is None or args.jobs < 1 or not 1 <= args.turns <= 600:
        parser.error("provide --out, positive --jobs and --turns between 1 and 600")
    if len(set(args.opponents)) != len(args.opponents):
        parser.error("provide each opponent once")

    cases = {
        "screen": [fixed_case("41x41-104729"), fixed_case("41x41-130363")],
        "holdout": [(2183145949, "vertical", 41), (3382639701, "native", 41)],
        "fresh": [(1674031861, "horizontal", 41), (2026113037, "vertical", 41)],
    }[args.cases]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temp, args.out.open("x", encoding="utf-8") as log:
        paths = {"escape": BASELINE}
        rivals = {name: OPPONENTS[name] for name in args.opponents}
        for name, features in variants.items():
            paths[name] = Path(temp) / f"{name}.py"
            export(paths[name], features)
        if args.fixed_search:
            paths = {name: fixed_search_source(source, Path(temp) / f"fixed-{name}.py")
                     for name, source in paths.items()}
            rivals = {name: (source if name == "greedy" else
                             fixed_search_source(source, Path(temp) / f"fixed-rival-{name}.py"))
                      for name, source in rivals.items()}
        sources = {"escape": source_record(BASELINE), "core": source_record(CORE),
                   "extension": source_record(EXTENSION)}
        if any(set(features).intersection(FOLLOWUPS) for features in variants.values()):
            sources["continuation"] = source_record(CONTINUATION)
        sources.update({name: source_record(Path(path)) for name, path in REFERENCE_SOURCES.items()})
        sources["greedy"] = source_record(ROOT / "work/arena.py")

        def record(data):
            print(json.dumps(data, ensure_ascii=False), file=log, flush=True)

        record({"type": "setup", "cases": cases, "turns": args.turns, "variants": variants,
                "sources": sources, "opponents": args.opponents, "fixed_search": args.fixed_search})
        jobs = []
        for seed, profile, size in cases:
            for name, path in rivals.items():
                rival = (name, "python", str(path))
                for seat in (0, 1):
                    for label, candidate_path in paths.items():
                        participants = at_seat((label, "python", str(candidate_path)), rival, seat)
                        # Screening uses a prefix of the normal 600-turn policy.
                        jobs.append(("matchup", participants, seat, seed, profile,
                                     600, args.turns, 1.5, size))
        rows = []
        run = partial(run_match, track_territory=True, track_experiment=True)
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for row in pool.map(run, jobs, chunksize=1):
                if row["turns"] != args.turns or (args.turns == 600 and not row["completed"]):
                    raise RuntimeError("incomplete benchmark match")
                rows.append(row)
                record({"type": "match", **row})
        summary = paired_report(rows)
        record({"type": "summary", "results": summary})
        print(json.dumps({key: summary[key] for key in variants}, indent=2))


if __name__ == "__main__":
    main()
