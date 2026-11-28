"""Compare close-race decisions after the same observed history."""
import argparse
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from head_to_head import PythonBot
from league import POOL, frozen_spec
from matchup_benchmark import fixed_search_source
from next_benchmark import VARIANTS, export_candidates
from review_matches import Game, practice_map, replay, verify_trace


CASES = ((101, 275), (107, 515), (107, 550), (108, 425))
FOCUS = VARIANTS[0]
CANDIDATE = "Python-NoBait-CloseRace"


def branch(record, turn, names, candidate=None):
    board = practice_map(record["seed"], record["profile"], record["size"])
    game = Game(board, max_turns=record["turns"])
    seat = record["participants"].index(FOCUS)
    bots = [PythonBot(str(source), board, i, game.max_turns) for i, source in enumerate(names)]
    first_commands = []
    largest_enemy_close = 0
    for step, recorded in enumerate(zip(*record["commands"]), start=1):
        if step == turn:
            if candidate is not None:
                original = bots[seat].strategy
                bots[seat] = PythonBot(str(candidate), board, seat, game.max_turns)
                strategy = bots[seat].strategy
                strategy.plan = original.plan
                strategy.expected = original.expected
                strategy.recent = original.recent.copy()
            bots[seat].strategy.experiment_counts.clear()
        before = tuple(game.score(i) for i in (0, 1))
        planned = tuple(bot.act(game, before)[0] for bot in bots)
        if step < turn:
            game.step(recorded)
            continue
        if len(first_commands) < 12:
            first_commands.append("".join(planned))
        events = game.step(planned)
        if any(event["t"] == "close" and event["s"] == 1 - seat for event in events):
            delta = game.score(1 - seat) - game.score(seat) - (before[1 - seat] - before[seat])
            largest_enemy_close = max(largest_enemy_close, delta)
    counts = Counter(bots[seat].strategy.experiment_counts)
    result = game.metrics()
    return {"margin": result["score"][seat] - result["score"][1 - seat],
            "score": result["score"], "winner": game.winner,
            "largest_enemy_close": largest_enemy_close, "first_commands": first_commands,
            "counts": counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    # Keep the source round fixed when relaunching after a promotion.
    log = POOL / "Python-Bends-Retain.jsonl"
    with TemporaryDirectory() as directory, args.out.open("x", encoding="utf-8") as sink:
        root = Path(directory)
        candidate = export_candidates(root)[CANDIDATE]
        fixed_candidate = fixed_search_source(candidate, root / "fixed-candidate.py")
        records = {}
        for line, turn in CASES:
            if line not in records:
                path = root / f"line-{line}.json"
                replay(log, line, path)
                verify_trace(path, FOCUS)
                records[line] = json.loads(path.read_text())
            record = records[line]
            sources = [fixed_search_source(frozen_spec(name, root / name)[2], root / f"fixed-{i}.py")
                       for i, name in enumerate(record["participants"])]
            row = {"source": log.name, "line": line, "branch_turn": turn,
                   "original_score": record["original_score"], "replay_score": record["score"],
                   "baseline": branch(record, turn, sources),
                   "candidate": branch(record, turn, sources, fixed_candidate)}
            print(json.dumps(row), file=sink, flush=True)


if __name__ == "__main__":
    main()
