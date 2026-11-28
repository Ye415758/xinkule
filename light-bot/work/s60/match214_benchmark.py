"""Export the Match-214 sparring proxy and run matched policy comparisons."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fixed_benchmark import fixed_case, source_record
from head_to_head import Game, at_seat, practice_map, run_match
from league import POOL, ROOT, frozen_spec
from next_benchmark import replace_once


PROXY = "Python-Match214-Proxy"
BASELINE = "Python-Bends-NoBait"
SINGLES = {
    "Python-Match214-Defense": ("long-defense",),
    "Python-Match214-Zone": ("danger-zone",),
    "Python-Match214-Gradient": ("mid-gradient",),
    "Python-Match214-Expansion": ("second-expansion",),
}


def export_proxy(path):
    source = (ROOT / "output" / "strategy.py").read_text(encoding="utf-8")
    for old, new in (
        ("from collections import deque", "from collections import Counter, deque"),
        ("THREAT_HORIZON = 30", "THREAT_HORIZON = 42"),
        ("SEARCH_SECONDS = 0.048", "SEARCH_SECONDS = 0.013"),
        ("12, 15, 18}", "12, 15, 18, 21, 24}"),
    ):
        source = replace_once(source, old, new)
    planner_start = source.index("    def _find_routes(")
    planner_end = source.index("    def _area_prefix(", planner_start)
    planner = source[planner_start:planner_end].replace("min(18,", "min(24,")
    planner = planner.replace("self._runs(pos, d, home, trail, min(24, limit))",
                              "iter(self._large_runs(pos, d, home, trail, min(24, limit)))")
    planner = planner.replace("self._runs(p, side_dir, home, marks, min(24, limit - a))",
                              "self._large_runs(p, side_dir, home, marks, min(24, limit - a))")
    source = source[:planner_start] + planner + source[planner_end:]
    path.write_text(source + "\n\n" + Path(__file__).with_name("large_loop_proxy.py").read_text(),
                    encoding="utf-8")


def archive_match(job):
    is_proxy_profile = job[0] == "profile"
    has_proxy = any(name == PROXY for name, _, _ in job[1])
    row = run_match(job, track_experiment=True, track_territory=not is_proxy_profile,
                    record_commands=has_proxy)
    if has_proxy:
        proxy_seat = row["participants"].index(PROXY)
        row["proxy_closures"] = [
            {"turn": frame["turn"], **event, "score": frame["score"]}
            for frame in row.pop("timeline")
            for event in frame["events"]
            if event["t"] == "close" and event["s"] == proxy_seat
        ]
        streams = row.pop("commands")
        row["command_sha256"] = [hashlib.sha256(commands.encode("ascii")).hexdigest()
                                 for commands in streams]
        row.pop("route_decisions")
        if job[0] == "holdout":
            annotate_proxy_trace(row, streams, proxy_seat)
    if not row["completed"]:
        raise RuntimeError("incomplete match")
    return row


def annotate_proxy_trace(row, streams, seat):
    board = practice_map(row["seed"], row["profile"], row["size"])
    game = Game(board, max_turns=row["turns"])
    previous_speed = None
    speed_changes = 0
    acquisitions = {}
    for turn, pair in enumerate(zip(*streams), 1):
        beam = game.beams[seat]
        if beam.alive:
            speed = board.move_steps(beam.x, beam.y)
            speed_changes += previous_speed is not None and speed != previous_speed
            previous_speed = speed
        else:
            previous_speed = None
        previous_owner = game.owner.copy()
        events = game.step(pair)
        if any(event["t"] == "close" and event["s"] == seat for event in events):
            acquisitions[turn] = sum(old != seat and new == seat
                                     for old, new in zip(previous_owner, game.owner))
    if [game.score(0), game.score(1)] != row["score"]:
        raise RuntimeError("proxy command trace did not reproduce the score")
    for event in row["proxy_closures"]:
        event["turn_acquisitions"] = acquisitions[event["turn"]]
    row["proxy_speed_changes"] = speed_changes


def specs_for(root):
    proxy = root / f"{PROXY}.py"
    export_proxy(proxy)
    lineup = json.loads((POOL / "standings.json").read_text())["active"]
    specs = {name: frozen_spec(name, root / name)
             for name in dict.fromkeys([*lineup, "S53", "S54", "S60-original"])}
    specs[PROXY] = PROXY, "python", str(proxy)
    return specs, lineup


def run(args, root):
    specs, lineup = specs_for(root)
    if args.group == "profile":
        cases = ((225037, "native", 41), (1473916705, "native", 41),
                 (3427991756, "native", 41))
        pairs = [(PROXY, opponent, *case) for case in cases for opponent in lineup]
    else:
        from match214_candidates import export_candidate

        variants = args.candidates or list(SINGLES)
        for name in variants:
            path = root / f"{name}.py"
            export_candidate(path, args.features if name == args.combined else SINGLES[name])
            specs[name] = name, "python", str(path)
        cases = ((225037, "native", 41), fixed_case("41x41-155921"), fixed_case("41x41-196613"))
        pairs = [(name, PROXY, *case) for name in (BASELINE, *variants) for case in cases]
        pairs += [(name, opponent, *case) for name in (BASELINE, *variants)
                  for opponent in ("S53", "S54", "S60-original") for case in cases[1:]]
        if args.group == "holdout":
            pairs = [(name, opponent, seed, "native", 41) for name in (BASELINE, *variants)
                     for seed, opponent in ((863157191, PROXY), (1536087331, PROXY),
                                            (1285113062, "S53"), (23441299, "S54"))]
    jobs = [(args.group, at_seat(specs[a], specs[b], seat), seat, seed, profile,
             600, 600, 1.5, size) for a, b, seed, profile, size in pairs for seat in (0, 1)]
    with args.out.open("x", encoding="utf-8") as sink:
        used = dict.fromkeys(name for a, b, *_ in pairs for name in (a, b))
        sources = {name: source_record(Path(specs[name][2])) for name in used
                   if specs[name][1] == "python"}
        sources.update({name: {path.name: source_record(path) for path in sorted(
            (POOL / "versions" / name).glob("*.hpp"))} for name in used if specs[name][1] == "cpp"})
        print(json.dumps({"type": "setup", "sources": sources,
                          "expected_games": len(jobs)}), file=sink, flush=True)
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for row in pool.map(archive_match, jobs):
                print(json.dumps(row), file=sink, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("profile", "screen", "holdout", "formal"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--candidates", nargs="+")
    parser.add_argument("--combined", default="Python-Match214-Combined")
    parser.add_argument("--features", nargs="+", choices=[feature for flags in SINGLES.values()
                                                         for feature in flags])
    parser.add_argument("--reuse", nargs="*", default=())
    args = parser.parse_args()
    valid = {*SINGLES, args.combined, PROXY}
    if args.candidates and any(name not in valid for name in args.candidates):
        parser.error("unknown candidate")
    if args.candidates and args.combined in args.candidates and not args.features:
        parser.error("the combined candidate requires --features")
    if args.group == "formal":
        if not args.candidates:
            parser.error("formal evaluation requires --candidates")
        from league import league_lock
        from match214_candidates import export_candidate
        from next_league import evaluate

        def build_candidates(root):
            paths = {name: root / f"{name}.py" for name in args.candidates}
            for name, path in paths.items():
                if name == PROXY:
                    export_proxy(path)
                else:
                    export_candidate(path, args.features if name == args.combined else SINGLES[name])
            return paths

        with league_lock(), TemporaryDirectory(dir=POOL) as directory:
            evaluate(args, Path(directory), build_candidates=build_candidates)
        return
    if args.out is None:
        parser.error("--out is required for paired tests")
    if args.group != "profile" and PROXY in (args.candidates or ()):
        parser.error("the proxy is already a sparring partner in paired tests")
    with TemporaryDirectory() as directory:
        root = args.export or Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        run(args, root)


if __name__ == "__main__":
    main()
