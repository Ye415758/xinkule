"""Revisit the two archived S53 maps with move and scoring traces."""
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from challenge_candidates import ROUTE_CANDIDATES
from continuation_replay import act, record_branch
from head_to_head import at_seat, make_bot
from league import POOL, compile_driver
from matchup_benchmark import export, source_record
from s60_arena import Game
from wind_arena import practice_map


def replay(job):
    name, source, binary, seat, seed, profile, turns, size = job
    board = practice_map(seed, profile, size)
    game = Game(board, max_turns=turns)
    specs = at_seat((name, "python", source), ("S53", "cpp", binary), seat)
    with ExitStack() as handles:
        bots = [make_bot(spec, board, s, turns, 1.5, handles) for s, spec in enumerate(specs)]
        result = record_branch(game, bots, seat, act(bots, game), all_events=True)
    return {"type": "replay", "candidate": name, "seat": seat, "seed": seed,
            "profile": profile, "size": size, "turns": turns, **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    cases = ((207517045, "vertical", 600, 25), (1992572586, "vertical", 600, 40))
    directory = POOL / "versions/S53"
    header, mode = json.loads((directory / "spec.json").read_text())
    with TemporaryDirectory() as temp:
        root = Path(temp)
        binary = compile_driver(directory / header, root / "S53", mode, os.environ.get("CXX", "g++"), [])
        sources = {"Python-Bait": POOL / "versions/Python-Bait/strategy_bait.py"}
        for name, features in ROUTE_CANDIDATES.items():
            sources[name] = root / f"{name}.py"
            export(sources[name], features)
        jobs = [(name, str(source), str(binary), seat, *case)
                for case in cases for name, source in sources.items() for seat in (0, 1)]
        with args.out.open("x", encoding="utf-8") as log, ProcessPoolExecutor(max_workers=args.jobs) as workers:
            print(json.dumps({"type": "setup", "cases": cases,
                              "sources": {name: source_record(path) for name, path in sources.items()}}),
                  file=log, flush=True)
            for row in workers.map(replay, jobs):
                print(json.dumps(row), file=log, flush=True)


if __name__ == "__main__":
    main()
