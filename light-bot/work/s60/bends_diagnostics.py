"""Replay the archived Frontier losses or run a fresh paired screen."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from challenge_candidates import BENDS_CANDIDATES
from continuation_replay import act, record_branch
from head_to_head import PythonBot, at_seat, run_match
from league import POOL
from matchup_benchmark import export, fixed_search_source, paired_report, source_record
from s60_arena import Game
from wind_arena import REFERENCE_SOURCES, practice_map


BASELINE = POOL / "versions/Python-Bait-Bends/Python-Bait-Bends.py"
FRONTIER = POOL / "versions/Python-Frontier/strategy_frontier.py"


def replay(job):
    name, path, rival, seat, seed, profile, turns, size = job
    board = practice_map(seed, profile, size)
    game = Game(board, max_turns=turns)
    bots = [PythonBot(str(source), board, side, turns)
            for side, source in enumerate(at_seat(path, rival, seat))]
    row = record_branch(game, bots, seat, act(bots, game), all_events=True)
    return {"type": "replay", "candidate": name, "seat": seat, "size": size, "seed": seed, **row}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("replay", "screen"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--jobs", default=1, type=int)
    parser.add_argument("--fixed-search", action="store_true", help="disable wall-clock cutoffs in replay")
    args = parser.parse_args()
    if args.fixed_search and args.mode != "replay":
        parser.error("--fixed-search only applies to replay")
    with TemporaryDirectory() as temp, args.out.open("x", encoding="utf-8") as log:
        sources = {"escape": BASELINE}
        for name, features in BENDS_CANDIDATES.items():
            sources[name] = Path(temp) / f"{name}.py"
            export(sources[name], features)
        if args.mode == "replay":
            cases = [(3950963873, "vertical", 800, 30)]
            replay_rival = FRONTIER
            if args.fixed_search:
                sources = {name: fixed_search_source(path, Path(temp) / f"fixed-{name}.py")
                           for name, path in sources.items()}
                replay_rival = fixed_search_source(FRONTIER, Path(temp) / "fixed-frontier.py")
            jobs = [(name, path, replay_rival, seat, *case) for case in cases
                    for name, path in sources.items() for seat in (0, 1)]
            run = replay
        else:
            cases = [(914813325, "native", 600, 41), (4023706249, "horizontal", 600, 41)]
            rivals = {"Python-Frontier": FRONTIER, "forcing-rival": REFERENCE_SOURCES["forcing-rival"]}
            jobs = []
            for seed, profile, turns, size in cases:
                for rival, path in rivals.items():
                    for seat in (0, 1):
                        for name, source in sources.items():
                            participants = at_seat((name, "python", str(source)), (rival, "python", str(path)), seat)
                            jobs.append(("references", participants, seat, seed, profile, turns, turns, 1.5, size))
            run = partial(run_match, track_territory=True, track_experiment=True)

        def record(row):
            print(json.dumps(row), file=log, flush=True)

        record({"type": "setup", "cases": cases, "fixed_search": args.fixed_search,
                "sources": {n: source_record(p) for n, p in sources.items()}})
        with ProcessPoolExecutor(max_workers=args.jobs) as workers:
            rows = []
            for row in workers.map(run, jobs):
                rows.append(row)
                record({"type": "match", **row})
            if args.mode == "screen":
                record({"type": "summary", "results": paired_report(rows)})


if __name__ == "__main__":
    main()
