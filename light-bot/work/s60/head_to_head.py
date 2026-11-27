"""Compare two frozen C++ strategies directly and against matched Python references."""
import argparse
import json
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from time import perf_counter_ns

from s60_arena import CppBot, Game, HERE, ROOT, DIRECTIONS, compile_driver, percentiles, turn_state
from arena import load_strategy
from types import SimpleNamespace
from wind_arena import PROFILES, REFERENCE_SOURCES, practice_map


class PythonBot:
    def __init__(self, reference, board, seat, turns):
        cls = load_strategy(REFERENCE_SOURCES.get(reference, reference))
        self.strategy = cls(SimpleNamespace(map=board, seat=seat, max_turns=turns))
        self.seat = seat

    def act(self, game, scores):
        state = turn_state(game.copy(), self.seat, scores)
        start = perf_counter_ns()
        command = self.strategy.act(state)
        elapsed = (perf_counter_ns() - start) / 1_000
        if command not in DIRECTIONS:
            raise ValueError(f"invalid Python response on turn {game.turn + 1}: {command!r}")
        return command, elapsed, None


def at_seat(first, other, seat):
    return (first, other) if seat == 0 else (other, first)


def make_bot(spec, board, seat, turns, timeout, handles):
    label, language, path = spec
    if language == "cpp":
        bot = CppBot(path, board, seat, turns, timeout)
        handles.callback(bot.close)
        return bot
    return PythonBot(path, board, seat, turns)


class TerritoryLedger:
    """Track end-of-turn acquisitions and ownership 25 and 50 turns later."""

    def __init__(self, game):
        self.previous = game.owner.copy()
        self.due = defaultdict(list)
        self.stats = [
            {"from_neutral": 0, "from_opponent": 0, "close_weighted_gain": 0,
             "retention": {str(delay): {"eligible": 0, "owned": 0} for delay in (25, 50)}}
            for _ in range(2)
        ]

    def record(self, game, events):
        closures = [event for event in events if event["t"] == "close"]
        if closures:
            for event in closures:
                self.stats[event["s"]]["close_weighted_gain"] += event["gain"]
            acquired = [[], []]
            for cell, (old, new) in enumerate(zip(self.previous, game.owner)):
                if old != new and new >= 0:
                    acquired[new].append(cell)
                    self.stats[new]["from_neutral" if old < 0 else "from_opponent"] += 1
            for delay in (25, 50):
                self.due[game.turn + delay].append((delay, acquired))
            self.previous = game.owner.copy()
        for delay, acquired in self.due.pop(game.turn, ()):
            for seat, cells in enumerate(acquired):
                sample = self.stats[seat]["retention"][str(delay)]
                sample["eligible"] += len(cells)
                sample["owned"] += sum(game.owner[cell] == seat for cell in cells)


def run_match(job, *, track_territory=False, track_experiment=False, record_commands=False):
    group, participants, seat, seed, profile, turns, played, timeout, *dimensions = job
    board = practice_map(seed, profile, *dimensions)
    game = Game(board, max_turns=turns)
    ledger = TerritoryLedger(game) if track_territory else None
    events = {name: [0, 0] for name in ("cut", "selfcut", "close", "down", "crash", "respawn")}
    act_times = [[], []]
    driver_roundtrips = [[], []]
    checkpoints = {}
    first_close = [None, None]
    front = {}
    streams = [[], []]
    timeline = []
    route_decisions = []
    if track_experiment:
        spawn_distances = [board.distances(board.calib[1 - s]) for s in (0, 1)]
    with ExitStack() as handles:
        bots = [make_bot(spec, board, i, turns, timeout, handles) for i, spec in enumerate(participants)]
        observers = ([getattr(getattr(bot, "strategy", None), "observe_outcome", None)
                      for bot in bots] if track_experiment else ())
        init_roundtrip = [round(bot.init_us, 3) if isinstance(bot, CppBot) else None for bot in bots]
        for _ in range(played):
            scores = tuple(game.score(i) for i in (0, 1))
            commands = []
            for i, bot in enumerate(bots):
                cmd, act, local = bot.act(game, scores)
                commands.append(cmd)
                act_times[i].append(act)
                if local is not None:
                    driver_roundtrips[i].append(local)
            turn_events = game.step(commands)
            for observe in observers:
                if observe is not None:
                    observe(turn_events)
            if record_commands:
                for stream, command in zip(streams, commands):
                    stream.append(command)
                for seat_index, bot in enumerate(bots):
                    decision = getattr(getattr(bot, "strategy", None), "selected_rule", None)
                    if decision:
                        rule, path = decision
                        route_decisions.append({"turn": game.turn, "seat": seat_index,
                                                "rule": rule, "route": "".join("URDL"[d] for d in path)})
                if turn_events:
                    timeline.append({"turn": game.turn, "events": turn_events,
                                     "score": [game.score(s) for s in (0, 1)]})
            if ledger is not None:
                ledger.record(game, turn_events)
            for event in turn_events:
                if event["t"] in events:
                    events[event["t"]][event["s"]] += 1
                if track_experiment and event["t"] == "close" and first_close[event["s"]] is None:
                    first_close[event["s"]] = game.turn
            if game.turn in (50, 100, 200, 300, 450, 600) or game.turn == played:
                checkpoints[game.turn] = [game.score(0), game.score(1)]
                if track_experiment:
                    front[game.turn] = [max(distances[board.calib[s]]
                                            - distances[k % board.size, k // board.size]
                                            for k, owner in enumerate(game.owner) if owner == s)
                                        for s, distances in enumerate(spawn_distances)]
        if track_experiment:
            counters = [dict(getattr(getattr(bot, "strategy", None), "experiment_counts", {}))
                        for bot in bots]
    winner, reason = (game.winner, game.reason) if game.done else game.decide()
    return {
        "group": group, "participants": [label for label, language, path in participants],
        "seat": seat, "seed": seed, "size": board.size, "profile": profile, "turns": game.turn, "completed": game.done,
        "winner": winner, "reason": reason, "events": events, "checkpoints": checkpoints,
        "act_timing": [percentiles(samples) for samples in act_times],
        "driver_roundtrips": [percentiles(samples) if samples else None for samples in driver_roundtrips],
        "init_roundtrip_us": init_roundtrip, **game.metrics(),
        **({"territory": ledger.stats} if ledger is not None else {}),
        **({"experiment": counters, "first_close": first_close, "front": front} if track_experiment else {}),
        **({"commands": ["".join(stream) for stream in streams], "timeline": timeline,
            "route_decisions": route_decisions}
           if record_commands else {}),
    }


def margin(row, seat):
    return row["score"][seat] - row["score"][1 - seat]


def summarize(rows):
    groups = defaultdict(lambda: defaultdict(int))
    paired = defaultdict(dict)
    for row in rows:
        seat = row["seat"]
        label, opponent = row["participants"][seat], row["participants"][1 - seat]
        stats = groups[f"{label} vs {opponent}"]
        stats["games"] += 1
        stats["wins"] += row["winner"] == seat
        stats["ties"] += row["winner"] is None
        stats["margin_sum"] += margin(row, seat)
        stats["cut_sum"] += row["events"]["cut"][seat]
        stats["down_sum"] += row["events"]["down"][seat]
        stats["close_sum"] += row["events"]["close"][seat]
        stats["act_max_us"] = max(stats["act_max_us"], row["act_timing"][seat]["max_us"])
        stats["act_over_200ms"] += row["act_timing"][seat]["above_200ms"]
        if row["group"] == "references":
            key = row["seed"], row["profile"], seat, opponent
            paired[key][label] = row
    deltas = defaultdict(lambda: defaultdict(int))
    for (_, _, seat, opponent), records in paired.items():
        if not {"candidate", "incumbent"} <= records.keys():
            continue
        candidate, incumbent = records["candidate"], records["incumbent"]
        change = margin(candidate, seat) - margin(incumbent, seat)
        group = deltas[opponent]
        group["games"] += 1
        group["margin_delta"] += change
        group["better_margin"] += change > 0
        group["same_margin"] += change == 0
        group["worse_margin"] += change < 0
        group["win_delta"] += (candidate["winner"] == seat) - (incumbent["winner"] == seat)
        for key in ("cut", "down", "close"):
            group[f"{key}_delta"] += candidate["events"][key][seat] - incumbent["events"][key][seat]
    for stats in groups.values():
        stats["losses"] = stats["games"] - stats["wins"] - stats["ties"]
    return {"summary": groups, "paired_reference_deltas": deltas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=HERE / "research" / "strategy.hpp")
    parser.add_argument("--incumbent", type=Path, default=ROOT / "output" / "s60" / "strategy.hpp")
    parser.add_argument("--candidate-mode", type=int, default=60)
    parser.add_argument("--incumbent-mode", type=int, default=60)
    parser.add_argument("--candidate-binary", type=Path)
    parser.add_argument("--incumbent-binary", type=Path)
    parser.add_argument("--mode", choices=("all", "head", "references"), default="all")
    parser.add_argument("--opponents", nargs="+", default=["boxer", "hunter"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 1001])
    parser.add_argument("--profiles", nargs="+", choices=PROFILES, default=["native"])
    parser.add_argument("--cases", nargs="+", help="explicit pairs like 42:native 1001:horizontal")
    parser.add_argument("--seats", nargs="+", type=int, choices=(0, 1), default=[0, 1])
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--play-turns", type=int)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--timeout-ms", type=float, default=1500)
    parser.add_argument("--cxx", default=os.environ.get("CXX", "g++"))
    parser.add_argument("--flag", action="append", default=[])
    parser.add_argument("--compile-only", action="store_true")
    args = parser.parse_args()
    played = args.turns if args.play_turns is None else args.play_turns
    if not 1 <= played <= args.turns:
        parser.error("play-turns must be between 1 and turns")
    if not args.timeout_ms > 0 or args.jobs < 1:
        parser.error("timeout and jobs must be positive")
    maps = []
    if args.cases:
        for item in args.cases:
            try:
                seed_text, profile = item.split(":", 1)
                seed = int(seed_text)
                if profile not in PROFILES:
                    raise ValueError(f"invalid wind profile {profile!r}")
            except ValueError as err:
                parser.error(f"invalid map case {item!r}: {err}")
            maps.append((seed, profile))
    else:
        maps = [(seed, profile) for seed in args.seeds for profile in args.profiles]

    def freeze(label, header, supplied_binary, mode):
        binary = supplied_binary.resolve() if supplied_binary else HERE / f"head-{label}-{os.getpid()}"
        if not supplied_binary:
            binary = compile_driver(header, binary, mode, args.cxx, args.flag)
        return label, "cpp", str(binary)

    candidate = freeze("candidate", args.candidate, args.candidate_binary, args.candidate_mode)
    incumbent = freeze("incumbent", args.incumbent, args.incumbent_binary, args.incumbent_mode)
    if args.compile_only:
        print(json.dumps({"candidate_binary": candidate[2], "incumbent_binary": incumbent[2]}))
        return
    opponents = []
    for reference in args.opponents:
        if "=" in reference:
            name, path = reference.split("=", 1)
        else:
            name = path = reference
        opponents.append((name, "python", path))
    jobs = []

    def add(group, positions, seat, seed, profile):
        jobs.append((group, positions, seat, seed, profile, args.turns, played, args.timeout_ms / 1000))

    for seed, profile in maps:
        for seat in args.seats:
            if args.mode in ("all", "head"):
                add("head", at_seat(candidate, incumbent, seat), seat, seed, profile)
            if args.mode in ("all", "references"):
                for reference in opponents:
                    for strategy in (candidate, incumbent):
                        add("references", at_seat(strategy, reference, seat), seat, seed, profile)

    def collect(result):
        rows = []
        for row in result:
            print(json.dumps(row, sort_keys=True), flush=True)
            rows.append(row)
        return rows

    if args.jobs == 1:
        rows = collect(map(run_match, jobs))
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            rows = collect(pool.map(run_match, jobs))
    print(json.dumps(summarize(rows), sort_keys=True))


if __name__ == "__main__":
    main()
