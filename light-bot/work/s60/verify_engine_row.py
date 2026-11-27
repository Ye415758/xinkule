"""Differential verification against the archived rules engine."""
import argparse
import json
import random
import subprocess
from collections import Counter
from itertools import product
from types import SimpleNamespace

from s60_arena import CppBot, DIRECTIONS, Game, HERE, ROOT, board_rows, encode_turn, load_strategy, turn_state
from wind_arena import practice_map


def observations(game):
    result = [game.turn, game.score(0), game.score(1), *game.lead_turns]
    for beam in game.beams:
        result.extend((game.idx(beam.x, beam.y), beam.dir, int(beam.alive), beam.respawn))
    for layer in (game.owner, game.trail):
        result.append("".join(board_rows(layer, game.map.size)))
    return list(map(str, result))


def validate(engine, game, commands):
    output = encode_turn(game, (game.score(0), game.score(1)))
    output += " ".join(cmd if cmd is not None else "-" for cmd in commands) + "\n"
    engine.write(output)
    actual = engine.read().split()
    reference = game.copy()
    reference.step(commands)
    expected = observations(reference)
    if actual != expected:
        details = {}
        for k, (candidate, official) in enumerate(zip(actual, expected)):
            if candidate == official:
                continue
            if len(official) > 10:
                details[k] = [(i, a, b) for i, (a, b) in enumerate(zip(candidate, official)) if a != b][:15]
            else:
                details[k] = [candidate, official]
        raise AssertionError({"turn": game.turn + 1, "commands": commands, "differences": details,
                              "reference_events": reference.events,
                              "input_beams": [b.to_dict(i) for i, b in enumerate(game.beams)]})
    return reference.events


def random_board_snapshot(board, rng):
    game = Game(board)
    game.turn = rng.randrange(1, game.max_turns - 1)
    game.lead_turns = [rng.randrange(game.turn // 2 + 1), rng.randrange(game.turn // 2 + 1)]
    legal_cells = [p for p, tile in enumerate(board.tiles) if tile != "#"]
    for k in legal_cells:
        if game.owner[k] < 0 and rng.random() < 0.56:
            game.owner[k] = rng.randrange(2)
        if rng.random() < 0.04:
            game.trail[k] = rng.randrange(2)
    for b in game.beams:
        pos = rng.choice(legal_cells)
        b.x, b.y = pos % board.size, pos // board.size
        b.dir = rng.choice(DIRECTIONS)
        b.alive = rng.random() > 0.12
        b.respawn = 0 if b.alive else rng.randrange(1, 6)
    return game


def fixture_boards():
    board = practice_map(1001, "sparse")
    # Winds, each pass through a point at (20, 20) accelerated by the map.
    def scenario(mine, theirs, dir_a="R", dir_b="D"):
        game = Game(board)
        for beam, position, heading in zip(game.beams, (mine, theirs), (dir_a, dir_b)):
            beam.x, beam.y = position
            beam.dir = heading
        return game

    game = scenario((20, 20), (26, 23))
    game.trail[game.idx(20, 20)] = 0
    game.trail[game.idx(22, 20)] = 1
    yield board, game, ("R", "D")
    game = scenario((20, 20), (26, 23))
    game.trail[game.idx(20, 20)] = 0
    game.owner[game.idx(22, 20)] = 0
    yield board, game, ("R", "D")
    game = scenario((19, 20), (21, 20), "R", "L")
    yield board, game, ("R", "L")
    game = scenario((20, 20), (21, 20), "R", "L")
    game.owner[game.idx(21, 20)] = 0
    game.owner[game.idx(20, 20)] = 1
    yield board, game, ("R", "L")
    game = scenario((24, 20), (31, 20))
    game.trail[game.idx(26, 20)] = 0
    game.beams[1].alive = False
    game.beams[1].respawn = 1
    yield board, game, ("R", "D")
    game = scenario((15, 20), (25, 20), "L", "R")
    for side, y in ((0, 19), (1, 21)):
        for x in range(16, 24):
            game.trail[game.idx(x, y)] = side
    yield board, game, ("L", "R")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 1001])
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--branch-every", type=int, default=17)
    parser.add_argument("--synthetic", type=int, default=200)
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    binary = HERE / "verify-engine-row"
    header = HERE / "research3" / "s60_engine.hpp"
    flags = ["-O3"] if not args.sanitize else ["-O1", "-g", "-fsanitize=undefined", "-fno-sanitize-recover"]
    subprocess.run(["g++", "-std=c++17", "-DS60_PORTABLE_BITS=1", *flags,
                    f'-DS60_ENGINE_HEADER="{header}"',
                    str(HERE / "verify_engine.cpp"), "-o", str(binary)], check=True)
    count = 0
    events_seen = Counter()
    for board, game, commands in fixture_boards():
        engine = CppBot(str(binary), board, 0, game.max_turns, 10)
        try:
            events_seen.update(x["t"] for x in validate(engine, game, commands))
            count += 1
        finally:
            engine.close()
    for seed in args.seeds:
        board = practice_map(seed, "native")
        ref = Game(board, max_turns=args.turns)
        boxer_cls, hunter_cls = load_strategy(str(HERE.parent / "boxer.py")), load_strategy("hunter")
        bots = [cls(SimpleNamespace(map=board, seat=i, max_turns=ref.max_turns))
                for i, cls in enumerate((boxer_cls, hunter_cls))]
        engine = CppBot(str(binary), board, 0, ref.max_turns, 10)
        rng = random.Random(seed)
        try:
            for _ in range(ref.max_turns):
                commands = [bot.act(turn_state(ref.copy(), i, [ref.score(0), ref.score(1)]))
                            for i, bot in enumerate(bots)]
                events_seen.update(event["t"] for event in validate(engine, ref, commands))
                count += 1
                if ref.turn % args.branch_every == 0:
                    for branch in product((*DIRECTIONS, None), repeat=2):
                        events_seen.update(event["t"] for event in validate(engine, ref, branch))
                        count += 1
                ref.step(commands)
            for _ in range(args.synthetic):
                case = random_board_snapshot(board, rng)
                commands = [rng.choice((*DIRECTIONS, None)) for _ in (0, 1)]
                events_seen.update(event["t"] for event in validate(engine, case, commands))
                count += 1
        finally:
            engine.close()
    print(json.dumps({"compared": count, "observed_events": events_seen, "sanitized": args.sanitize}))


if __name__ == "__main__":
    main()
