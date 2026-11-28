"""Compare individual closure improvements and publish formal league rounds."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from directional_benchmark import match
from fixed_benchmark import fixed_case, source_record
from head_to_head import at_seat
from league import POOL, frozen_spec, league_lock, publish_evaluation
from matchup_benchmark import OPPONENTS
from next_benchmark import replace_once
from next_league import evaluate


BASELINES = ("Python-Directional-Reply", "Python-Directional-Combined")
FEATURES = ("escape", "intercept", "enclosure", "frontier")
SIGNALS = {"escape": ("dead_end_excluded",), "intercept": ("forced_cut", "cut_avoided"),
           "enclosure": ("enclosure_selected",), "frontier": ("frontier_changed_first",)}
SETUP = {
    "development": (("41x41-104729", "41x41-196613"), ("forcing-rival", "Python-Diverse-Routes")),
    "holdout": (("41x41-155921", "41x41-327673"), ("pressure-rival", "Python-NoBait-CloseRace")),
}
CANDIDATES = {f"{base}-{feature.title()}": (base, feature) for base in BASELINES for feature in FEATURES}


def export_policy(path, base, feature):
    source = (POOL / "versions" / base / f"{base}.py").read_text(encoding="utf-8")
    if feature == "escape":
        source = replace_once(source, "        if len(options) == 1 or best_survival",
                              """        options = self._filter_options(game, pos, options, remaining, start)
        if len(options) == 1 or best_survival""")
    policy = Path(__file__).with_name("closure_policy.py").read_text(encoding="utf-8")
    path.write_text(source + "\n\n" + policy + f"\n\nclass Strategy(ClosurePolicy):\n"
                    f"    experiment = {feature!r}\n", encoding="utf-8")


def build(root, candidates):
    paths = {name: root / f"{name}.py" for name in candidates}
    for name, path in paths.items():
        export_policy(path, *CANDIDATES[name])
    return paths


def summarize(rows):
    controls = {}
    totals = defaultdict(Counter)
    for row in rows:
        seat = row["seat"]
        name, rival = row["participants"][seat], row["participants"][1 - seat]
        base, feature = CANDIDATES.get(name, (name, None))
        key = base, rival, row["seed"], seat
        if feature is None:
            controls[key] = row
        control = controls[key]
        total = totals[name]
        total.update(games=1, wins=row["winner"] == seat, control_wins=control["winner"] == seat)
        total["net_delta"] += (row["score"][seat] - row["score"][1 - seat]
                               - control["score"][seat] + control["score"][1 - seat])
        total["downs_delta"] += row["events"]["down"][seat] - control["events"]["down"][seat]
        total["old_land_delta"] += row["old_land_lost"] - control["old_land_lost"]
        total["cuts_delta"] += row["events"]["cut"][1 - seat] - control["events"]["cut"][1 - seat]
        total["above_200ms"] += row["act_timing"][seat]["above_200ms"]
        total["max_us"] = max(total["max_us"], row["act_timing"][seat]["max_us"])
        total.update(row["experiment"][seat])
    return totals


def paired(args, root):
    maps, rivals = SETUP[args.suite]
    cases = [fixed_case(name) for name in maps]
    paths = {name: frozen_spec(name, root / name) for name in (*BASELINES, *rivals)
             if name not in OPPONENTS}
    paths.update({name: (name, "python", OPPONENTS[name]) for name in rivals if name in OPPONENTS})
    paths.update({name: (name, "python", str(path)) for name, path in build(root, CANDIDATES).items()})
    tasks = [(args.suite, at_seat(paths[name], paths[rival], seat), seat, seed, profile,
              600, 600, 1.5, size)
             for name in (*BASELINES, *CANDIDATES) for seed, profile, size in cases
             for rival in rivals for seat in (0, 1)]
    with args.out.open("x", encoding="utf-8") as log, ProcessPoolExecutor(max_workers=args.jobs) as pool:
        def record(row):
            print(json.dumps(row), file=log, flush=True)

        record({"type": "setup", "cases": cases, "games": len(tasks),
                "sources": {name: source_record(Path(spec[2])) for name, spec in paths.items()}})
        rows = []
        for row in pool.map(match, tasks):
            rows.append(row)
            record(row)
        record({"type": "summary", "results": summarize(rows)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=(*SETUP, "formal"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--candidates", nargs="+", choices=CANDIDATES)
    args = parser.parse_args()
    if args.suite == "formal":
        if not args.candidates:
            parser.error("formal requires candidates")
        for name in args.candidates:
            args.candidates = [name]
            args.reuse = ()
            with league_lock(), TemporaryDirectory(dir=POOL) as directory:
                evaluate(args, Path(directory), build_candidates=lambda root: build(root, [name]))
                publish_evaluation(name)
    else:
        if args.out is None:
            parser.error("paired tests require --out")
        with TemporaryDirectory() as directory:
            paired(args, Path(directory))


if __name__ == "__main__":
    main()
