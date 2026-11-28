"""Compare every first-turn tactical rank to the frozen Python-leading Bot."""
import argparse
import random
from time import perf_counter_ns
from types import SimpleNamespace

from s60_arena import DIRECTIONS, Game, ROOT, load_strategy
from verify_engine import fixture_boards, random_board_snapshot
from wind_arena import practice_map


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=15, help="synthetic states per size")
    args = parser.parse_args()
    rng = random.Random(27029)
    old = load_strategy(str(ROOT / "output/bot_league/versions/Python-leading/strategy_leading.py"))
    new = load_strategy(str(ROOT / "output/strategy_fast.py"))
    cache = {}
    elapsed = [0, 0]
    states = 0
    quiet_pairs = 0

    def compare(board, game):
        nonlocal states, quiet_pairs
        for seat in (0, 1):
            if not game.beams[seat].alive:
                continue
            key = board, seat
            if key not in cache:
                init = SimpleNamespace(map=board, seat=seat, max_turns=game.max_turns)
                cache[key] = old(init), new(init)
            heading = "URDL".index(game.beams[seat].dir)
            margin = game.score(seat) - game.score(1 - seat)
            remaining = game.max_turns - game.turn
            ranks = []
            for i, bot in enumerate(cache[key]):
                start = perf_counter_ns()
                ranks.append(bot._tactics(game, heading, margin, remaining))
                elapsed[i] += perf_counter_ns() - start
            if ranks[0] != ranks[1]:
                raise AssertionError((board.id, game.turn, seat, ranks))
            a, b = game.beams
            if remaining > 1 and a.alive and b.alive and abs(a.x - b.x) + abs(a.y - b.y) > 4:
                known = [sum(outcome is not None for outcome in bot._quiet_outcomes(game, s).values())
                         for s in (0, 1)]
                quiet_pairs += known[0] * known[1]
            states += 1

    for board, game, _ in fixture_boards():
        compare(board, game)
    for seed, profile in ((104729, "native"), (130363, "horizontal"), (155921, "vertical"), (196613, "native")):
        board = practice_map(seed, profile, 41)
        game = Game(board)
        for _ in range(16):
            compare(board, game)
            game.step([rng.choice(DIRECTIONS) for _ in game.beams])
        game.turn = game.max_turns - 1
        compare(board, game)
        for _ in range(args.samples):
            compare(board, random_board_snapshot(board, rng))
        cache.clear()
    if not quiet_pairs:
        raise AssertionError("no independent moves exercised")
    print(f"{states} seat states matched, {quiet_pairs} move pairs on fast path; "
          f"tactics time {elapsed[0]/1e9:.3f}s baseline, {elapsed[1]/1e9:.3f}s candidate")


if __name__ == "__main__":
    main()
