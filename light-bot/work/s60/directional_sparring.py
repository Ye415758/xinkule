"""Two independent geometric preferences on the existing long-loop planner."""


class CentralSparring(Strategy):
    def __init__(self, init):
        super().__init__(init)
        mine, theirs = (init.map.distances(init.map.calib[s]) for s in (self.seat, self.rival))
        self.central = sum(self.bits[i] for i, (x, y) in enumerate(zip(self.cols, self.rows))
                           if (x, y) in mine and abs(mine[x, y] - theirs[x, y]) <= 7)

    def act(self, state):
        game = state.game
        enemy = game.beams[self.rival]
        self.contest_middle = game.turn >= 55
        self.enemy_outside = enemy.alive and not (self.bits[game.idx(enemy.x, enemy.y)] & self.central)
        return super().act(state)

    def _route_value(self, trail, turns, home, enemy_home, current, threats, caution, remaining):
        value = super()._route_value(trail, turns, home, enemy_home, current, threats, caution, remaining)
        if not self.contest_middle or trail & threats[turns]:
            return value
        claim = self._claim(home, trail)
        if self.style == "adaptive":
            weight = 0.10 if self.enemy_outside else 0.025
            return value + min(5, weight * POPCOUNT(claim & self.central)
                               + weight * POPCOUNT(claim & enemy_home))
        # Reward closures connecting to more than one interior boundary cell.
        left = (home & self.from_left) << 1
        right = (home & self.from_right) >> 1
        up, down = home >> self.size, home << self.size
        contacts = (left & (right | up | down)) | (right & (up | down)) | (up & down)
        return value + min(4, 0.16 * POPCOUNT(claim & self.central)
                           + 0.28 * POPCOUNT(trail & contacts & self.central))
