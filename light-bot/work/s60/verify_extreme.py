"""Audit policy predictions against the optical reference engine on stress maps."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from directional_benchmark import match
from head_to_head import Game, PythonBot, at_seat, practice_map
from league import POOL, frozen_spec, random_cases
from wind_arena import map_metadata


DIRECTIONS = "URDL"


def legal(heading):
    return heading, (heading - 1) % 4, (heading + 1) % 4


def mask(field, seat):
    return sum(1 << k for k, owner in enumerate(field) if owner == seat)


def exact_tactics(game, seat):
    own, enemy = game.beams[seat], game.beams[1 - seat]
    ours = legal(DIRECTIONS.index(own.dir))
    replies = legal(DIRECTIONS.index(enemy.dir)) if enemy.alive else (None,)
    margin = game.score(seat) - game.score(1 - seat)
    outcomes = {}
    for direction in ours:
        survival = kills = wins = 0
        margins = []
        for reply in replies:
            commands = [None, None]
            commands[seat] = DIRECTIONS[direction]
            if reply is not None:
                commands[1 - seat] = DIRECTIONS[reply]
            state = game.copy()
            events = state.step(commands)
            survival += state.beams[seat].alive
            kills += enemy.alive and not state.beams[1 - seat].alive
            wins += state.winner == seat if state.done else 0
            margins.append((state.score(seat) - state.score(1 - seat) - margin)
                           if any(e["t"] == "close" for e in events) else 0)
        rank = (survival, min(margins), kills == len(replies), kills, wins)
        if game.max_turns - game.turn == 1:
            rank = rank[4], rank[1], rank[0], rank[3], rank[2]
        outcomes[direction] = rank
    return outcomes


def audit_state(game, bot, counts, counterexamples, streams, cap=2):
    seat = bot.seat
    enemy_seat = 1 - seat
    beam, enemy = game.beams[seat], game.beams[enemy_seat]
    if not beam.alive:
        return
    own = mask(game.owner, seat)
    rival = mask(game.owner, enemy_seat)
    trail = mask(game.trail, seat)
    rival_trail = mask(game.trail, enemy_seat)
    pos = game.idx(beam.x, beam.y)
    heading = DIRECTIONS.index(beam.dir)
    remaining = game.max_turns - game.turn
    counts["tactic_positions"] += 1
    predicted = bot._tactics(game, heading, game.score(seat) - game.score(enemy_seat), remaining)
    if predicted != exact_tactics(game, seat):
        counts["tactic_mismatch"] += 1
        counterexamples.append({"turn": game.turn, "seat": seat, "kind": "tactics"})

    claim = bot._claim(own, trail)
    counts["claim_masks"] += 1
    if claim != sum(1 << k for k in game.fill_cells(seat)):
        counts["claim_mismatch"] += 1

    ghost = game.copy()
    ghost.beams[enemy_seat].alive = False
    ghost.beams[enemy_seat].respawn = game.max_turns + 1
    ghost.trail[:] = [mark if mark == seat else -1 for mark in game.trail]
    # Evaluate candidate route geometry with the other beam out of play.
    candidates = bot._find_routes(pos, legal(heading), own, rival, trail, [0] * 23,
                                  0.0, min(22, remaining), perf_counter() + 0.012)
    chosen = sorted(candidates, reverse=True)[:cap]
    checked_live = False
    for _, _, route, projected in chosen:
        sim = ghost.copy()
        closed = False
        for n, direction in enumerate(route, 1):
            commands = [None, None]
            commands[seat] = DIRECTIONS[direction]
            events = sim.step(commands)
            if any(e["t"] == "close" and e["s"] == seat for e in events):
                closed = n == len(route)
                break
            if not sim.beams[seat].alive:
                break
        counts["closure_routes"] += 1
        actual = mask(sim.owner, seat) & ~own
        expanded = bot._claim(own, projected)
        counts["large_closures"] += expanded.bit_count() >= 80
        if not closed or actual != expanded:
            counts["closure_mismatch"] += 1
            if len(counterexamples) < 14:
                counterexamples.append({"turn": game.turn, "seat": seat, "kind": "closure",
                                        "commands": "".join(DIRECTIONS[d] for d in route),
                                        "actual": actual.bit_count(), "predicted": expanded.bit_count(),
                                        "closed_on_time": closed})
        if enemy.alive and expanded.bit_count() >= 80 and not checked_live:
            limit = game.turn + len(route)
            if limit <= len(streams[enemy_seat]):
                checked_live = True
                counts["live_large_routes"] += 1
                sim = game.copy()
                for n, direction in enumerate(route, 1):
                    commands = [None, None]
                    commands[seat] = DIRECTIONS[direction]
                    commands[enemy_seat] = streams[enemy_seat][game.turn + n - 1]
                    events = sim.step(commands)
                    if not sim.beams[seat].alive:
                        counts["live_large_down"] += 1
                        break
                    if any(e["t"] == "close" and e["s"] == seat for e in events):
                        counts["live_large_closed"] += 1
                        counts["live_large_same_claim"] += (mask(sim.owner, seat) & ~own) == expanded
                        break
    if enemy.alive and trail and hasattr(bot, "_cut_reply"):
        reply = bot._cut_reply(game.idx(enemy.x, enemy.y), DIRECTIONS.index(enemy.dir),
                               rival_trail, trail, perf_counter() + 0.004)
        if reply:
            counts["cut_proposals"] += 1
            sim = game.copy()
            for i, d in enumerate(reply):
                commands = [None, None]
                commands[enemy_seat] = DIRECTIONS[d]
                t = game.turn + i
                if t >= len(streams[seat]):
                    break
                commands[seat] = streams[seat][t]
                events = sim.step(commands)
                if any(e["t"] == "cut" and e["s"] == enemy_seat for e in events):
                    counts["cut_realized_against_trace"] += 1
                    break
                if not sim.beams[enemy_seat].alive or not sim.beams[seat].alive:
                    break


def geometry(board):
    map_metadata(board)
    counts = Counter(obstacles=board.tiles.count("#"), wind=len(board.boost))
    for x, y in board.boost:
        for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            def open_at(step):
                a, b = x + step * dx, y + step * dy
                return 0 <= a < 41 and 0 <= b < 41 and board.tiles[41 * b + a] != "#"
            counts["wind_second_step_crashes"] += open_at(1) and not open_at(2)
    if counts["wind_second_step_crashes"] == 0:
        raise AssertionError(f"{board.id} has no two-step traps")
    return dict(counts)


def wind_cases(board):
    """Verify the first and second substeps with actual board hazards."""
    lookup = ((0, -1), (1, 0), (0, 1), (-1, 0))
    walks = []
    for x, y in sorted(board.boost):
        for direction, (dx, dy) in enumerate(lookup):
            targets = [(x + step * dx, y + step * dy) for step in (1, 2)]
            free = [0 <= a < 41 and 0 <= b < 41 and board.tiles[b * 41 + a] != "#"
                    for a, b in targets]
            if free[0]:
                walks.append((free[1], x, y, direction, targets))
    crash = next(walk for walk in walks if not walk[0])
    cut = next(walk for walk in walks if walk[0] and board.base[
        walk[4][1][1] * 41 + walk[4][1][0]] == -1)

    def run(walk, mark):
        _, x, y, direction, targets = walk
        game = Game(board)
        own, enemy = game.beams
        own.x, own.y, own.dir = x, y, DIRECTIONS[direction]
        # Keep the opponent alive and outside its factory with no overlap.
        for cy in range(3, 38):
            found = next((cx for cx in range(3, 37)
                          if abs(cx - x) + abs(cy - y) > 9
                          and (cx, cy) not in board.boost
                          and all(board.tiles[cy * 41 + z] != "#" and board.base[cy * 41 + z] == -1
                                  for z in (cx, cx + 1))), None)
            if found is not None:
                enemy.x, enemy.y, enemy.dir = found, cy, "R"
                break
        else:
            raise AssertionError("no isolated position for the opposing beam")
        if mark:
            game.trail[game.idx(*targets[1])] = 1
        return game, game.step((own.dir, enemy.dir))

    game, events = run(crash, False)
    assert not game.beams[0].alive and any(e["t"] == "crash" and e["s"] == 0 for e in events)
    game, events = run(cut, True)
    assert game.beams[0].alive and not game.beams[1].alive
    assert any(e["t"] == "cut" and e["s"] == 0 for e in events)
    game, _ = run(cut, False)
    assert game.beams[0].alive and game.beams[1].alive
    return {"blocked_second_step": True, "cut_on_second_step": True, "no_old_mark_no_cut": True}


def audit(args, root):
    labels = json.loads((POOL / "standings.json").read_text())["active"]
    specs = {label: frozen_spec(label, root / label) for label in labels}
    for seed, profile, turns, size in random_cases(args.seed):
        board = practice_map(seed, profile, size)
        geo = geometry(board)
        for first, second in zip(labels[::2], labels[1::2]):
            for seat in (0, 1):
                participants = at_seat(specs[first], specs[second], seat)
                # Command traces from completed games provide independent audit positions.
                row = match(("extreme-audit", participants, seat, seed, profile,
                             turns, turns, 1.5, size))
                streams = row["commands"]
                game = Game(board, max_turns=turns)
                bots = [PythonBot(spec[2], board, i, turns).strategy for i, spec in enumerate(participants)]
                counts, defects = Counter(), []
                for commands in zip(*streams):
                    if game.turn % 19 == 0 or game.turn == turns - 1:
                        for bot in bots:
                            audit_state(game, bot, counts, defects, streams)
                    game.step(commands)
                yield {"seed": seed, "profile": profile, "participants": row["participants"],
                       "map": geo, "counts": counts, "examples": defects, "commands": streams}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rules-only", action="store_true")
    args = parser.parse_args()
    if args.rules_only:
        with args.out.open("x", encoding="utf-8") as sink:
            for seed, profile, _, size in random_cases(args.seed):
                board = practice_map(seed, profile, size)
                print(json.dumps({"seed": seed, "profile": profile, "map": geometry(board),
                                  "rules": wind_cases(board)}), file=sink)
        return
    with TemporaryDirectory() as directory, args.out.open("x", encoding="utf-8") as sink:
        for row in audit(args, Path(directory)):
            print(json.dumps(row), file=sink, flush=True)


if __name__ == "__main__":
    main()
