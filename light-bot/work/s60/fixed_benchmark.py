"""Compare two Python strategies on archived maps, with matched opponents and seats."""
import argparse
import hashlib
import json
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from functools import partial
from pathlib import Path

from head_to_head import at_seat, run_match, summarize
from s60_arena import ROOT
from wind_arena import REFERENCE_SOURCES, practice_map


MAP_DIR = ROOT / "output" / "test_maps"
INCUMBENT = ROOT / "output/bot_league/versions/Python-leading/strategy_leading.py"


def fixed_case(size):
    files = list(MAP_DIR.glob(f"{size}x{size}-*.json"))
    if len(files) != 1:
        raise ValueError(f"expected one archived map for size {size}, found {len(files)}")
    data = json.loads(files[0].read_text(encoding="utf-8"))
    seed, profile = data["seed"], data["profile"]
    board = practice_map(seed, profile, size)
    snapshot = {
        "size": board.size, "seed": seed, "profile": profile, "tiles": list(board.terrain),
        "workshops": list(map(list, board.calib)),
        "boost_zones": [
            {"marker": list(zone.marker), "cells": list(map(list, zone.cells))}
            for zone in board.boost_zones
        ],
    }
    if snapshot != data:
        raise ValueError(f"generated map differs from the fixture {files[0]}")
    return seed, profile, size


def source_record(path):
    path = path.resolve()
    name = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
    return {"source": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--incumbent", type=Path, default=INCUMBENT)
    parser.add_argument("--maps", type=int, nargs="+", required=True, metavar="SIZE")
    parser.add_argument("--opponents", choices=sorted(REFERENCE_SOURCES), nargs="+", default=["boxer"])
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True, help="new JSONL file for matches and summary")
    args = parser.parse_args()
    if args.jobs < 1 or args.turns < 1:
        parser.error("--jobs and --turns must be positive")
    if len(set(args.maps)) != len(args.maps) or len(set(args.opponents)) != len(args.opponents):
        parser.error("provide each map and opponent once")
    cases = [fixed_case(size) for size in args.maps]
    variants = {"candidate": args.candidate, "incumbent": args.incumbent}
    sources = {name: source_record(path) for name, path in variants.items()}
    sources.update({name: source_record(Path(REFERENCE_SOURCES[name])) for name in args.opponents})
    matches = []
    for seed, profile, size in cases:
        for opponent in args.opponents:
            rival = (opponent, "python", REFERENCE_SOURCES[opponent])
            for seat in (0, 1):
                for label, path in variants.items():
                    pair = at_seat((label, "python", str(path.resolve())), rival, seat)
                    matches.append(("references", pair, seat, seed, profile, args.turns,
                                    args.turns, 1.5, size))

    args.out.parent.mkdir(exist_ok=True, parents=True)
    with ExitStack() as stack:
        log = stack.enter_context(args.out.open("x", encoding="utf-8"))
        def record(data):
            print(json.dumps(data, ensure_ascii=False), file=log, flush=True)

        record({"type": "setup", "maps": cases, "turns": args.turns, "sources": sources})
        mapper = map
        if args.jobs > 1:
            mapper = stack.enter_context(ProcessPoolExecutor(max_workers=args.jobs)).map
        rows = []
        for row in mapper(partial(run_match, track_territory=True), matches):
            record({"type": "match", **row})
            rows.append(row)
        result = summarize(rows)
        record({"type": "summary", **result})
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
