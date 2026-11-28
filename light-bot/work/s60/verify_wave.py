"""Compare cumulative opponent reach masks with the scalar move search."""
from random import Random
from time import perf_counter
from types import SimpleNamespace

from s60_arena import Game, ROOT, load_strategy
from verify_engine import random_board_snapshot
from wind_arena import practice_map


def main():
    rng = Random(27031)
    baseline = load_strategy(ROOT / "output/strategy_fast.py")
    candidate = load_strategy(ROOT / "output/strategy_wave.py")
    elapsed = [0.0, 0.0]
    comparisons = 0
    for seed, profile in ((104729, "native"), (130363, "horizontal"), (155921, "vertical"),
                          (196613, "native"), (262147, "native"), (327673, "native"), (27041, "native")):
        board = practice_map(seed, profile, 41)
        for seat in (0, 1):
            init = SimpleNamespace(map=board, seat=seat, max_turns=600)
            old, new = baseline(init), candidate(init)
            for sample in range(20):
                game = random_board_snapshot(board, rng)
                if sample % 2 == 0:
                    enemy = game.beams[1 - seat]
                    enemy.alive = False
                    enemy.respawn = 5
                for horizon in (0, 3, 5, 10, 30):
                    start = perf_counter()
                    expected, _ = old._enemy_arrivals(game, horizon)
                    elapsed[0] += perf_counter() - start
                    start = perf_counter()
                    actual = new._enemy_arrivals(game, horizon)
                    elapsed[1] += perf_counter() - start
                    if expected != actual:
                        raise AssertionError((seed, seat, sample, horizon))
                    comparisons += 1
    print(f"{comparisons} reach masks matched, scalar {elapsed[0]:.3f}s, bitboard {elapsed[1]:.3f}s")


if __name__ == "__main__":
    main()
