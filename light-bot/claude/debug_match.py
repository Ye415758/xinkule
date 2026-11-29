"""复现一局并打印我方每 N 回合的状态与决策统计。"""
import sys, json
from pathlib import Path
from types import SimpleNamespace
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "work" / "s60")); sys.path.insert(0, str(ROOT / "work"))
from head_to_head import PythonBot
from arena import Game
from wind_arena import practice_map
from evaluate import resolve

def main(cand, opp, seed, profile, seat, turns, every):
    board = practice_map(int(seed), profile)
    game = Game(board, max_turns=turns)
    bots = [None, None]
    bots[seat] = PythonBot(cand, board, seat, turns)
    bots[1-seat] = PythonBot(resolve(opp), board, 1-seat, turns)
    me = bots[seat].strategy
    log = []
    for t in range(turns):
        scores = tuple(game.score(i) for i in (0, 1))
        cmds = [b.act(game, scores)[0] for b in bots]
        ev = game.step(cmds)
        info = getattr(me, "debug", None)
        if info: log.append(info)
        for e in ev:
            if e["t"] in ("down", "cut", "close") and (e["t"] != "close" or e["s"] == seat):
                pass
        if game.turn % every == 0:
            b = game.beams[seat]
            trail = sum(1 for s in game.trail if s == seat)
            print(f"t={game.turn} score={game.score(seat)}:{game.score(1-seat)} pos=({b.x},{b.y}) alive={b.alive} trail={trail} {getattr(me,'debug','')}", flush=True)
    print(me.stats)

if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1], a[2], a[3], int(a[4]), int(a[5]), int(a[6]))
