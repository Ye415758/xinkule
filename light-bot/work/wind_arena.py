"""Paired wind-profile tests for the archived optical-board engine."""
import argparse
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from statistics import quantiles
from time import perf_counter
from types import SimpleNamespace

from arena import DIRECTIONS, Game, GameMap, Point, ROOT, WORK, load_strategy, turn_state
from extreme_maps import EXTREME_PROFILES, extreme_map
from pursuit_arena import assignments, bot_stats, close_layout, configured_env, participants


PROFILES = ("native", "sparse", "horizontal", "vertical", "lopsided", "lopsided-mirror", *EXTREME_PROFILES)
REFERENCE_SOURCES = {
    "boxer": str(WORK / "boxer.py"),
    "pressure-rival": str(WORK / "pursuit_strategy_controlled.py"),
    "forcing-rival": str(WORK / "pursuit_force_controlled.py"),
}
WIND_FIELDS = (
    "starts", "scheduled_steps", "attempts", "moves", "second_attempts",
    "second_moves", "cuts", "second_cuts", "closures", "second_closures",
    "close_gain", "second_close_gain", "second_crashes", "second_selfcuts",
    "down_turns", "turns_in_wind",
)
GAME_FIELDS = ("cuts", "closures", "falls", "close_gain")


@lru_cache(maxsize=32)
def practice_map(seed, profile, size=None):
    if profile in EXTREME_PROFILES:
        if size not in (None, 41):
            raise ValueError("stress profiles require a 41x41 board")
        return extreme_map(seed, profile)
    if size is not None:
        board = GameMap(seed, size)
    else:
        board = close_layout(seed) if seed >= 1000 else GameMap(seed)
    board.id += "-" + profile
    marker_points = [zone.marker for zone in board.boost_zones]
    if profile != "native":
        board.boost_zones = []
        board.boost = set()
        n = board.size
        for marker in marker_points:
            if profile == "sparse":
                proposed = {marker}
            elif profile == "horizontal":
                proposed = {Point(marker.x + dx, marker.y + dy)
                            for dx in range(-10, 11) for dy in range(-1, 2)}
            elif profile == "vertical":
                proposed = {Point(marker.x + dx, marker.y + dy)
                            for dx in range(-1, 2) for dy in range(-10, 11)}
            else:
                # Expand an elongated region from the marker toward one
                # workshop. The paired profile rotates its complete footprint.
                target_x, target_y = board.calib[0]
                axis_x = (target_x > marker.x) - (target_x < marker.x)
                axis_y = (target_y > marker.y) - (target_y < marker.y)
                proposed = {Point(marker.x + i * axis_x + dx, marker.y + i * axis_y + dy)
                            for i in range(12) for dx in range(-2, 3) for dy in range(-2, 3)}
                if profile == "lopsided-mirror":
                    proposed = {Point(n - 1 - x, n - 1 - y) for x, y in proposed}
                    marker = Point(n - 1 - marker.x, n - 1 - marker.y)
            cells = tuple(sorted(p for p in proposed
                                 if 0 <= p.x < n and 0 <= p.y < n and
                                 board.tiles[p.y * n + p.x] != "#"))
            board.boost_zones.append(SimpleNamespace(marker=marker, cells=cells))
            board.boost.update(cells)
    return board


def map_metadata(board):
    n = board.size
    distances = [board.distances(spawn) for spawn in board.calib]
    assert board.tiles == board.tiles[::-1]
    assert all(len(d) == n * n - board.tiles.count("#") for d in distances)
    assert len(board.boost_zones) == len({zone.marker for zone in board.boost_zones}) == 3
    min_equal = min(cost for p, cost in distances[0].items() if distances[1][p] == cost)
    for zone in board.boost_zones:
        assert zone.marker in zone.cells and all(p in distances[0] for p in zone.cells)
        assert all(max(abs(zone.marker.x - x), abs(zone.marker.y - y)) > 4 for x, y in board.calib)
        assert distances[0][zone.marker] == distances[1][zone.marker] <= min_equal + 2
    for x, y in board.calib:
        assert all(board.tiles[yy * n + xx] != "#" for yy in range(max(0, y - 4), min(n, y + 5))
                   for xx in range(max(0, x - 4), min(n, x + 5)))
    return {
        "markers": [zone.marker for zone in board.boost_zones],
        "zone_sizes": [len(zone.cells) for zone in board.boost_zones],
        "unique_wind_cells": len(board.boost),
        "nearer_workshop_wind_cells": [
            sum(distances[seat][p] < distances[1 - seat][p] for p in board.boost)
            for seat in (0, 1)
        ],
        "equidistant_wind_cells": sum(distances[0][p] == distances[1][p] for p in board.boost),
        "obstacles": board.tiles.count("#"),
        "key_tiles": board.tiles.count("*"),
        "workshops": board.calib,
    }


class MoveRecorder:
    def __init__(self, game):
        self.game = game
        self.wind = {name: [0, 0] for name in WIND_FIELDS}
        self.events = {name: [0, 0] for name in GAME_FIELDS}
        self.starters = None
        self.substep = None

    def step(self, commands):
        game = self.game
        self.starters = [b.alive and game.map.move_steps(b.x, b.y) == 2 for b in game.beams]
        self.substep = 0
        for seat, uses_wind in enumerate(self.starters):
            if uses_wind:
                self.wind["starts"][seat] += 1
                self.wind["scheduled_steps"][seat] += 2
        namespace = Game.step.__globals__
        original = namespace["_move_one_step"]

        def recorded_step(current, movers, cut, events):
            self.substep += 1
            old_pos = [(b.x, b.y) for b in current.beams]
            old_len = len(events)
            original(current, movers, cut, events)
            second = self.substep == 2
            for seat in movers:
                if self.starters[seat]:
                    self.wind["attempts"][seat] += 1
                    beam = current.beams[seat]
                    moved = (beam.x, beam.y) != old_pos[seat]
                    self.wind["moves"][seat] += moved
                    if second:
                        self.wind["second_attempts"][seat] += 1
                        self.wind["second_moves"][seat] += moved
            for event in events[old_len:]:
                kind = event["t"]
                seat = event.get("s")
                if seat is None or not self.starters[seat]:
                    continue
                if kind == "cut":
                    self.wind["cuts"][seat] += 1
                    if second:
                        self.wind["second_cuts"][seat] += 1
                elif kind == "close":
                    self.wind["closures"][seat] += 1
                    self.wind["close_gain"][seat] += event["gain"]
                    if second:
                        self.wind["second_closures"][seat] += 1
                        self.wind["second_close_gain"][seat] += event["gain"]
                elif second and kind == "crash":
                    self.wind["second_crashes"][seat] += 1
                elif second and kind == "selfcut":
                    self.wind["second_selfcuts"][seat] += 1

        namespace["_move_one_step"] = recorded_step
        try:
            events = game.step(commands)
        finally:
            namespace["_move_one_step"] = original

        for seat, beam in enumerate(game.beams):
            self.wind["turns_in_wind"][seat] += beam.alive and game.map.move_steps(beam.x, beam.y) == 2
        for event in events:
            kind = event["t"]
            seat = event.get("s")
            if kind == "close":
                self.events["closures"][seat] += 1
                self.events["close_gain"][seat] += event["gain"]
            elif kind == "down":
                self.events["falls"][seat] += 1
                self.wind["down_turns"][seat] += self.starters[seat]
            elif kind == "cut":
                self.events["cuts"][seat] += 1

    def checkpoint(self):
        game = self.game
        key_tiles_held = [0, 0]
        total_tiles_held = [0, 0]
        for tile, owner in zip(game.map.tiles, game.owner):
            if owner >= 0:
                key_tiles_held[owner] += tile == "*"
                total_tiles_held[owner] += 1
        return {
            "turn": game.turn, "score": [game.score(i) for i in (0, 1)],
            "lead": list(game.lead_turns), "key_tiles_held": key_tiles_held,
            "tiles_held": total_tiles_held,
            "trail": [game.trail.count(i) for i in (0, 1)],
            "events": {name: list(counts) for name, counts in self.events.items()},
            "wind": {name: list(counts) for name, counts in self.wind.items()},
        }


def run_match(job):
    roster, seed, profile, seat, max_turns, play_turns, checkpoints = job
    board = practice_map(seed, profile)
    game = Game(board, max_turns=max_turns)
    recorder = MoveRecorder(game)
    timing = [[], []]
    bots = []
    for i, (_, source, env, attrs) in enumerate(roster):
        with configured_env(env):
            cls = load_strategy(source)
            if attrs:
                cls = type(cls.__name__, (cls,), attrs)
            bots.append(cls(SimpleNamespace(map=board, seat=i, max_turns=max_turns)))
    snapshots = []
    for _ in range(play_turns):
        score = tuple(game.score(i) for i in (0, 1))
        commands = []
        for i, bot in enumerate(bots):
            state = turn_state(game.copy(), i, score)
            with configured_env(roster[i][2]):
                start = perf_counter()
                command = bot.act(state)
                timing[i].append((perf_counter() - start) * 1000)
            if command not in DIRECTIONS:
                raise ValueError(f"invalid command {command!r} on turn {game.turn + 1}, seat {i}")
            commands.append(command)
        recorder.step(commands)
        if game.turn in checkpoints:
            snapshot = recorder.checkpoint()
            snapshot["counters"] = [dict(bot_stats(bot) or {}) for bot in bots]
            snapshots.append(snapshot)
    final = recorder.checkpoint()
    return {
        "participants": [config[0] for config in roster], "profile": profile,
        "seed": seed, "seat": seat, "winner": game.winner if game.done else game.decide()[0],
        "completed": game.done, **final, "phases": snapshots,
        "attacks": [bot_stats(bot) for bot in bots],
        "max_ms": [round(max(times), 2) for times in timing],
        "p95_ms": [round(quantiles(times, n=100)[94] if len(times) > 1 else times[0], 2)
                   for times in timing],
    }


def summarize(rows, baseline, reference_profile):
    by_variant = defaultdict(dict)
    by_profile = defaultdict(dict)
    groups = defaultdict(lambda: defaultdict(int))
    for row in rows:
        seat = row["seat"]
        candidate, reference = row["participants"][seat], row["participants"][1 - seat]
        profile, seed = row["profile"], row["seed"]
        by_variant[reference, profile, seed, seat][candidate] = row
        by_profile[candidate, reference, seed, seat][profile] = row
        stats = groups[f"{candidate} vs {reference} on {profile}"]
        stats["games"] += 1
        stats["wins"] += row["winner"] == seat
        stats["ties"] += row["winner"] is None
        stats["margin_sum"] += row["score"][seat] - row["score"][1 - seat]
        stats["keys_held_sum"] += row["key_tiles_held"][seat]
        stats["max_ms"] = max(stats["max_ms"], row["max_ms"][seat])
        for name, values in row["wind"].items():
            stats[f"wind_{name}"] += values[seat]
    for stats in groups.values():
        stats["losses"] = stats["games"] - stats["wins"] - stats["ties"]

    def compare(variants, control, key_for):
        result = defaultdict(lambda: defaultdict(int))
        for key, matches in variants.items():
            if control not in matches:
                continue
            old = matches[control]
            seat = old["seat"]
            for label, new in matches.items():
                if label == control:
                    continue
                stats = result[key_for(key, label)]
                stats["pairs"] += 1
                stats["win_delta"] += (new["winner"] == seat) - (old["winner"] == seat)
                new_margin = new["score"][seat] - new["score"][1 - seat]
                old_margin = old["score"][seat] - old["score"][1 - seat]
                stats["margin_delta_sum"] += new_margin - old_margin
                stats["keys_held_delta_sum"] += new["key_tiles_held"][seat] - old["key_tiles_held"][seat]
                for new_phase, old_phase in zip(new["phases"], old["phases"]):
                    assert new_phase["turn"] == old_phase["turn"]
                    new_score, old_score = new_phase["score"], old_phase["score"]
                    stat = f'margin_delta_sum_{new_phase["turn"]}'
                    stats[stat] += ((new_score[seat] - new_score[1 - seat]) -
                                    (old_score[seat] - old_score[1 - seat]))
                for name, counts in new["wind"].items():
                    stats[f"wind_{name}_delta_sum"] += counts[seat] - old["wind"][name][seat]
        return result

    return {
        "summary": groups,
        "paired_variants": compare(by_variant, baseline, lambda k, l: f"{l} minus {baseline} vs {k[0]} on {k[1]}"),
        "paired_profiles": compare(by_profile, reference_profile,
                                   lambda k, l: f"{k[0]} vs {k[1]}: {l} minus {reference_profile}"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variants", "--variant", action="extend", nargs="+")
    parser.add_argument("--baseline", help="label for same-map variant comparisons; defaults to first variant")
    parser.add_argument("--references", nargs="+", default=["boxer"])
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=list(PROFILES))
    parser.add_argument("--reference-profile", choices=PROFILES, default="native")
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 1001])
    parser.add_argument("--seats", nargs="+", type=int, choices=(0, 1), default=[0, 1])
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--play-turns", type=int)
    parser.add_argument("--checkpoints", nargs="+", type=int, default=[30, 75, 150, 300, 450, 600])
    parser.add_argument("--attr", action="append", default=[], metavar="LABEL:ATTRIBUTE=JSON")
    parser.add_argument("--env", action="append", default=[], metavar="LABEL:NAME=VALUE")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--maps-only", action="store_true")
    args = parser.parse_args()
    play_turns = args.turns if args.play_turns is None else args.play_turns
    if not 1 <= play_turns <= args.turns:
        parser.error("play-turns must be between 1 and turns")

    for seed in args.seeds:
        for profile in args.profiles:
            board = practice_map(seed, profile)
            print(json.dumps({"map": {"seed": seed, "profile": profile, **map_metadata(board)}}), flush=True)
    if args.maps_only:
        return

    attrs = assignments(args.attr, json.loads)
    env = assignments(args.env, str)

    def config(spec):
        if "=" in spec:
            label, source = spec.split("=", 1)
        else:
            label, source = spec, REFERENCE_SOURCES.get(spec, spec)
        return label, source, env[label], attrs[label]

    candidates = [config(spec) for spec in (args.variants or [f"bot={ROOT / 'output' / 'strategy.py'}"])]
    references = [config(spec) for spec in args.references]
    baseline = args.baseline or candidates[0][0]
    checkpoints = frozenset([play_turns] + [t for t in args.checkpoints if 0 < t <= play_turns])
    jobs = [
        (participants(candidate, opponent, seat), seed, profile, seat, args.turns, play_turns, checkpoints)
        for seed in args.seeds for profile in args.profiles for seat in args.seats
        for opponent in references for candidate in candidates
    ]

    def collect(results):
        rows = []
        for row in results:
            print(json.dumps(row, sort_keys=True), flush=True)
            rows.append(row)
        return rows

    if args.jobs == 1:
        rows = collect(map(run_match, jobs))
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            rows = collect(pool.map(run_match, jobs))
    print(json.dumps(summarize(rows, baseline, args.reference_profile), sort_keys=True))


if __name__ == "__main__":
    main()
