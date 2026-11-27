"""Verify route generation and conservative early-intercept checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from challenge_candidates import ROUTE_CANDIDATES
from matchup_benchmark import export
from verify_matchup import fixture
from arena import load_strategy


def verify_bends(strategy):
    corridor = {(8, 10), (9, 10), (9, 9), (10, 9), (10, 8), (11, 8)}
    walls = {(x, y) for x in range(7, 13) for y in range(7, 12)} - corridor
    game, bot = fixture(strategy, walls=walls)
    pos = game.idx(8, 10)
    landing = game.idx(11, 8)
    home = bot.bits[pos] | bot.bits[landing]
    threats = [0] * 10
    args = pos, (1,), home, 0, 0, threats, 0.5, 9
    features = bot.features
    bot.features = features - {"bends"}
    regular = {item[2] for item in bot._find_routes(*args, perf_counter() + 1)}
    bot.features = features
    routes = bot._find_routes(*args, perf_counter() + 1)
    added = [item for item in routes if item[2] not in regular]
    assert added
    for _, _, route, marks in added:
        assert bot._check_route(pos, route, home, 0, 9) == (route, marks)
        assert route[0] == 1
    assert any(sum(a != b for a, b in zip(route, route[1:])) >= 4 for _, _, route, _ in added)


def verify_defense(strategy):
    game, bot = fixture(strategy, wind={(8, 10)})
    pos = game.idx(8, 10)
    through, target = game.idx(9, 10), game.idx(10, 10)
    home = bot.bits[pos] | bot.bits[through]
    trail = bot.bits[target]
    assert bot._return_lower_bound(pos, 1, trail) == 1
    assert bot._home_cut(pos, (1,), home, trail, [0, 0]) == 1
    assert bot._home_cut(pos, (1,), home, trail, [0, trail]) is None
    assert bot._home_cut(pos, (1,), bot.bits[pos], trail, [0, 0]) is None


def main():
    with TemporaryDirectory() as temp:
        for name, verify in (("Python-Bait-Bends", verify_bends), ("Python-Bait-Defense", verify_defense)):
            path = Path(temp) / f"{name}.py"
            export(path, ROUTE_CANDIDATES[name])
            verify(load_strategy(path))
    print("bent closures, wind timing and intercept gates passed")


if __name__ == "__main__":
    main()
