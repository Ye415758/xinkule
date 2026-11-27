"""Regression positions for gaps and two-step closure rules."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from rule_benchmark import VARIANTS
from verify_matchup import fixture, place
from matchup_benchmark import export
from arena import load_strategy


def test_gap(strategy):
    game, bot = fixture(strategy)
    ring = {game.idx(x, y) for x in range(7, 14) for y in range(7, 14)
            if x in (7, 13) or y in (7, 13)}
    gate = game.idx(10, 7)
    home = sum(bot.bits[k] for k in ring - {gate})
    assert bot._gate_candidates(game.idx(9, 7), home, 0, 0, perf_counter() + 1) & bot.bits[gate]
    assert not bot._gate_candidates(game.idx(9, 7), home & ~bot.bits[game.idx(11, 7)],
                                    0, 0, perf_counter() + 1) & bot.bits[gate]


def set_rings(game):
    game.owner[:] = [-1] * len(game.owner)
    for side, lo, hi in ((0, 5, 15), (1, 8, 12)):
        for y in range(lo, hi + 1):
            for x in range(lo, hi + 1):
                if x in (lo, hi) or y in (lo, hi):
                    game.owner[game.idx(x, y)] = side
    places = ((6, 5), (9, 8))
    for side, (x, y) in enumerate(places):
        place(game.beams[side], x, y, "R")
        game.owner[game.idx(x, y)] = -1
        game.trail[game.idx(x, y)] = side


def test_sync(strategy):
    game, bot = fixture(strategy)
    set_rings(game)
    assert bot._shared_cells(game, 1, 1)
    shared = game.idx(10, 10)
    assert bot._simulate(game, 1, 1)[0].owner[shared] == -1
    game, bot = fixture(strategy, wind={(5, 5)})
    set_rings(game)
    place(game.beams[0], 5, 5, "R")
    game.trail[game.idx(6, 5)] = -1
    game.trail[game.idx(5, 5)] = 0
    assert not bot._shared_cells(game, 1, 1)
    after, events = bot._simulate(game, 1, 1)
    assert sum(e["t"] == "close" for e in events) == 2
    assert after.owner[shared] == 0


def test_landing(strategy):
    game, bot = fixture(strategy, wind={(8, 8)})
    set_rings(game)
    place(game.beams[1], 8, 8, "R")
    game.trail[game.idx(9, 8)] = -1
    game.trail[game.idx(8, 8)] = 1
    landing = game.idx(10, 8)
    _, control = bot._simulate(game, 0, 1)
    after, defense = bot._simulate(game, 1, 1)
    assert any(e["t"] == "close" and e["s"] == 1 for e in control)
    assert not any(e["t"] == "close" and e["s"] == 1 for e in defense)
    assert after.beams[1].alive and after.owner[landing] == 0


def test_wind(strategy):
    game, bot = fixture(strategy, wind={(8, 10), (10, 12)})
    game.owner[:] = [-1] * len(game.owner)
    place(game.beams[0], 8, 10, "R")
    place(game.beams[1], 10, 12, "U")
    home = game.idx(9, 10)
    mark = game.idx(8, 10)
    game.owner[home] = 0
    game.trail[mark] = 0
    assert bot._first_step_closes(mark, (1,), bot.bits[home], bot.bits[mark])
    after, events = bot._simulate(game, 1, 0)
    assert any(e["t"] == "close" and e["s"] == 0 for e in events)
    assert not after.beams[0].alive
    assert not bot._survives_route(game, (1,), perf_counter() + 1)
    bot.followed = "wind_close", (1,)
    bot.observe_outcome(events)
    assert bot.experiment_counts["wind_close_closed"] == 1 and bot.followed is None


def main():
    with TemporaryDirectory() as tmp:
        for name, test in (("gap", test_gap), ("sync-close", test_sync), ("wind-close", test_wind), ("steal-landing", test_landing)):
            path = Path(tmp) / f"{name}.py"
            export(path, VARIANTS[name])
            test(load_strategy(path))
    print("one-cell gate, simultaneous vs separated closure, stolen landing, and wind collision passed")


if __name__ == "__main__":
    main()
