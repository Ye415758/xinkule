"""v18 vs v19 威胁场对照：证明 v19 的 R 在 t>=SUICIDE_DELAY 时包含对手出生点邻域。

用法: python claude/lab/check_v19_threat.py [seed] [profile] [turns]
"""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "work" / "s60"))
sys.path.insert(0, str(ROOT / "work"))
sys.path.insert(0, str(ROOT / "claude"))
from head_to_head import PythonBot  # noqa: E402
from s60_arena import turn_state  # noqa: E402
from arena import Game, load_strategy  # noqa: E402
from wind_arena import practice_map  # noqa: E402


def neighborhood(strat, cell, radius=1):
    """对手出生点 cell 周围 (切比雪夫半径 radius) 所有可通行格的位图。"""
    n = strat.n
    y, x = divmod(cell, n)
    bits = 0
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            yy, xx = y + dy, x + dx
            if 0 <= yy < n and 0 <= xx < n:
                bits |= 1 << (yy * n + xx)
    return bits & strat.passable


def main(seed=1823015290, profile="native", turns=12):
    board = practice_map(int(seed), profile)
    game = Game(board, max_turns=600)
    seat = 0
    opp = str(ROOT / "claude" / "lab" / "archetypes" / "smallloop.py")
    bots = [PythonBot(str(ROOT / "claude" / "versions" / "v18.py"), board, seat, 600),
            PythonBot(opp, board, 1 - seat, 600)]
    v18 = bots[seat].strategy
    v19 = load_strategy(str(ROOT / "claude" / "versions" / "v19.py"))(
        SimpleNamespace(map=board, seat=seat, max_turns=600))
    SUICIDE_DELAY = type(v19).act.__globals__.get("SUICIDE_DELAY")
    print(f"seed={seed} profile={profile} n={v18.n} rival spawn={v18.spawn[v18.rival]} "
          f"SUICIDE_DELAY={SUICIDE_DELAY}")
    spawn_bit = 1 << v18.spawn[v18.rival]
    hood = neighborhood(v18, v18.spawn[v18.rival], 1)
    ok = True
    for t in range(int(turns)):
        scores = tuple(game.score(i) for i in (0, 1))
        state = turn_state(game.copy(), seat, scores)
        # 同一个 TurnState 喂给两份策略（v19 为旁路副本，不参与对局）
        v19.act(state)
        cmds = [b.act(game, scores)[0] for b in bots]
        en = state.beams[1 - seat]
        f18s, f19s = v18.first_time(v18.R, spawn_bit), v19.first_time(v19.R, spawn_bit)
        f18h, f19h = v18.first_time(v18.R, hood), v19.first_time(v19.R, hood)
        # 不变量：v19.R >= v18.R；且 t>=SUICIDE_DELAY 时 v19.R[t] >= R0[t-SUICIDE_DELAY]
        superset = all((v19.R[k] & v18.R[k]) == v18.R[k] for k in range(len(v18.R)))
        inc = all((v19.R[k] & v19.R0[k - SUICIDE_DELAY]) == v19.R0[k - SUICIDE_DELAY]
                  for k in range(SUICIDE_DELAY, len(v19.R)))
        ok &= superset and inc and f19s <= SUICIDE_DELAY
        print(f"turn={state.turn:3d} enemy_alive={en.alive} enemy=({en.x},{en.y}) "
              f"first_time(spawn) v18={f18s} v19={f19s} | first_time(spawn+-1) v18={f18h} v19={f19h} "
              f"| v19_superset_v18={superset} R0-merged={inc} len(R0) v18={len(v18.R0)} v19={len(v19.R0)}")
        game.step(cmds)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
