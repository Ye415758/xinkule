"""Check the follow-up strategies at their changed decision points."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from verify_matchup import fixture, place
from matchup_benchmark import export
from arena import load_strategy, turn_state


def verify_timing(strategy):
    game, bot = fixture(strategy, {(8, 10)})
    pos = game.idx(8, 10)
    step1 = bot.bits[game.idx(9, 10)]
    step2 = bot.bits[game.idx(10, 10)]
    start = bot.bits[pos]
    route = (1,)
    home = step2
    # The wind's second substep can cut the line created by its first substep.
    other = bot.bits[game.idx(7, 10)]
    assert bot._clear_timed_route(pos, route, home, 0, 0, [(other, 0)])
    assert not bot._clear_timed_route(pos, route, home, 0, 0, [(0, step1)])
    assert not bot._clear_timed_route(pos, route, home, start, 0, [(start, 0)])
    assert not bot._clear_timed_route(pos, route, home, 0, step1, [(0, 0)])
    # Closing on the first substep still leaves a second movement interaction.
    assert not bot._clear_timed_route(pos, route, step1, other, 0, [(0, step2)])
    # Reachable targets keep the wind step and heading constraints.
    first, second = next(bot._movement_frames(pos, 1))
    assert first & step1 and second & step2
    assert not first & other
    game, bot = fixture(strategy)
    future = bot.bits[game.idx(9, 9)]
    home = bot.bits[game.idx(8, 9)]
    route = (1, 0, 3)
    assert bot._clear_timed_route(pos, route, home, 0, 0, [(future, 0), (0, 0), (0, 0)])
    assert not bot._clear_timed_route(pos, route, home, 0, 0, [(0, 0), (0, 0), (future, 0)])


def verify_probe(strategy):
    game, bot = fixture(strategy)
    home, enemy = bot.bases
    threats = [0] * 15
    end = bot.bits[game.idx(9, 10)]
    threats[8] = end
    short = (0,) * 3
    long = (0,) * 8
    baseline = (1,) * 3
    bot._gain = lambda own, rival, marks, before: 20 if marks == end else 1
    chosen = bot._choose_probe(game, home, enemy, threats,
                               [(1, baseline, 0), (0.9, short, 0), (0.5, long, end)],
                               1, baseline)
    assert chosen == (1, short) and bot.probe_direction == 0
    chosen = bot._choose_probe(game, home, enemy, threats,
                               [(1, baseline, 0), (0.9, short, 0), (0.5, long, end)],
                               1.5, baseline)
    assert chosen == (1.5, baseline)
    game.beams[0].alive = False
    bot.act(turn_state(game, 0, (9, 9)))
    assert bot.first_circle_done


def verify_protection(strategy):
    game, bot = fixture(strategy)
    place(game.beams[0], 9, 10, "R")
    place(game.beams[1], 12, 10, "R")
    game.turn = 450
    for x in range(5, 10):
        game.trail[game.idx(x, 12)] = 1
    game.score = lambda seat: 25 if seat == 0 else 10
    bot._claim = lambda home, trail: sum(bot.bits[game.idx(x, 12)] for x in range(5, 14))
    bot._score = lambda owned, seat: owned.bit_count() * 2
    ranks = {0: (3, 0, False), 1: (3, 0, False), 2: (2, 0, False)}
    bot._lead_reply = lambda game, direction, reply: 9 if direction == 1 else -9
    assert bot._special_move(game, game.idx(9, 10), ranks, 150, perf_counter()) == 1
    assert bot._special_move(game, game.idx(9, 10), ranks, 250, perf_counter()) is None


def verify_followup(strategy):
    game, bot = fixture(strategy)
    bot.turn_start = perf_counter()
    home, enemy = bot.bases
    start = bot.spawns[0]
    a = (1,)
    b = (2,)
    a_marks = bot.bits[game.idx(6, 6)]
    b_marks = bot.bits[game.idx(7, 6)]
    from_a = bot._endpoint(start, a)
    bot._short_followup = lambda pos, heading, *args: 0.2 if pos == from_a else 4
    choices = [(1.0, a, a_marks), (0.8, b, b_marks)]
    # Force known positive immediate gains; the tested decision is the
    # difference in continuation value for equally viable first circles.
    bot._claim = lambda home, mark: mark
    bot._scores = lambda own, rival: own.bit_count()
    assert bot._choose_continuation(start, home, enemy, [0] * 12, choices, 1, a)[1] == b


def main():
    with TemporaryDirectory() as temp:
        root = Path(temp)
        for name, verify in (("trail-timing", verify_timing), ("first-circle", verify_probe),
                             ("protect-lead", verify_protection), ("two-circles", verify_followup)):
            source = root / f"{name}.py"
            export(source, (name,))
            verify(load_strategy(source))
    print("all four continuation decision checks passed")


if __name__ == "__main__":
    main()
