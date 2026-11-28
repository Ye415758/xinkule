"""Export and compare directional policies on 41x41 swapped-seat fixtures."""
import argparse
from collections import defaultdict, Counter
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fixed_benchmark import fixed_case, fixed_maps, source_record
from head_to_head import Game, at_seat, practice_map, run_match
import arena
from league import POOL, frozen_spec
from matchup_benchmark import OPPONENTS
from match214_benchmark import PROXY, export_proxy
from next_benchmark import replace_once


BASELINE = "Python-Bends-Retain"
CONTROL = POOL / "versions" / BASELINE / f"{BASELINE}.py"
VARIANTS = {
    "Python-Diverse-Routes": ("varied-routes",),
    "Python-Precise-Risk": ("precise-risk",),
    "Python-Directional-Reply": ("directional-reply",),
}
RIVALS = (PROXY, "adaptive-center", "interior-anchors", "forcing-rival")
CONFIRMATION_RIVALS = ("boxer", "pressure-rival", "greedy", "Python-NoBait-CloseRace")


def export_policy(path, flags):
    source = CONTROL.read_text(encoding="utf-8")
    all_flags = ("bait", "bends", "retain", *flags)
    source = replace_once(source, "frozenset(('bait', 'bends', 'retain'))", f"frozenset({all_flags!r})")
    if "varied-routes" in flags:
        source = replace_once(source, "heaps = {d: [] for d in options}",
                              "heaps = {(d, long): [] for d in options for long in (False, True)}")
        source = replace_once(source, "heap = heaps[legs[0][0]]",
                              """long = turns >= 15
            heap = heaps[legs[0][0], long]
            if long:
                # Reserve candidates based on raw claim quality after risk discount.
                rough *= min(30, turns + 5)""")
    policy = Path(__file__).with_name("directional_policy.py").read_text(encoding="utf-8")
    path.write_text(source + "\n\n" + policy, encoding="utf-8")


def specs(root, variants):
    paths = {BASELINE: frozen_spec(BASELINE, root / BASELINE),
             RIVALS[-1]: (RIVALS[-1], "python", OPPONENTS[RIVALS[-1]])}
    proxy = root / f"{PROXY}.py"
    export_proxy(proxy)
    paths[PROXY] = PROXY, "python", str(proxy)
    core = CONTROL.read_text(encoding="utf-8")
    claim = core[core.index("    def _claim("):core.index("    def _route_value(")].rstrip()
    sparring = Path(__file__).with_name("directional_sparring.py").read_text(encoding="utf-8")
    for label, style in zip(RIVALS[1:3], ("adaptive", "anchors")):
        path = root / f"{label}.py"
        path.write_text(proxy.read_text(encoding="utf-8") + "\n\n" + sparring + "\n" + claim
                        + f"\n\n\nclass Strategy(CentralSparring):\n    style = {style!r}\n",
                        encoding="utf-8")
        paths[label] = label, "python", str(path)
    for label, features in variants.items():
        path = root / f"{label}.py"
        export_policy(path, features)
        paths[label] = label, "python", str(path)
    return paths


def match(job):
    row = run_match(job, track_experiment=True, track_territory=True, record_commands=True)
    if not row["completed"]:
        raise RuntimeError("incomplete game")
    game = Game(practice_map(row["seed"], row["profile"], row["size"]), max_turns=row["turns"])
    seat = row["seat"]
    streams = row["commands"]
    row["command_sha256"] = [hashlib.sha256(stream.encode("ascii")).hexdigest() for stream in streams]
    row["selected_routes"] = Counter(decision["rule"] for decision in row.pop("route_decisions")
                                     if decision["seat"] == seat)
    row.pop("timeline")
    before = 0
    lost_old = largest = 0
    last_change = [0] * len(game.owner)
    for pair in zip(*streams):
        old = game.owner.copy()
        events = game.step(pair)
        if any(event["t"] == "close" for event in events):
            now = game.score(seat) - game.score(1 - seat)
            if any(event["t"] == "close" and event["s"] != seat for event in events):
                largest = max(largest, before - now)
                lost_old += sum(a == seat and b == 1 - seat and game.turn - last_change[i] > 50
                                for i, (a, b) in enumerate(zip(old, game.owner)))
            before = now
            for i, (a, b) in enumerate(zip(old, game.owner)):
                if a != b:
                    last_change[i] = game.turn
        if game.turn == 150:
            row["checkpoints"][150] = [game.score(0), game.score(1)]
    if [game.score(i) for i in (0, 1)] != row["score"]:
        raise RuntimeError("command trace did not reproduce final score")
    row["largest_opposing_swing"] = largest
    row["old_land_lost"] = lost_old
    return row


def summarize(rows):
    control = {}
    totals = defaultdict(Counter)
    for r in rows:
        seat = r["seat"]
        name, rival = r["participants"][seat], r["participants"][1 - seat]
        key = r["seed"], seat, rival
        if name == BASELINE:
            control[key] = r
        base = control[key]
        for tag in (name, f"{name} vs {rival}"):
            total = totals[tag]
            total["games"] += 1
            total["wins"] += r["winner"] == seat
            total["control_wins"] += base["winner"] == seat
            for t in (100, 150, 200, 450, 600):
                now = r["checkpoints"].get(t, r["checkpoints"].get(str(t)))
                old = base["checkpoints"].get(t, base["checkpoints"].get(str(t)))
                if now is not None:
                    total[f"margin_delta_{t}"] += now[seat] - now[1 - seat] - old[seat] + old[1 - seat]
            total["old_land_delta"] += r["old_land_lost"] - base["old_land_lost"]
            total["largest_swing_delta"] += r["largest_opposing_swing"] - base["largest_opposing_swing"]
            total["down_delta"] += r["events"]["down"][seat] - base["events"]["down"][seat]
            total["trace_changed"] += r["command_sha256"][seat] != base["command_sha256"][seat]
            total["above_200ms"] += r["act_timing"][seat]["above_200ms"]
            for field, count in r["experiment"][seat].items():
                total[field] += count
    return {name: dict(counter) for name, counter in totals.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("development", "holdout", "confirmation"))
    parser.add_argument("--export-dir", type=Path, help="write standalone policies and sparring bots")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--variants", nargs="+", choices=(*VARIANTS, "combined"), default=tuple(VARIANTS))
    parser.add_argument("--combine", nargs="+", choices=tuple(VARIANTS))
    args = parser.parse_args()
    if args.turns < 1 or args.jobs < 1:
        parser.error("--turns and --jobs must be positive")
    variants = {name: VARIANTS[name] for name in args.variants if name != "combined"}
    if "combined" in args.variants:
        if not args.combine or len(set(args.combine)) < 2:
            parser.error("combined requires two or more independent variants")
        variants["Python-Directional-Combined"] = tuple(dict.fromkeys(
            flag for name in args.combine for flag in VARIANTS[name]))
    if args.export_dir:
        if args.suite or args.out:
            parser.error("--export-dir runs independently of --suite and --out")
        args.export_dir.mkdir(parents=True, exist_ok=False)
        specs(args.export_dir, variants)
        return
    if not args.suite or args.out is None:
        parser.error("use --suite and --out, or --export-dir")
    cases = {
        "development": [fixed_case(name) for name in fixed_maps()[:2]],
        "holdout": [fixed_case(name) for name in fixed_maps()[2:]],
        "confirmation": [(2835714860, "native", 41), (371185797, "native", 41)],
    }[args.suite]
    with TemporaryDirectory() as directory, args.out.open("x", encoding="utf-8") as sink:
        paths = specs(Path(directory), variants)
        rivals = CONFIRMATION_RIVALS if args.suite == "confirmation" else RIVALS
        for label in rivals:
            if label not in paths:
                paths[label] = ((label, "python", OPPONENTS[label]) if label in OPPONENTS
                                else frozen_spec(label, Path(directory) / label))
        jobs = [(args.suite, at_seat(paths[name], paths[rival], seat), seat, seed, profile,
                 args.turns, args.turns, 1.5, size)
                for name in (BASELINE, *variants) for seed, profile, size in cases
                for rival in rivals for seat in (0, 1)]
        print(json.dumps({"type": "setup", "cases": cases, "variants": variants,
                          "sources": {name: source_record(Path(arena.__file__ if spec[2] == "greedy" else spec[2]))
                                      for name, spec in paths.items() if name not in set(RIVALS) - set(rivals)},
                          "games": len(jobs)}), file=sink, flush=True)
        rows = []
        with ProcessPoolExecutor(max_workers=args.jobs) as workers:
            for row in workers.map(match, jobs):
                rows.append(row)
                print(json.dumps(row), file=sink, flush=True)
        print(json.dumps({"type": "summary", "results": summarize(rows)}), file=sink, flush=True)


if __name__ == "__main__":
    main()
