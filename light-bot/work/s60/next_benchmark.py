"""Export and compare the next bent-route candidates under matched conditions."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import json
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from hardware_benchmark import BASE, WAVE, check_actions, measured_match
from head_to_head import at_seat, load_strategy, run_match
from league import frozen_spec
from matchup_benchmark import OPPONENTS, export, source_record
from review_matches import Game, practice_map


VARIANTS = ("Python-Bends-NoBait", "Python-Bait-Bends", "Python-Bends-Retain",
            "Python-NoBait-Retain", "Python-NoBait-CloseRace", "Python-NoBait-Wave")
GROUPS = {
    "development": (928411, 18730024),
    "holdout": (476128509, 2691854317, 1984052978),
}
OPPONENT_MATRIX = ("Python-Bait-Frontier", "boxer", "forcing-rival")


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Expected one source anchor: {old[:80]}")
    return source.replace(old, new, 1)


def export_wave():
    wave = WAVE.read_text(encoding="utf-8")
    base = BASE.read_text(encoding="utf-8")
    init = wave[wave.index("        self.offsets"):wave.index("        for pos in range(count):",
                                                            wave.index("        self.offsets"))]
    kernel = wave[wave.index("    @staticmethod\n    def _shift"):wave.index("    def _advance")]
    base = replace_once(base, "        self.plan = ()\n        self.expected = None\n        self.recent",
                        init + "        self.plan = ()\n        self.expected = None\n        self.recent")
    base = replace_once(base, base[base.index("    def _enemy_arrivals"):base.index("    def _advance")], kernel)
    base = replace_once(base, "threats, distances = self._enemy_arrivals", "threats = self._enemy_arrivals")
    for old, new in (
        ("self._intercept(pos, options, home, trail, enemy_trail, distances, game)",
         "self._intercept(pos, options, home, trail, enemy_trail, threats, enemy_home, game)"),
        ("def _intercept(self, pos, options, home, trail, enemy_trail, distances, game):",
         "def _intercept(self, pos, options, home, trail, enemy_trail, threats, enemy_home, game):"),
    ):
        base = replace_once(base, old, new)
    return replace_once(base,
                        "min(distances[k] for k, occupant in enumerate(game.owner) if occupant == self.rival)",
                        "next((t for t, mask in enumerate(threats[:4]) if mask & enemy_home), min(4, len(threats) + 1))")


def export_candidates(root):
    paths = {}
    for name in VARIANTS[3:]:
        path = root / f"{name}.py"
        paths[name] = path
        if name == "Python-NoBait-Retain":
            export(path, ("bends", "retain"))
        elif name == "Python-NoBait-CloseRace":
            extension = Path(__file__).with_name("close_race.py").read_text(encoding="utf-8")
            path.write_text(BASE.read_text(encoding="utf-8") + "\n\n" + extension +
                            "\n\nStrategy = CloseRaceStrategy\n", encoding="utf-8")
        else:
            path.write_text(export_wave(), encoding="utf-8")
    return paths


def verify_wave(candidate, root):
    rng = Random(2026112804)
    size = 41
    for seed, profile in ((1991154, "vertical"), (104729, "native"), (130363, "horizontal"),
                          (155921, "native"), (196613, "native")):
        board = practice_map(seed, profile, size)
        game = Game(board)
        init = SimpleNamespace(map=board, seat=0, max_turns=600)
        control, wave = (load_strategy(path)(init) for path in (BASE, candidate))
        passable = [p for p, tile in enumerate(board.tiles) if tile != "#"]
        for sample in range(90):
            enemy = game.beams[1]
            enemy.alive = sample % 4 != 0
            enemy.respawn = (sample % 5) + 1
            enemy.x, enemy.y = divmod(rng.choice(passable), size)[::-1]
            enemy.dir = rng.choice("URDL")
            horizon = rng.choice((0, 1, 2, 8, 16, 30))
            home = sum(control.bits[p] for p in rng.sample(passable, 18)) | control.bases[1]
            masks, distances = control._enemy_arrivals(game, horizon)
            actual = wave._enemy_arrivals(game, horizon)
            expected_return = min(4, min(d for p, d in enumerate(distances) if home & control.bits[p]))
            return_time = next((t for t, mask in enumerate(actual[:4]) if mask & home), min(4, horizon + 2))
            if masks != actual or expected_return != return_time:
                raise AssertionError((seed, sample, horizon))
        yield {"type": "kernel", "seed": seed, "profile": profile, "size": size, "matched": 90}
    yield from check_actions(BASE, candidate, root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=(*GROUPS, "verify", "single-core"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    with TemporaryDirectory() as temp, args.out.open("x", encoding="utf-8") as sink:
        root = Path(temp)
        paths = export_candidates(args.export or root)

        def record(row):
            print(json.dumps(row), file=sink, flush=True)

        if args.group == "verify":
            for row in verify_wave(paths["Python-NoBait-Wave"], root):
                record(row)
            return

        def spec(name):
            if name in paths:
                return name, "python", str(paths[name])
            if name in OPPONENTS:
                return name, "python", OPPONENTS[name]
            return frozen_spec(name, root / name)

        if args.group == "single-core":
            variants = (VARIANTS[0], VARIANTS[-1])
            pairs = [(a, b) for a in variants for b in ("boxer", "forcing-rival")]
            pairs.append(variants)
            seeds = GROUPS["holdout"][:2]
            match = measured_match
        else:
            pairs = [(a, b) for a in VARIANTS for b in OPPONENT_MATRIX]
            seeds = GROUPS[args.group]
            match = partial(run_match, track_experiment=True, track_territory=True)

        record({"type": "setup", "group": args.group, "seeds": seeds,
                "sources": {name: source_record(Path(spec(name)[2])) for pair in pairs for name in pair}})
        jobs = [(args.group, at_seat(spec(a), spec(b), seat), seat, seed, "native", 600, 600, 1.5, 41)
                for seed in seeds for a, b in pairs for seat in (0, 1)]
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for row in pool.map(match, jobs):
                if not row["completed"]:
                    raise RuntimeError("Incomplete match")
                record({"type": "match", **row})


if __name__ == "__main__":
    main()
