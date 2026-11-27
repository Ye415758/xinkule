"""Compare pursuit variants in matched in-process games."""
import argparse
import json
import os
import random
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from statistics import quantiles
from time import perf_counter

from arena import DIRECTIONS, Game, GameMap, Point, WORK, load_strategy, turn_state
from types import SimpleNamespace


@contextmanager
def configured_env(overrides):
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                del os.environ[key]
            else:
                os.environ[key] = value


def bot_stats(bot):
    stats = getattr(bot, "attack_stats", None)
    if isinstance(stats, dict):
        return stats
    counters = {}
    for field in ("attacks", "attack_choices", "attack_attempts", "pursuit_choices"):
        value = getattr(bot, field, None)
        if type(value) is int:
            counters[field] = value
    return counters or None


def close_layout(seed):
    """Legal practice map with spawn centers 12 cells apart."""
    board = GameMap.__new__(GameMap)
    board.id = f"arena-close-{seed}"
    board.calib = (Point(14, 20), Point(26, 20))
    board.base = [-1] * (board.size ** 2)
    board.tiles = ["."] * len(board.base)
    rng = random.Random(seed)
    for seat, (x, y) in enumerate(board.calib):
        for yy in range(y - 1, y + 2):
            for xx in range(x - 1, x + 2):
                board.base[yy * board.size + xx] = seat
    for k, owner in enumerate(board.base[:len(board.base) // 2 + 1]):
        x, y = k % board.size, k // board.size
        if owner >= 0:
            continue
        if rng.random() < (0.48 if 17 <= x <= 23 and 14 <= y <= 26 else 0.10):
            board.tiles[k] = board.tiles[-1 - k] = "*"
    board.boost = set()
    board.boost_zones = []
    markers = [Point(20, y) for y in sorted(rng.sample(range(18, 23), 3))]
    for marker in markers:
        cells = tuple(Point(marker.x + dx, marker.y + dy)
                      for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)))
        board.boost.update(cells)
        board.boost_zones.append(SimpleNamespace(marker=marker, cells=cells))
    board.terrain = tuple("".join(board.tiles[i:i + board.size])
                          for i in range(0, len(board.tiles), board.size))
    distances = [board.distances(p) for p in board.calib]
    for marker in markers:
        assert distances[0][marker] == distances[1][marker] <= 8
    return board


def run_match(request):
    group, positions, seed, seat, max_turns, play_turns = request
    board = close_layout(seed) if seed >= 1000 else GameMap(seed)
    game = Game(board, max_turns=max_turns)
    bots = []
    init_times = []
    first_options = []
    for i, (label, source, env, attrs) in enumerate(positions):
        with configured_env(env):
            cls = load_strategy(source)
            for name, value in attrs.items():
                setattr(cls, name, value)
            start = perf_counter()
            instance = cls(SimpleNamespace(map=board, seat=i, max_turns=max_turns))
            init_times.append(round(1000 * (perf_counter() - start), 2))
        bots.append(instance)
        first_options.append(env)

    elapsed = [[], []]
    cuts, cut_turns, clean_cut_turns = [0, 0], [0, 0], [0, 0]
    falls, crashes, selfcuts = [0, 0], [0, 0], [0, 0]
    closures, close_gain, restarts = [0, 0], [0, 0], [0, 0]
    for _ in range(play_turns):
        score = tuple(game.score(i) for i in (0, 1))
        commands = []
        for i, bot in enumerate(bots):
            state = turn_state(game.copy(), i, score)
            with configured_env(first_options[i]):
                start = perf_counter()
                command = bot.act(state)
                elapsed[i].append(1000 * (perf_counter() - start))
            if command not in DIRECTIONS:
                raise ValueError(
                    f"invalid command {command!r} on turn {game.turn + 1}, seed {seed}, seat {i}"
                )
            commands.append(command)
        cutters = set()
        for event in game.step(commands):
            kind = event["t"]
            active = event.get("s")
            if kind == "cut":
                cuts[active] += 1
                cutters.add(active)
            elif kind == "down":
                falls[active] += 1
            elif kind == "selfcut":
                selfcuts[active] += 1
            elif kind == "crash":
                crashes[active] += 1
            elif kind == "respawn":
                restarts[active] += 1
            elif kind == "close":
                closures[active] += 1
                close_gain[active] += event["gain"]
        for cutter in cutters:
            cut_turns[cutter] += 1
            clean_cut_turns[cutter] += game.beams[cutter].alive

    participants = [entry[0] for entry in positions]
    winner = game.winner if game.done else game.decide()[0]
    return {
        "group": group, "participants": participants, "seed": seed, "seat": seat, "turns": game.turn,
        "winner": winner, "score": game.metrics()["score"], "lead": game.lead_turns,
        "cuts": cuts, "cut_turns": cut_turns, "clean_cut_turns": clean_cut_turns,
        "falls": falls, "crashes": crashes, "selfcuts": selfcuts, "restarts": restarts,
        "closures": closures, "close_gain": close_gain, "attacks": [bot_stats(bot) for bot in bots],
        "max_ms": [round(max(times), 2) for times in elapsed],
        "p95_ms": [round(quantiles(times, n=100)[94] if len(times) > 1 else times[0], 2)
                   for times in elapsed],
        "over_180_ms": [sum(time > 180 for time in times) for times in elapsed],
        "init_ms": init_times,
    }


def participants(candidate, opponent, seat):
    return (candidate, opponent) if seat == 0 else (opponent, candidate)


def tally(rows):
    stats = defaultdict(lambda: defaultdict(int))
    for row in rows:
        seat = row["seat"]
        label = row["participants"][seat]
        opponent = row["participants"][1 - seat]
        summary = stats[f"{label} vs {opponent}"]
        summary["games"] += 1
        summary["wins"] += row["winner"] == seat
        summary["ties"] += row["winner"] is None
        summary["margin"] += row["score"][seat] - row["score"][1 - seat]
        summary["cuts"] += row["cuts"][seat]
        summary["clean_cut_turns"] += row["clean_cut_turns"][seat]
        summary["falls"] += row["falls"][seat]
        summary["closures"] += row["closures"][seat]
        summary["max_ms"] = max(summary["max_ms"], row["max_ms"][seat])
        summary["over_180_ms"] += row["over_180_ms"][seat]
        for key, value in (row["attacks"][seat] or {}).items():
            if type(value) is int:
                summary[f"attack_stat.{key}"] += value
    for summary in stats.values():
        summary["losses"] = summary["games"] - summary["wins"] - summary["ties"]
    return stats


def paired(rows, baseline):
    records = defaultdict(dict)
    for row in rows:
        if row["group"] == "references":
            seat = row["seat"]
            opponent = row["participants"][1 - seat]
            records[opponent, row["seed"], seat][row["participants"][seat]] = row
    result = defaultdict(lambda: defaultdict(int))
    for (opponent, _, seat), by_variant in records.items():
        old = by_variant.get(baseline)
        if old is None:
            continue
        for label, new in by_variant.items():
            if label == baseline:
                continue
            counts = result[f"{label} minus {baseline} vs {opponent}"]
            counts["pairs"] += 1
            counts["win_delta"] += (new["winner"] == seat) - (old["winner"] == seat)
            old_margin = old["score"][seat] - old["score"][1 - seat]
            new_margin = new["score"][seat] - new["score"][1 - seat]
            counts["margin_delta"] += new_margin - old_margin
            counts["improved_margin"] += new_margin > old_margin
            counts["same_margin"] += new_margin == old_margin
            counts["worse_margin"] += new_margin < old_margin
            for attr in ("falls", "cuts", "clean_cut_turns", "closures"):
                counts[f"{attr}_delta"] += new[attr][seat] - old[attr][seat]
    return result


def assignments(items, decode):
    options = defaultdict(dict)
    for item in items:
        prefix, value = item.split("=", 1)
        label, name = prefix.split(":", 1)
        options[label][name] = decode(value)
    return options


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default=str(WORK / "pursuit_baseline.py"))
    parser.add_argument("--variant", nargs="+", default=[f"pursuit={WORK / 'pursuit_strategy.py'}"])
    parser.add_argument("--attr", action="append", default=[], metavar="LABEL:ATTRIBUTE=JSON")
    parser.add_argument("--env", action="append", default=[], metavar="LABEL:NAME=VALUE")
    parser.add_argument("--references", nargs="+", default=["hunter", str(WORK / "boxer.py")])
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44],
                        help="use seeds >= 1000 for a legal map with closely spaced spawns")
    parser.add_argument("--seats", nargs="+", type=int, choices=(0, 1), default=[0, 1])
    parser.add_argument("--mode", choices=("all", "head", "references"), default="all")
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--play-turns", type=int)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    play_turns = args.play_turns or args.turns
    if not 1 <= play_turns <= args.turns:
        parser.error("play-turns must be between 1 and turns")

    try:
        environment = assignments(args.env, str)
        attrs = assignments(args.attr, json.loads)
        labels_sources = [("baseline", args.baseline), *(v.split("=", 1) for v in args.variant)]
        configs = [(label, source, environment[label], attrs[label]) for label, source in labels_sources]
    except ValueError as exc:
        parser.error(str(exc))
    if len({cfg[0] for cfg in configs}) != len(configs):
        parser.error("variant labels must be unique")
    references = [(name, name, {}, {}) for name in args.references]
    baseline = configs[0]
    games = []
    for seed in args.seeds:
        for seat in args.seats:
            if args.mode in ("all", "head"):
                for variant in configs[1:]:
                    pair = participants(variant, baseline, seat)
                    games.append(("head", pair, seed, seat, args.turns, play_turns))
            if args.mode in ("all", "references"):
                for reference in references:
                    for variant in configs:
                        pair = participants(variant, reference, seat)
                        games.append(("references", pair, seed, seat, args.turns, play_turns))

    def collect(rows):
        results = []
        for row in rows:
            print(json.dumps(row, sort_keys=True), flush=True)
            results.append(row)
        return results

    if args.jobs == 1:
        rows = collect(map(run_match, games))
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            rows = collect(pool.map(run_match, games))
    print(json.dumps({"summary": tally(rows), "paired": paired(rows, baseline[0])}, sort_keys=True))


if __name__ == "__main__":
    main()
