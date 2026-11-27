"""Run a persistent compiled C++ strategy against archived-reference opponents."""
import argparse
import hashlib
import json
import os
import queue
import select
import subprocess
import sys
import threading
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from types import SimpleNamespace


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from arena import DIRECTIONS, Game, ROOT, WORK, board_rows, load_strategy, turn_state
from wind_arena import PROFILES, REFERENCE_SOURCES, practice_map


def encode_start(board, seat, turns):
    rows = [f"{board.size} {seat} {turns}", *board.terrain,
            " ".join(str(v) for point in board.calib for v in point),
            str(len(board.boost_zones))]
    for zone in board.boost_zones:
        rows.append(" ".join(str(v) for v in
                             (*zone.marker, len(zone.cells), *(v for cell in zone.cells for v in cell))))
    return "\n".join(rows) + "\n"


def encode_turn(game, score):
    header = (game.turn + 1, *score, *game.lead_turns, *game.time_us)
    rows = [" ".join(map(str, header))]
    for beam in game.beams:
        rows.append(f"{beam.x} {beam.y} {beam.dir} {int(beam.alive)} {beam.speed} {beam.respawn}")
    rows.extend(board_rows(game.owner, game.map.size))
    rows.extend(board_rows(game.trail, game.map.size))
    return "\n".join(rows) + "\n"


def percentiles(samples):
    ordered = sorted(samples)
    pos95 = (len(ordered) * 95 + 99) // 100 - 1
    return {"median_us": round(median(ordered), 3),
            "p95_us": round(ordered[pos95], 3),
            "max_us": round(ordered[-1], 3),
            "above_200ms": sum(x > 200_000 for x in ordered)}


class CppBot:
    def __init__(self, binary, board, seat, turns, timeout):
        self.timeout = timeout
        self.proc = subprocess.Popen(
            [binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
        )
        self.reader = None
        if os.name == "nt":
            # Windows select() cannot wait on a subprocess pipe.
            self.replies = queue.SimpleQueue()
            self.reader = threading.Thread(target=self._read_replies, daemon=True)
            self.reader.start()
        try:
            start = perf_counter_ns()
            self.write(encode_start(board, seat, turns))
            ready = self.read(timeout=max(10, timeout))
            self.init_us = (perf_counter_ns() - start) / 1_000
            if ready != "ready":
                raise ValueError(f"expected readiness signal, received {ready!r}")
        except BaseException:
            self.close()
            raise

    def write(self, payload):
        self.proc.stdin.write(payload)
        self.proc.stdin.flush()

    def _read_replies(self):
        try:
            for line in self.proc.stdout:
                self.replies.put(line)
        finally:
            self.replies.put("")

    def read(self, timeout=None):
        limit = self.timeout if timeout is None else timeout
        if self.reader is None:
            readable, _, _ = select.select([self.proc.stdout], [], [], limit)
            if not readable:
                raise TimeoutError(f"C++ worker did not reply within {limit} seconds")
            reply = self.proc.stdout.readline()
        else:
            try:
                reply = self.replies.get(timeout=limit)
            except queue.Empty:
                raise TimeoutError(f"C++ worker did not reply within {limit} seconds") from None
        if not reply:
            raise RuntimeError(f"C++ worker exited during game, status {self.proc.poll()}")
        return reply.strip()

    def act(self, game, scores):
        payload = encode_turn(game, scores)
        start = perf_counter_ns()
        self.write(payload)
        reply = self.read()
        roundtrip_us = (perf_counter_ns() - start) / 1_000
        parts = reply.split()
        if len(parts) != 2 or parts[0] not in DIRECTIONS:
            raise ValueError(f"invalid C++ reply on turn {game.turn + 1}: {reply!r}")
        return parts[0], float(parts[1]), roundtrip_us

    def close(self):
        if self.proc.poll() is None:
            try:
                self.write("0\n")
                self.proc.wait(timeout=1)
            except (BrokenPipeError, subprocess.TimeoutExpired):
                self.proc.kill()
                self.proc.wait()
        self.proc.stdin.close()
        if self.reader is not None:
            self.reader.join()
        self.proc.stdout.close()


def compile_driver(header, binary, mode, cxx, flags):
    command = [cxx]
    if Path(cxx).stem.lower() == "zig":
        command.append("c++")
    command.extend(["-std=c++17", "-O3", "-DNDEBUG", "-Wall", "-Wextra", "-Wpedantic",
                    f"-I{HERE}", f'-DS60_STRATEGY_HEADER="{header.resolve().as_posix()}"'])
    if mode is not None:
        command.append(f"-DS60_MODE={mode}")
    if os.name == "nt":
        binary = binary.with_suffix(".exe")
    temporary = binary.with_name(f"{binary.stem}.tmp-{os.getpid()}{binary.suffix}")
    command.extend([*flags, str(HERE / "driver.cpp"), "-o", str(temporary)])
    try:
        subprocess.run(command, check=True)
        temporary.replace(binary)
    finally:
        temporary.unlink(missing_ok=True)
    return binary


def run_match(job):
    label, binary, opponent, seed, profile, seat, turns, played, timeout = job
    board = practice_map(seed, profile)
    game = Game(board, max_turns=turns)
    rival_seat = 1 - seat
    rival_class = load_strategy(REFERENCE_SOURCES.get(opponent, opponent))
    rival = rival_class(SimpleNamespace(map=board, seat=rival_seat, max_turns=turns))
    compiled = CppBot(binary, board, seat, turns, timeout)
    act_times, roundtrip_times = [], []
    events_by_actor = {name: [0, 0] for name in ("cut", "selfcut", "close", "down", "crash", "respawn")}
    snapshots = {}
    try:
        for _ in range(played):
            scores = tuple(game.score(i) for i in (0, 1))
            commands = [None, None]
            commands[seat], act_us, roundtrip_us = compiled.act(game, scores)
            commands[rival_seat] = rival.act(turn_state(game.copy(), rival_seat, scores))
            if commands[rival_seat] not in DIRECTIONS:
                raise ValueError(f"invalid Python reply on turn {game.turn + 1}: {commands[rival_seat]!r}")
            act_times.append(act_us)
            roundtrip_times.append(roundtrip_us)
            for event in game.step(commands):
                kind = event["t"]
                if kind in events_by_actor:
                    events_by_actor[kind][event["s"]] += 1
            if game.turn in (50, 100, 200, 300, 450, 600):
                snapshots[game.turn] = [game.score(0), game.score(1)]
    finally:
        compiled.close()
    winner, reason = (game.winner, game.reason) if game.done else game.decide()
    return {
        "variant": label, "opponent": opponent, "seed": seed, "profile": profile, "seat": seat,
        "turns": game.turn, "completed": game.done, "winner": winner, "reason": reason, **game.metrics(),
        "events": events_by_actor, "snapshots": snapshots,
        "cpp_init_roundtrip_us": round(compiled.init_us, 3),
        "cpp_act": percentiles(act_times),
        "cpp_driver_roundtrip": percentiles(roundtrip_times),
    }


def summarize(rows):
    grouped = defaultdict(lambda: defaultdict(int))
    for row in rows:
        s = row["seat"]
        result = grouped[row["variant"], row["opponent"]]
        result["matches"] += 1
        result["wins"] += s == row["winner"]
        result["ties"] += row["winner"] is None
        result["margin_sum"] += row["score"][s] - row["score"][1 - s]
        result["max_cpp_act_us"] = max(result["max_cpp_act_us"], row["cpp_act"]["max_us"])
        result["max_cpp_driver_roundtrip_us"] = max(result["max_cpp_driver_roundtrip_us"],
                                                  row["cpp_driver_roundtrip"]["max_us"])
        result["act_over_200ms"] += row["cpp_act"]["above_200ms"]
    for result in grouped.values():
        result["losses"] = result["matches"] - result["wins"] - result["ties"]
    return {f"{variant} vs {opponent}": result for (variant, opponent), result in grouped.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--header", type=Path, default=ROOT / "output" / "s60" / "strategy.hpp")
    parser.add_argument("--binary", type=Path, help="existing driver to skip compilation")
    parser.add_argument("--modes", "--mode", type=int, nargs="+", help="compile with one S60_MODE per variant")
    parser.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    parser.add_argument("--flag", action="append", default=[], help="additional compiler argument, e.g. --flag=-g")
    parser.add_argument("--compile-only", action="store_true")
    parser.add_argument("--opponents", "--references", nargs="+", default=["boxer", "hunter"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 1001])
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=["native"])
    parser.add_argument("--seats", nargs="+", type=int, choices=(0, 1), default=[0, 1])
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--play-turns", type=int)
    parser.add_argument("--timeout-ms", type=float, default=1500)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    played = args.turns if args.play_turns is None else args.play_turns
    if not 1 <= played <= args.turns:
        parser.error("play-turns must be between 1 and turns")
    if args.timeout_ms <= 0:
        parser.error("timeout-ms must be positive")
    variants = []
    if args.binary is None:
        for mode in args.modes or [None]:
            label = "default" if mode is None else str(mode)
            source = hashlib.sha256(args.header.resolve().as_posix().encode()).hexdigest()[:8]
            binary = HERE / f"driver-{label}-{source}"
            binary = compile_driver(args.header, binary, mode, args.cxx, args.flag)
            variants.append((label, str(binary)))
    else:
        variants.append((args.binary.name, str(args.binary.resolve())))
    if args.compile_only:
        print(json.dumps({"binaries": variants}))
        return
    jobs = [(label, binary, opposed, seed, profile, seat, args.turns, played, args.timeout_ms / 1000)
            for seed in args.seeds for profile in args.profiles for seat in args.seats
            for opposed in args.opponents for label, binary in variants]

    def collect(results):
        rows = []
        for result in results:
            print(json.dumps(result, sort_keys=True), flush=True)
            rows.append(result)
        return rows

    if args.jobs == 1:
        rows = collect(map(run_match, jobs))
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            rows = collect(pool.map(run_match, jobs))
    print(json.dumps({"summary": summarize(rows)}, sort_keys=True))


if __name__ == "__main__":
    main()
