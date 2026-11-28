"""Complete checked league evaluations without replaying verified same-suite games."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import hashlib
from itertools import combinations
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from head_to_head import at_seat, run_match
from league import (POOL, SUITE, evaluation_cases, freeze, frozen_spec, league_lock,
                    random_cases, snapshot_hashes, standings_for)
from next_benchmark import VARIANTS, export_candidates


def collect(label, active, seed, cases):
    log = POOL / f"{label}.jsonl"
    metadata = json.loads(log.with_suffix(".meta.json").read_text())
    hashes = snapshot_hashes(set(metadata["labels"]) & set(active))
    if (metadata["seed"] != seed or evaluation_cases(metadata) != cases
            or any(metadata["snapshots"][name] != value for name, value in hashes.items())):
        raise ValueError(f"Archived sources or suite differ for {label}")
    if metadata["log_sha256"] != hashlib.sha256(log.read_bytes()).hexdigest():
        raise ValueError(f"Archived log differs for {label}")
    standings_for(metadata["labels"], metadata["incumbent"], log, cases, seed)
    return [json.loads(line) for line in log.read_text().splitlines()]


def key(row):
    return (*row["participants"], row["seed"], row["profile"], row["turns"], row["size"])


def evaluate(args, root, *, build_candidates=export_candidates):
    standings = json.loads((POOL / "standings.json").read_text())
    active = standings["active"]
    seed = standings["suite_seed"]
    paths = build_candidates(root)
    all_labels = set(active) | set(args.candidates)
    cases = random_cases(seed)
    archived = {}
    for archive in (Path(standings["match_log"]).stem, *args.reuse):
        for row in collect(archive, all_labels, seed, cases):
            archived.setdefault(key(row), row)

    for name in args.candidates:
        if name in active:
            raise ValueError(f"{name} is already active")
        if not (POOL / "versions" / name).exists():
            freeze(name, paths[name], 60)
        frozen = Path(frozen_spec(name, root / name)[2])
        if frozen.read_bytes() != paths[name].read_bytes():
            raise ValueError(f"Frozen candidate differs from generated source for {name}")

    specs = {name: frozen_spec(name, root / name) for name in all_labels}
    results = {}
    for name in args.candidates:
        label_list = [*active, name]
        snapshots = snapshot_hashes(label_list)
        tasks = [(a, b, seat, map_seed, profile, turns, size)
                 for a, b in combinations(label_list, 2)
                 for map_seed, profile, turns, size in cases for seat in (0, 1)]
        keys = [(*at_seat(a, b, seat), map_seed, profile, turns, size)
                for a, b, seat, map_seed, profile, turns, size in tasks]
        jobs = [("league", at_seat(specs[a], specs[b], seat), seat, map_seed, profile,
                 turns, turns, 1.5, size)
                for (a, b, seat, map_seed, profile, turns, size), identity in zip(tasks, keys)
                if identity not in archived]
        print(f"{name}: {len(tasks) - len(jobs)} verified archived, {len(jobs)} new", flush=True)
        runner = partial(run_match, track_experiment=True)
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for row in pool.map(runner, jobs):
                if not row["completed"]:
                    raise RuntimeError("Incomplete league match")
                archived[key(row)] = row

        log = POOL / f"{name}.jsonl"
        metadata_path = log.with_suffix(".meta.json")
        if log.exists() or metadata_path.exists():
            raise FileExistsError(log)
        pending = root / log.name
        with pending.open("x", encoding="utf-8") as sink:
            for identity in keys:
                print(json.dumps(archived[identity]), file=sink)
        results[name] = standings_for(label_list, active, pending, cases, seed)
        if snapshots != snapshot_hashes(label_list):
            raise RuntimeError("A frozen source changed during evaluation")
        pending.replace(log)
        metadata = {"labels": label_list, "incumbent": active, "seed": seed, "suite": SUITE,
                    "snapshots": snapshots,
                    "log_sha256": hashlib.sha256(log.read_bytes()).hexdigest()}
        metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(results[name]), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidates", choices=VARIANTS[3:], nargs="+")
    parser.add_argument("--reuse", nargs="*", default=())
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    with league_lock(), TemporaryDirectory(dir=POOL) as directory:
        evaluate(args, Path(directory))


if __name__ == "__main__":
    main()
