"""Target the new policy's decision points on reference-engine positions."""
from copy import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

from closure_benchmark import BASELINES, export_policy
from head_to_head import Game, load_strategy, practice_map
from verify_matchup import place


def fixture(source, walls=(), wind=()):
    board = copy(practice_map(130363, "native", 41))
    board.boost = set(wind)
    board.tiles = board.tiles.copy()
    for x, y in walls:
        board.tiles[y * board.size + x] = "#"
    board.terrain = tuple("".join(board.tiles[i:i + 41]) for i in range(0, len(board.tiles), 41))
    game = Game(board)
    return game, load_strategy(source)(SimpleNamespace(map=board, seat=0, max_turns=600))


def check_escape(source):
    game, bot = fixture(source, walls=((12, 10), (11, 9), (11, 11)))
    place(game.beams[0], 10, 10, "U")
    for x in (9, 10):
        game.owner[game.idx(x, 10)] = 0
    assert bot._filter_options(game, game.idx(10, 10), (1, 3), 30, perf_counter()) == (3,)
    assert bot._return_state(game.idx(20, 20), 1, bot.bits[0], 0, 1,
                             perf_counter() + 1) == "unknown"
    game, bot = fixture(source, walls=((13, 10), (12, 9), (12, 11)), wind=((10, 10),))
    place(game.beams[0], 10, 10, "U")
    for x in (8, 9, 10):
        game.owner[game.idx(x, 10)] = 0
    assert bot._filter_options(game, game.idx(10, 10), (1, 3), 30, perf_counter()) == (3,)


def check_intercept(source):
    game, bot = fixture(source)
    place(game.beams[0], 10, 10, "R")
    place(game.beams[1], 30, 30, "R")
    target = game.idx(11, 10)
    game.owner[target] = 0
    game.trail[target] = 1
    assert bot._exchange(game, perf_counter() + 1) == 2
    game.trail[target] = -1
    assert bot._exchange(game, perf_counter() + 1) == 0
    game, bot = fixture(source, walls=((12, 10), (11, 9), (11, 11)))
    place(game.beams[0], 11, 10, "R")
    assert bot._exchange(game, perf_counter() + 1) == -1


def check_enclosure(source):
    game, bot = fixture(source)
    x, y = game.map.calib[1]
    for dy in range(-3, 4):
        for dx in range(-3, 4):
            distance = max(abs(dx), abs(dy))
            if distance >= 2:
                game.owner[game.idx(x + dx, y + dy)] = 0 if distance == 3 else 1
    _, pending = bot._pending_enclosure(game)
    assert pending.bit_count() == 16 and not pending & bot.bases[1]
    gate = game.idx(x + 3, y)
    game.owner[gate] = -1
    assert not bot._pending_enclosure(game)[1]
    game.owner[gate] = 0
    place(game.beams[1], x, y, "D")
    place(game.beams[0], 1, 1, "R")
    game.owner[game.idx(1, 2)] = game.owner[game.idx(2, 2)] = 0
    route = bot._cash_enclosure(game, game.idx(1, 1),
                                bot._tactics(game, 1, game.score(0) - game.score(1), 600),
                                perf_counter() + 1)
    assert route
    for command in route:
        game.step(("URDL"[command], "D"))
    assert not any((pending >> i) & 1 and owner != 0 for i, owner in enumerate(game.owner))
    assert game.beams[1].alive and all(
        owner == 1 for owner, base in zip(game.owner, game.map.base) if base == 1)


def check_frontier(source):
    game, bot = fixture(source)
    game.turn = 69
    bot.directional_start = perf_counter()
    bot.pending = None
    bot.features = frozenset()
    pos = game.idx(20, 20)
    rival = bot.bits[game.idx(21, 20)]
    bot.middle = rival
    bot._claim = lambda home, marks: marks
    candidates = [(1.0, (3,), bot.bits[game.idx(19, 20)]), (0.99, (1,), rival)]
    _, selected = bot._choose_route(game, pos, 0, 0, [0, 0], candidates, 1.0, (3,))
    assert selected == (1,) and bot.pending == selected


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        for feature, check in (("escape", check_escape), ("intercept", check_intercept),
                               ("enclosure", check_enclosure), ("frontier", check_frontier)):
            path = Path(directory) / f"{feature}.py"
            export_policy(path, BASELINES[0], feature)
            check(path)
            print(f"{feature} passed")
