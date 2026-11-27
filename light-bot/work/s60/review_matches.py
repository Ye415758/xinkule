"""Find replay cases in JSONL archives and reconstruct them from frozen bots."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from head_to_head import run_match
from league import POOL, frozen_spec, snapshot_hashes
from s60_arena import Game
from wind_arena import practice_map


def archive_matches(log):
    with log.open(encoding="utf-8") as source:
        for line, raw in enumerate(source, 1):
            row = json.loads(raw)
            if row.get("completed") and len(row.get("participants", ())) == 2:
                yield line, row


def score_margin(points, seat):
    return points[seat] - points[1 - seat]


def largest_drop(points):
    peak = max_seen = (0, 0)
    low = peak
    for turn, margin in points:
        if margin >= max_seen[1]:
            max_seen = turn, margin
        if max_seen[1] - margin > peak[1] - low[1]:
            peak, low = max_seen, (turn, margin)
    return {"points": peak[1] - low[1], "from_turn": peak[0], "to_turn": low[0]}


def inspect(log, focus, opponent, limit):
    summaries = defaultdict(Counter)
    cases = []
    for line, row in archive_matches(log):
        bots = row["participants"]
        if focus not in bots:
            continue
        seat = bots.index(focus)
        rival = bots[1 - seat]
        if opponent and rival != opponent:
            continue
        end = score_margin(row["score"], seat)
        result = "draws" if row["winner"] is None else "wins" if row["winner"] == seat else "losses"
        summaries[rival].update({result: 1, "net_margin": end})
        checkpoints = sorted((int(t), score_margin(s, seat)) for t, s in row.get("checkpoints", {}).items())
        checkpoints = [(t, m) for t, m in checkpoints if t != row["turns"]]
        checkpoints.append((row["turns"], end))
        if result == "losses":
            entry = {k: row[k] for k in ("seed", "size", "profile", "turns")}
            cases.append({"line": line, "opponent": rival, "seat": seat, **entry,
                          "margin": end, "checkpoint_drop": largest_drop(checkpoints),
                          "downs": row.get("events", {}).get("down")})
    cases.sort(key=lambda item: (-item["checkpoint_drop"]["points"], item["margin"], item["line"]))
    return {"log": str(log), "focus": focus, "opponents": dict(summaries), "review_cases": cases[:limit]}


def replay(log, line, out):
    row = next((row for number, row in archive_matches(log) if number == line), None)
    if row is None:
        raise ValueError("The specified line is not a completed match")
    if out.exists():
        raise FileExistsError(out)
    participants = row["participants"]
    with TemporaryDirectory() as temp:
        specs = tuple(frozen_spec(label, Path(temp) / f"seat-{seat}")
                      for seat, label in enumerate(participants))
        hashes = snapshot_hashes(participants)
        job = ("review", specs, row.get("seat", 0), row["seed"], row["profile"], row["turns"],
               row["turns"], 1.5, row["size"])
        result = run_match(job, track_territory=True, track_experiment=True, record_commands=True)
    with out.open("x", encoding="utf-8") as sink:
        json.dump({"source_log": str(log), "source_line": line, "original_score": row["score"],
                   "original_winner": row["winner"], "snapshot_hashes": hashes, **result},
                  sink, ensure_ascii=False, indent=2)
        sink.write("\n")
    return {"original_score": row["score"], "replay_score": result["score"], "output": str(out)}


def verify_trace(path, focus, before_turn=None):
    record = json.loads(path.read_text(encoding="utf-8"))
    commands = record["commands"]
    turns = record["turns"]
    if len(commands) != 2 or any(len(stream) != turns for stream in commands):
        raise ValueError("Both command streams must cover every turn")
    if before_turn is not None and not 1 <= before_turn <= turns:
        raise ValueError("--before-turn must be between 1 and the match length")
    board = practice_map(record["seed"], record["profile"], record["size"])
    game = Game(board, max_turns=turns)
    seat = record["participants"].index(focus)
    changes = []
    snapshot = None
    for pair in zip(*commands):
        if game.turn + 1 == before_turn:
            snapshot = {"next_turn": before_turn, "owner": game.owner.copy(), "trail": game.trail.copy(),
                        "beams": [beam.to_dict(side) for side, beam in enumerate(game.beams)],
                        **game.metrics(), "recorded_commands": pair}
        events = game.step(pair)
        if events:
            delta = game.score(seat) - game.score(1 - seat)
            changes.append((game.turn, delta))
    points = [game.score(0), game.score(1)]
    if not game.done or points != record["score"] or game.winner != record["winner"]:
        raise ValueError("Recorded commands did not reproduce the replay result")
    return {"participants": record["participants"], "focus": focus, "score": points,
            "winner": game.winner, "event_level_drop": largest_drop(changes),
            **({"snapshot": snapshot} if snapshot else {})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("inspect", help="rank losses by the biggest checkpoint drop")
    listing.add_argument("--log", type=Path, help="defaults to the current standings' match log")
    listing.add_argument("--focus", help="defaults to the current first-ranked bot")
    listing.add_argument("--opponent")
    listing.add_argument("--limit", type=int, default=10)
    rerun = sub.add_parser("replay", help="reconstruct a completed match from version snapshots")
    rerun.add_argument("--log", type=Path, required=True)
    rerun.add_argument("--line", type=int, required=True)
    rerun.add_argument("--out", type=Path, required=True)
    trace = sub.add_parser("verify-trace", help="verify commands and compute the event-level score drop")
    trace.add_argument("path", type=Path)
    trace.add_argument("--focus", required=True)
    trace.add_argument("--before-turn", type=int, help="include the position before this 1-based turn")
    args = parser.parse_args()
    if args.command == "inspect":
        if args.limit < 1:
            parser.error("--limit must be positive")
        standings = json.loads((POOL / "standings.json").read_text(encoding="utf-8"))
        result = inspect(args.log or (POOL / standings["match_log"]),
                         args.focus or standings["active"][0], args.opponent, args.limit)
    elif args.command == "replay":
        result = replay(args.log, args.line, args.out)
    else:
        result = verify_trace(args.path, args.focus, args.before_turn)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
