"""逐次闭合记账：区分从中立格获得、从对方偷取、以及被对方偷取。"""
import sys
sys.path[:0] = ["claude", "work/s60", "work"]
from head_to_head import PythonBot
from arena import Game
from wind_arena import practice_map
from evaluate import resolve


def run(cand, opp, seed, profile, seat, turns=600):
    board = practice_map(seed, profile)
    game = Game(board, max_turns=turns)
    bots = [None, None]
    bots[seat] = PythonBot(cand, board, seat, turns)
    bots[1 - seat] = PythonBot(resolve(opp), board, 1 - seat, turns)
    acc = {s: {"closes": 0, "neutral": 0, "stolen": 0, "turns_out": 0} for s in (0, 1)}
    for _ in range(turns):
        before = list(game.owner)
        sc = tuple(game.score(i) for i in (0, 1))
        cmds = [b.act(game, sc)[0] for b in bots]
        ev = game.step(cmds)
        for s in (0, 1):
            k = game.idx(game.beams[s].x, game.beams[s].y)
            if game.beams[s].alive and game.owner[k] != s:
                acc[s]["turns_out"] += 1
        for e in ev:
            if e["t"] == "close":
                s = e["s"]
                acc[s]["closes"] += 1
                for k, (a, b) in enumerate(zip(before, game.owner)):
                    if b == s and a != s:
                        v = 3 if board.tiles[k] == "*" else 1
                        if a == -1:
                            acc[s]["neutral"] += v
                        else:
                            acc[s]["stolen"] += v
    me, en = acc[seat], acc[1 - seat]
    print(f"{profile} seat={seat} final {game.score(seat)}:{game.score(1-seat)} | "
          f"me closes={me['closes']} neutral={me['neutral']} stole={me['stolen']} out={me['turns_out']} | "
          f"enemy closes={en['closes']} neutral={en['neutral']} stole={en['stolen']} out={en['turns_out']}",
          flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    run(a[0], a[1], int(a[2]), a[3], int(a[4]))
