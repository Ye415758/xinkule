"""Fork games at the first probe and reconstruct the previous late reversals."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from matchup_benchmark import BASELINE, OPPONENTS, export, fixed_case
from head_to_head import PythonBot, at_seat
from s60_arena import Game
from wind_arena import practice_map


def make_game(seed, profile, size, seat, rival, path):
    board = practice_map(seed, profile, size)
    game = Game(board)
    bots = [PythonBot(source, board, side, 600)
            for side, source in enumerate(at_seat(path, OPPONENTS[rival], seat))]
    return game, bots


def scores(game):
    return tuple(game.score(i) for i in (0, 1))


def act(bots, game):
    points = scores(game)
    return [bot.act(game, points)[0] for bot in bots]


def record_branch(game, bots, seat, commands, *, all_events=False):
    commands_log = [[], []]
    timeline = []
    first = None
    before = scores(game)
    while not game.done:
        for log, command in zip(commands_log, commands):
            log.append(command)
        events = game.step(commands)
        if any(e["t"] in ("close", "down", "cut", "respawn") for e in events):
            beam = game.beams[seat]
            sample = {"turn": game.turn, "score": scores(game),
                      "events": [e for e in events if e["t"] in ("close", "down", "cut", "respawn")],
                      "loc": [beam.x, beam.y, beam.dir]}
            if first is None and any(e.get("s") == seat and e["t"] in ("close", "down") for e in events):
                first = sample
            if all_events or first is None or sample["turn"] <= first["turn"] + 20:
                timeline.append(sample)
        if not game.done:
            commands = act(bots, game)
    return {"starting_score": before, "first_outcome": first, "score": scores(game),
            "winner": game.winner, "commands": ["".join(log) for log in commands_log], "events": timeline,
            "triggers": dict(getattr(getattr(bots[seat], "strategy", None), "experiment_counts", {}))}


def probe_fork(job):
    seed, profile, size, seat, rival, path = job
    game, bots = make_game(seed, profile, size, seat, rival, BASELINE)
    challenger = PythonBot(path, game.map, seat, 600)
    setup = {"seed": seed, "profile": profile, "size": size, "seat": seat, "rival": rival}
    for _ in range(70):
        baseline = bots[seat].strategy
        candidate = challenger.strategy
        # The shadow strategy shares the baseline's mutable planning state at
        # the start of each turn, while keeping its own first-circle tracker.
        candidate.plan, candidate.expected = baseline.plan, baseline.expected
        candidate.recent = baseline.recent.copy()
        new = challenger.act(game, scores(game))[0]
        old = act(bots, game)
        if candidate.probe_turn == game.turn and new != old[seat]:
            alternate = old.copy()
            alternate[seat] = new
            shadow = deepcopy(bots)
            shadow[seat] = challenger
            return {**setup, "fork_turn": game.turn + 1, "baseline_command": old[seat],
                    "probe_command": new, "escape": record_branch(game.copy(), bots, seat, old),
                    "probe": record_branch(game.copy(), shadow, seat, alternate)}
        game.step(old)
        if candidate.first_circle_done or any(e.get("s") == seat and e["t"] in ("close", "down") for e in game.events):
            break
    return {**setup, "fork_turn": None}


def reversal(job):
    seed, profile, size, seat, rival, path = job
    game, bots = make_game(seed, profile, size, seat, rival, path)
    return {"seed": seed, "size": size, "profile": profile, "seat": seat, "rival": rival,
            **record_branch(game, bots, seat, act(bots, game), all_events=True)}


def defend_reversal(job):
    seed, profile, size, seat, rival, bait_path, defense_path = job
    game, bots = make_game(seed, profile, size, seat, rival, bait_path)
    while game.turn < 400:
        game.step(act(bots, game))
    shadow = deepcopy(bots)
    shadow[seat] = PythonBot(defense_path, game.map, seat, 600)
    baseline, candidate = bots[seat].strategy, shadow[seat].strategy
    candidate.plan, candidate.expected = baseline.plan, baseline.expected
    candidate.recent = baseline.recent.copy()
    return {"seed": seed, "size": size, "profile": profile, "seat": seat, "rival": rival,
            "fork_turn": game.turn + 1,
            "control": record_branch(game.copy(), bots, seat, act(bots, game), all_events=True),
            "defense": record_branch(game.copy(), shadow, seat, act(shadow, game), all_events=True)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("fork", "reversal", "defense"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--probe-extra-slack", type=float, default=0)
    args = parser.parse_args()
    if not 0 <= args.probe_extra_slack <= 3 or (args.probe_extra_slack and args.mode != "fork"):
        parser.error("probe slack must be between 0 and 3 and only applies to fork")
    with TemporaryDirectory() as temp, args.out.open("x", encoding="utf-8") as log:
        path = Path(temp) / "candidate.py"
        if args.mode == "fork":
            export(path, ("first-circle",))
            if args.probe_extra_slack:
                with path.open("a", encoding="utf-8") as source:
                    source.write(f"""

class Strategy(Strategy):
    def _choose_probe(self, game, home, enemy_home, threats, evaluated, value, plan):
        adjusted, selected = super()._choose_probe(
            game, home, enemy_home, threats, evaluated, value - {args.probe_extra_slack!r}, plan
        )
        return max(value, adjusted), selected
""")
            maps = [fixed_case("41x41-104729"), fixed_case("41x41-130363"),
                    fixed_case("41x41-262147"), fixed_case("41x41-327673")]
            jobs = [(*case, seat, rival, path) for case in maps
                    for rival in ("boxer", "pressure-rival", "forcing-rival") for seat in (0, 1)]
            run = probe_fork
        elif args.mode == "reversal":
            export(path, ("bait",))
            jobs = [(2183145949, "vertical", 29, seat, rival, path)
                    for seat, rival in ((0, "pressure-rival"), (1, "forcing-rival"))]
            run = reversal
        else:
            export(path, ("bait",))
            defense = Path(temp) / "defense.py"
            export(defense, ("protect-lead",))
            jobs = [(2183145949, "vertical", 29, seat, rival, path, defense)
                    for seat, rival in ((0, "pressure-rival"), (1, "forcing-rival"))]
            run = defend_reversal
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for row in pool.map(run, jobs):
                if args.mode == "fork":
                    row["probe_extra_slack"] = args.probe_extra_slack
                print(json.dumps(row), file=log, flush=True)


if __name__ == "__main__":
    main()
