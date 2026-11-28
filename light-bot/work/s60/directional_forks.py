"""Run same-prefix directional decisions with both bots free to respond."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from directional_benchmark import BASELINE, VARIANTS, specs
from head_to_head import PythonBot
from league import POOL, ROOT, frozen_spec
from matchup_benchmark import fixed_search_source
from review_matches import Game, practice_map, replay, verify_trace


CASES = (
    (ROOT / "output/experiments/match214-large-loop.jsonl", 25, 89, 160),
    (POOL / "random-2026112841.jsonl", 28, 505, 540),
    (POOL / "random-2026112841.jsonl", 27, 505, 540),
)


def prepare_prefix(record, source_paths, first):
    board = practice_map(record["seed"], record["profile"], record["size"])
    game = Game(board, max_turns=record["turns"])
    bots = [PythonBot(str(path), board, seat, game.max_turns)
            for seat, path in enumerate(source_paths)]
    for turn, recorded in enumerate(zip(*record["commands"]), 1):
        if turn == first:
            break
        before = tuple(game.score(i) for i in (0, 1))
        for bot in bots:
            bot.act(game, before)
        game.step(recorded)
    return game, bots


def branch(prefix, focus, candidate, first, last):
    game, bots = prefix
    game, bots = game.copy(), deepcopy(bots)
    if candidate:
        original = bots[focus].strategy
        bots[focus] = PythonBot(str(candidate), game.map, focus, game.max_turns)
        bots[focus].strategy.__dict__.update(original.__dict__)
    bots[focus].strategy.experiment_counts.clear()
    initial = game.score(focus) - game.score(1 - focus)
    commands, closures = ([], []), []
    for turn in range(first, last + 1):
        before = tuple(game.score(i) for i in (0, 1))
        moves = tuple(bot.act(game, before)[0] for bot in bots)
        for stream, move in zip(commands, moves):
            stream.append(move)
        events = game.step(moves)
        if any(e["t"] == "close" for e in events):
            margin = game.score(focus) - game.score(1 - focus)
            closures.append({"turn": turn, "margin": margin,
                             "closers": [e["s"] for e in events if e["t"] == "close"]})
    return {"initial_margin": initial, "end_margin": game.score(focus) - game.score(1 - focus),
            "commands": ["".join(stream) for stream in commands], "closures": closures,
            "counts": bots[focus].strategy.experiment_counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as directory, args.out.open("x", encoding="utf-8") as sink:
        root = Path(directory)
        paths = specs(root, VARIANTS)
        fixed = {name: fixed_search_source(paths[name][2], root / f"fixed-{name}.py")
                 for name in (BASELINE, *VARIANTS)}
        for log, line, first, last in CASES:
            trace = root / f"{log.stem}-{line}.json"
            replay(log, line, trace)
            verify_trace(trace, BASELINE)
            record = json.loads(trace.read_text())
            baseline = []
            for name in record["participants"]:
                if name == BASELINE:
                    baseline.append(fixed[name])
                else:
                    path = frozen_spec(name, root / name)[2]
                    baseline.append(fixed_search_source(path, root / f"fixed-{name}.py"))
            focus = record["participants"].index(BASELINE)
            prefix = prepare_prefix(record, baseline, first)
            results = {BASELINE: branch(prefix, focus, None, first, last)}
            for name in VARIANTS:
                results[name] = branch(prefix, focus, fixed[name], first, last)
            print(json.dumps({"archive": log.name, "line": line, "first": first, "last": last,
                              "archived_score": record["original_score"], "replay_score": record["score"],
                              "results": results}), file=sink, flush=True)


if __name__ == "__main__":
    main()
