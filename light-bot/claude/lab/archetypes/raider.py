"""原型：突袭者——主动追击对手描线/光点，必要时回家；与领地型对手形成克制关系。"""
from arena import Greedy, DIRECTIONS, legal


class Strategy(Greedy):
    def __init__(self, init):
        super().__init__(init)

    def act(self, state):
        game = state.game
        s = self.seat
        me, enemy = game.beams[s], game.beams[1 - s]
        if not me.alive:
            return me.dir
        n = game.map.size
        my_trail = sum(1 for side in game.trail if side == s)
        rival = [(k % n, k // n) for k, side in enumerate(game.trail) if side == 1 - s]
        if my_trail > 12 or not enemy.alive:
            return super().act(state)
        targets = rival or [(enemy.x, enemy.y)]
        best, choice = None, me.dir
        for order, cmd in enumerate(legal(me.dir)):
            sim = game.copy()
            cmds = [enemy.dir, enemy.dir]
            cmds[s] = cmd
            sim.step(cmds)
            r = sim.beams[s]
            if not r.alive:
                rank = (False, 0, 0, -order)
            else:
                kills = enemy.alive and not sim.beams[1 - s].alive
                dist = min(abs(r.x - x) + abs(r.y - y) for x, y in targets)
                rank = (True, kills, -dist, -order)
            if best is None or rank > best:
                best, choice = rank, cmd
        return choice
