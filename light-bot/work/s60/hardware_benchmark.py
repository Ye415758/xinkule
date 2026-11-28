"""Compare frozen bots and an identical native kernel on Linux under a CPU/memory limit."""
import argparse
from collections import defaultdict
from ctypes import sizeof, c_int
import json
import os
from pathlib import Path
from random import Random
import resource
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace

import head_to_head as arena
from league import POOL, frozen_spec
from matchup_benchmark import fixed_search_source, source_record
from s60_arena import Game
from wind_arena import practice_map


BASE = POOL / "versions/Python-Bends-NoBait/Python-Bends-NoBait.py"
WAVE = POOL / "versions/Python-Wave/strategy_wave.py"
CASES = ((5917207, "vertical", 600, 41), (3110158201, "horizontal", 600, 41),
         (1473916705, "native", 600, 41))


def timing(samples):
    ordered = sorted(samples)
    return {"p50_us": median(ordered), "p95_us": ordered[(95 * len(ordered) + 99) // 100 - 1],
            "p99_us": ordered[(99 * len(ordered) + 99) // 100 - 1], "max_us": ordered[-1],
            "above_200ms": sum(t > 200000 for t in ordered)}


def rss(pid):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1])
    return None


def compare_kernel(base, hybrid, *, wave_compare=False):
    rng = Random(971037)
    for seed, profile, _, size in CASES:
        board = practice_map(seed, profile, size)
        game = Game(board)
        init = SimpleNamespace(map=board, seat=0, max_turns=600)
        pure = arena.load_strategy(base)(init)
        native = arena.load_strategy(hybrid)(init)
        wave = arena.load_strategy(WAVE)(init) if wave_compare else None
        if wave:
            enemy_cells = [k for k, side in enumerate(game.owner) if side == 1]
            enemy_home = sum(pure.bits[k] for k in enemy_cells)
        times = [[], [], []] if wave else [[], []]
        passable = [cell for cell, tile in enumerate(board.tiles) if tile != "#"]
        for i in range(90):
            enemy = game.beams[1]
            enemy.alive = i % 4 != 0
            enemy.respawn = i % 5 + 1
            enemy.x, enemy.y = divmod(rng.choice(passable), size)[::-1]
            enemy.dir = rng.choice("URDL")
            limit = rng.choice((2, 8, 16, 30))
            results = {}
            order = [i % 2, 1 - i % 2]
            if wave:
                order = [0, 1, 2]
                rng.shuffle(order)
            for mode in order:
                bot = (pure, native, wave)[mode]
                start = perf_counter_ns()
                result = bot._enemy_arrivals(game, limit)
                if wave:
                    if mode == 2:
                        nearest = next((t for t, mask in enumerate(result) if mask & enemy_home), limit + 2)
                        result = result, nearest
                    else:
                        masks, distances = result
                        nearest = min(distances[k] for k in enemy_cells)
                        result = masks, nearest
                times[mode].append((perf_counter_ns() - start) / 1000)
                results[mode] = result
            if any(result != results[0] for result in results.values()):
                raise AssertionError(f"arrival mismatch at {size}x{size}, sample {i}")
        yield {"type": "kernel", "seed": seed, "profile": profile, "size": size, "samples": len(times[0]),
               "python": timing(times[0]), "hybrid": timing(times[1]),
               "native_move_table_bytes": len(native.native_moves) * sizeof(c_int),
               **({"python_wave": timing(times[2])} if wave else {})}


def check_actions(base, hybrid, root):
    pure_path = fixed_search_source(base, root / "pure-fixed.py")
    hybrid_path = fixed_search_source(hybrid, root / "hybrid-fixed.py")
    for seed, profile, turns, size in CASES:
        board = practice_map(seed, profile, size)
        game = Game(board, max_turns=turns)
        pure = arena.PythonBot(str(pure_path), board, 0, turns)
        native = arena.PythonBot(str(hybrid_path), board, 0, turns)
        rival = arena.PythonBot("greedy", board, 1, turns)
        for _ in range(150):
            scores = tuple(game.score(i) for i in (0, 1))
            a, _, _ = pure.act(game, scores)
            b, _, _ = native.act(game, scores)
            if a != b:
                raise AssertionError(f"fixed search diverged on {size}x{size}, turn {game.turn + 1}")
            game.step([a, rival.act(game, scores)[0]])
        yield {"type": "actions", "seed": seed, "profile": profile, "size": size, "matched": game.turn}


def measured_match(job):
    samples = [[], []]
    memory = {}
    original = arena.make_bot

    class TimedBot:
        def __init__(self, bot, seat):
            self.bot = bot
            self.seat = seat

        def __getattr__(self, name):
            return getattr(self.bot, name)

        def act(self, game, scores):
            start = perf_counter_ns()
            result = self.bot.act(game, scores)
            samples[self.seat].append((perf_counter_ns() - start) / 1000)
            return result

    def make_bot(spec, board, seat, turns, timeout, handles):
        bot = original(spec, board, seat, turns, timeout, handles)
        if isinstance(bot, arena.CppBot):
            def collect():
                memory[seat] = rss(bot.proc.pid)
            handles.callback(collect)
        return TimedBot(bot, seat)

    arena.make_bot = make_bot
    try:
        result = arena.run_match(job)
    finally:
        arena.make_bot = original
    result["local_call"] = [timing(sample) for sample in samples]
    result["cpp_peak_rss_kib"] = memory
    result["python_runner_peak_rss_kib"] = rss(os.getpid())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--wave-kernel-only", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        cxx = os.environ.get("CXX", "g++")
        kernel = Path(__file__).with_name("arrival_kernel.cpp")
        lib = root / "arrivals.so"
        subprocess.run([cxx, "-std=c++17", "-O3", "-shared", "-fPIC", str(kernel), "-o", str(lib)],
                       check=True)
        os.environ["LIGHT_BOT_ARRIVAL_LIBRARY"] = str(lib)
        extension = kernel.with_name("native_arrivals.py")
        hybrid = root / "hybrid.py"
        hybrid.write_bytes(BASE.read_bytes() + b"\n\n" + extension.read_bytes())
        specs = {"Python": ("Python", "python", str(BASE)), "Hybrid": ("Hybrid", "python", str(hybrid))}
        if not args.wave_kernel_only:
            for name in ("S53", "S60-original"):
                specs[name] = frozen_spec(name, root / name)
        pairs = (("Python", "S53"), ("Hybrid", "S53"), ("Python", "S60-original"),
                 ("Hybrid", "S60-original"), ("Python", "Hybrid"))
        with args.out.open("x", encoding="utf-8") as log:
            def emit(row):
                print(json.dumps(row), file=log, flush=True)

            emit({"type": "setup", "cpu_affinity": sorted(os.sched_getaffinity(0)),
                  "address_space_limit_bytes": resource.getrlimit(resource.RLIMIT_AS)[0],
                  "cases": CASES, "baseline": source_record(BASE), "kernel": source_record(kernel),
                  "extension": source_record(extension),
                  **({"wave": source_record(WAVE)} if args.wave_kernel_only else {"pairs": pairs})})
            for row in compare_kernel(BASE, hybrid, wave_compare=args.wave_kernel_only):
                emit(row)
            if args.wave_kernel_only:
                return
            for row in check_actions(BASE, hybrid, root):
                emit(row)
            totals = defaultdict(lambda: [0, 0, 0])
            for seed, profile, turns, size in CASES:
                for a, b in pairs:
                    for seat in (0, 1):
                        pair = arena.at_seat(specs[a], specs[b], seat)
                        job = ("hardware", pair, seat, seed, profile, turns, turns, 1.5, size)
                        row = measured_match(job)
                        if not row["completed"]:
                            raise RuntimeError("Incomplete hardware benchmark")
                        totals[a, b][0 if row["winner"] == seat else 2 if row["winner"] is None else 1] += 1
                        emit({"type": "match", **row})
            emit({"type": "summary", "head_to_head": {f"{a} vs {b}": t for (a, b), t in totals.items()}})


if __name__ == "__main__":
    main()
