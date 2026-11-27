"""Check optical-board timing cases used by the experimental strategies."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace

from matchup_benchmark import export
from arena import Game, GameMap, load_strategy


def fixture(strategy, wind=(), walls=()):
    board = GameMap(3, 21)
    board.boost = set(wind)
    for x, y in walls:
        board.tiles[y * board.size + x] = "#"
    board.terrain = tuple("".join(board.tiles[k:k + board.size])
                          for k in range(0, len(board.tiles), board.size))
    game = Game(board)
    bot = strategy(SimpleNamespace(map=board, seat=0))
    return game, bot


def place(beam, x, y, direction):
    beam.x, beam.y, beam.dir = x, y, direction


def check_collision(strategy):
    game, bot = fixture(strategy)
    place(game.beams[0], 9, 10, "R")
    place(game.beams[1], 11, 10, "L")
    target = game.idx(10, 10)
    game.owner[target] = -1
    neutral, events = bot._simulate(game, 1, 3)
    assert any(e["t"] == "collide" for e in events)
    assert not any(beam.alive for beam in neutral.beams)
    game.owner[target] = 0
    owned, _ = bot._simulate(game, 1, 3)
    assert [beam.alive for beam in owned.beams] == [True, False]
    place(game.beams[1], 10, 10, "L")
    game.owner[game.idx(9, 10)] = 0
    swap, _ = bot._simulate(game, 1, 3)
    assert [beam.alive for beam in swap.beams] == [True, False]


def check_wind(strategy):
    game, bot = fixture(strategy, {(8, 10)})
    place(game.beams[0], 8, 10, "R")
    place(game.beams[1], 10, 11, "U")
    for x in (9, 10):
        game.owner[game.idx(x, 10)] = -1
    after, events = bot._simulate(game, 1, 0)
    assert not any(e["t"] == "collide" for e in events)
    assert any(e["t"] == "cut" and e["s"] == 0 for e in events)
    assert not after.beams[1].alive

    game, bot = fixture(strategy, {(8, 10), (12, 12)})
    place(game.beams[0], 8, 10, "R")
    place(game.beams[1], 12, 12, "U")
    game.trail[game.idx(10, 10)] = 1
    game.owner[game.idx(12, 11)] = -1
    game.owner[game.idx(12, 10)] = 1
    after, events = bot._simulate(game, 1, 0)
    assert not after.beams[1].alive
    assert not any(e["t"] == "close" and e["s"] == 1 for e in events)


def check_bait_reply(strategy):
    for walls, expected in ((((11, 9), (11, 11)), 1), (((11, 9),), None)):
        game, bot = fixture(strategy, walls=walls)
        place(game.beams[0], 9, 10, "R")
        place(game.beams[1], 11, 10, "L")
        game.trail[game.idx(9, 10)] = 0
        game.owner[game.idx(10, 10)] = -1
        pos = game.idx(9, 10)
        ranks = bot._tactics(game, 1, game.score(0) - game.score(1), 600)
        assert bot._special_move(game, pos, ranks, 600, perf_counter()) == expected


def check_reset(strategy):
    game, bot = fixture(strategy)
    mine, rival = game.beams
    mine.alive, mine.respawn = False, 1
    spawn = bot.spawns[0]
    game.trail[spawn] = 1
    place(rival, 10, 10, "R")
    for x, y in ((10, 9), (11, 10), (10, 11)):
        game.owner[game.idx(x, y)] = -1
    assert bot._force_reset_cut(game, None, 1, [10], perf_counter() + 1)
    game.owner[game.idx(11, 10)] = 1
    assert not bot._force_reset_cut(game, None, 1, [10], perf_counter() + 1)
    game.owner[game.idx(11, 10)] = -1
    assert not bot._force_reset_cut(game, None, 1, [0], perf_counter() + 1)
    mine.respawn = 2
    after, _ = bot._simulate(game, None, 1)
    assert not after.beams[0].alive and after.beams[0].respawn == 1
    assert after.beams[1].alive


def main():
    with TemporaryDirectory() as temp:
        source = Path(temp) / "matchup.py"
        export(source, ("bait", "reset"))
        strategy = load_strategy(source)
        check_collision(strategy)
        check_wind(strategy)
        check_bait_reply(strategy)
        check_reset(strategy)
    print("matchup collision, wind, and restart cases passed")


if __name__ == "__main__":
    main()
