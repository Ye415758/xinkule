"""Frozen six-bot league using the local reference arena."""
import argparse
import itertools
import json
import os
import random
import re
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from head_to_head import HERE, ROOT, at_seat, compile_driver, run_match

POOL = ROOT / "output" / "bot_league"
def random_cases(seed):
    rng = random.Random(seed)
    return tuple(
        (rng.randrange(2**32), rng.choice(("native", "horizontal", "vertical")),
         turns, rng.randint(low, high))
        for (low, high), turns in zip(((21, 27), (28, 34), (35, 41)), (600, 800, 600))
    )


def freeze(label, source, mode):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", label):
        raise ValueError(f"Invalid version name: {label}")
    source = source.resolve()
    destination = POOL / "versions" / label
    destination.mkdir(parents=True)
    files = source.parent.glob("*.hpp") if source.suffix == ".hpp" else (source,)
    for path in files:
        shutil.copy2(path, destination)
    (destination / "spec.json").write_text(json.dumps([source.name, mode]))


def evaluate(labels, incumbent, log, jobs, seed):
    cases = random_cases(seed)
    specs = {}
    for label in labels:
        directory = POOL / "versions" / label
        name, mode = json.loads((directory / "spec.json").read_text())
        source = directory / name
        if source.suffix == ".hpp":
            binary = HERE / f"league-{label}"
            binary = compile_driver(source, binary, mode, os.environ.get("CXX", "g++"), [])
            specs[label] = label, "cpp", str(binary)
        else:
            specs[label] = label, "python", str(source)
    tasks = [
        ("league", at_seat(specs[a], specs[b], seat), seat, map_seed, profile, turns, turns, 1.5, size)
        for a, b in itertools.combinations(labels, 2)
        for map_seed, profile, turns, size in cases
        for seat in (0, 1)
    ]
    with log.open("x") as sink, ProcessPoolExecutor(max_workers=jobs) as executor:
        for row in executor.map(run_match, tasks):
            if not row["completed"]:
                raise RuntimeError("Incomplete match")
            sink.write(json.dumps(row) + "\n")
            sink.flush()
    publish(labels, incumbent, log, cases, seed)


def publish(labels, incumbent, log, cases, seed):
    stats = {label: dict(wins=0, losses=0, draws=0, margin=0, over_200ms=0) for label in labels}
    with log.open() as source:
        rows = [json.loads(line) for line in source]
    expected = {
        (a, b, map_seed, profile, turns, size)
        for a, b in itertools.permutations(labels, 2)
        for map_seed, profile, turns, size in cases
    }
    received = {
        (*row["participants"], row["seed"], row["profile"], row["turns"], row["size"])
        for row in rows if row["completed"]
    }
    if received != expected or len(rows) != len(expected):
        raise RuntimeError("Missing, duplicate or unexpected matches")
    for row in rows:
        for seat, label in enumerate(row["participants"]):
            score = stats[label]
            result = "draws" if row["winner"] is None else "wins" if row["winner"] == seat else "losses"
            score[result] += 1
            score["margin"] += row["score"][seat] - row["score"][1 - seat]
            score["over_200ms"] += row["act_timing"][seat]["above_200ms"]
    rank = sorted(labels, key=lambda label: (
        stats[label]["wins"], label in incumbent, stats[label]["margin"]), reverse=True)
    result = dict(active=rank[:6], candidates=stats, cases=cases, suite_seed=seed, match_log=log.name)
    pending = POOL / "standings.tmp"
    pending.write_text(json.dumps(result, indent=2) + "\n")
    pending.replace(POOL / "standings.json")
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=1)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--init", action="store_true")
    action.add_argument("--rebaseline", action="store_true")
    parser.add_argument("--suite-seed", type=int)
    parser.add_argument("--mode", type=int, default=60)
    parser.add_argument("label", nargs="?")
    parser.add_argument("source", type=Path, nargs="?")
    args = parser.parse_args()
    POOL.mkdir(parents=True, exist_ok=True)
    with (POOL / ".lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        update(args, parser)


def update(args, parser):
    standings = POOL / "standings.json"
    seed = args.suite_seed if args.suite_seed is not None else random.SystemRandom().getrandbits(64)
    if args.init:
        if standings.exists():
            parser.error("league already initialized")
        initial = {
            "S60-R2": (ROOT / "output/s60_r2/strategy.hpp", 60),
            "S60-original": (ROOT / "output/s60/strategy.hpp", 60),
            "S53": (HERE / "v8/strategy.hpp", 53),
            "S54": (HERE / "v8/strategy.hpp", 54),
            "Python-leading": (ROOT / "output/strategy_leading.py", 60),
            "Python-S60": (ROOT / "output/strategy_s60_python.py", 60),
        }
        for label, (source, mode) in initial.items():
            freeze(label, source, mode)
        evaluate(list(initial), [], POOL / "initial.jsonl", args.jobs, seed)
    elif args.rebaseline:
        incumbent = json.loads(standings.read_text())["active"]
        evaluate(incumbent, incumbent, POOL / f"random-{seed}.jsonl", args.jobs, seed)
    else:
        if args.label is None or args.source is None:
            parser.error("provide a version label and source path")
        incumbent = json.loads(standings.read_text())["active"]
        freeze(args.label, args.source, args.mode)
        evaluate(incumbent + [args.label], incumbent, POOL / f"{args.label}.jsonl", args.jobs, seed)


if __name__ == "__main__":
    main()
