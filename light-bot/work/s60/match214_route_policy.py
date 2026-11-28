"""Optional geometric and midgame scoring rules for the NoBait planner."""


class Match214RoutePolicy(Strategy):
    def __init__(self, init):
        super().__init__(init)
        self.zone = 0
        self.expansion_targets = 0
        self.route_adjustments = {}
        self.passable = self.capturable | self.bases[0] | self.bases[1]
        split = self.size // 2
        self.quadrants = tuple(
            sum(bit for k, bit in enumerate(self.bits)
                if (self.cols[k] >= split) == east and (self.rows[k] >= split) == south)
            & self.passable
            for south in (False, True) for east in (False, True)
        )

    def _danger_zone(self, trail):
        if POPCOUNT(trail) < 3:
            return 0
        left = top = self.size
        right = bottom = 0
        while trail:
            bit = trail & -trail
            k = bit.bit_length() - 1
            left, right = min(left, self.cols[k]), max(right, self.cols[k])
            top, bottom = min(top, self.rows[k]), max(bottom, self.rows[k])
            trail ^= bit
        left, right = max(0, left - 1), min(self.size - 1, right + 1)
        top, bottom = max(0, top - 1), min(self.size - 1, bottom + 1)
        row = ((1 << (right - left + 1)) - 1) << left
        return sum(row << (y * self.size) for y in range(top, bottom + 1)) & self.capturable

    def _prepare_route_policy(self, game, pos, home, enemy_trail):
        self.route_adjustments.clear()
        self.zone = self._danger_zone(enemy_trail) if "danger-zone" in self.features else 0
        self.expansion_targets = 0
        if self.zone:
            self.experiment_counts["danger_zone_turn"] += 1
        if "second-expansion" not in self.features or not 200 <= game.turn <= 500:
            return
        local = next(region for region in self.quadrants if self.bits[pos] & region)
        if POPCOUNT(home & local) * 100 < POPCOUNT(local) * 68:
            return
        self.expansion_targets = self.capturable & ~home & ~local
        self.experiment_counts["expansion_turn"] += bool(self.expansion_targets)

    def _route_adjustment(self, pos, plan):
        if not (self.zone or self.expansion_targets):
            return 0
        if plan not in self.route_adjustments:
            entered = 0
            for direction in plan:
                pos, first, second = self.moves[pos][direction]
                entered |= first | second
            penalty = min(2.0, 0.12 * POPCOUNT(entered & self.zone))
            bonus = min(1.6, 0.20 * POPCOUNT(entered & self.expansion_targets))
            self.route_adjustments[plan] = bonus - penalty
        return self.route_adjustments[plan]

    def _keep_route(self, game, plan):
        beam = game.beams[self.seat]
        adjustment = self._route_adjustment(game.idx(beam.x, beam.y), plan)
        if adjustment < -0.3 or (self.expansion_targets and adjustment <= 0):
            self.experiment_counts["route_reconsidered"] += 1
            return False
        return super()._keep_route(game, plan)

    def act(self, state):
        self.zone = self.expansion_targets = 0
        self.route_adjustments.clear()
        return super().act(state)


Strategy = Match214RoutePolicy
