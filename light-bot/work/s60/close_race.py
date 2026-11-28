"""Compare our shortlisted closures against visible enemy closure routes."""


class CloseRaceStrategy(Strategy):
    def act(self, state):
        self.race_start = perf_counter()
        self.race_threats = None
        self.race_choice = ()
        return super().act(state)

    def _forecast_closures(self, game, home, enemy_home):
        if self.race_threats is not None:
            return self.race_threats
        self.race_threats = []
        remaining = game.max_turns - game.turn
        rival = game.beams[self.rival]
        if not rival.alive or game.turn < 70 or remaining < 3:
            return self.race_threats
        marks = sum(bit for bit, owner in zip(self.bits, game.trail) if owner == self.rival)
        if POPCOUNT(marks) < 8:
            return self.race_threats
        pos = game.idx(rival.x, rival.y)
        heading = DIRECTIONS.index(rival.dir)
        limit = min(12, remaining)
        # Reuse the frozen planner with the seats reversed. Search on the
        # current frontier and rank a few plausible replies by net swing.
        routes = super(MatchupStrategy, self)._find_routes(
            pos, legal_directions(heading), enemy_home, home, marks,
            [0] * (limit + 1), 0, limit, min(self.race_start + 0.060, perf_counter() + 0.004),
        )
        current = self._scores(home, enemy_home)
        ranked = []
        seen = set()
        for _, _, path, trace in sorted(routes, reverse=True)[:8]:
            if trace in seen:
                continue
            seen.add(trace)
            claim = self._claim(enemy_home, trace)
            loss = current - self._scores(home & ~claim, enemy_home | claim)
            if loss >= max(30, max(0, current) * 0.45) and claim & home:
                ranked.append((loss / (len(path) + 5), len(path), claim, trace))
        self.race_threats = sorted(ranked, reverse=True)[:3]
        if self.race_threats:
            self.experiment_counts["close_race_threat"] += 1
        return self.race_threats

    def _keep_route(self, game, plan):
        if game.turn < 70 or game.trail.count(self.rival) < 8:
            return super()._keep_route(game, plan)
        homes = [0, 0]
        for bit, owner in zip(self.bits, game.owner):
            if owner >= 0:
                homes[owner] |= bit
        forecasts = self._forecast_closures(game, homes[self.seat], homes[self.rival])
        # Keep the cached route if the newly visible threat has no earlier close.
        if any(turns <= len(plan) + 2 for _, turns, _, _ in forecasts):
            return False
        return super()._keep_route(game, plan)

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        value, plan = super()._choose_route(
            game, pos, home, enemy_home, threats, evaluated, value, plan
        )
        if not plan or not evaluated:
            return value, plan
        forecasts = self._forecast_closures(game, home, enemy_home)
        if not forecasts:
            return value, plan
        rows = sorted((row for row in evaluated if row[0] >= value - 1.0
                       and not row[2] & threats[len(row[1])]), reverse=True)
        shortlist = {}
        for row in rows:
            shortlist.setdefault(row[1][0], row)
        original = next((row for row in evaluated if row[1] == plan), None)
        if original is None:
            return value, plan
        shortlist[plan[0]] = original

        current = self._scores(home, enemy_home)

        def rank(row):
            score, path, trail = row
            turns = len(path)
            claim = self._claim(home, trail)
            joint = []
            for _, rival_turns, rival_claim, rival_trail in forecasts:
                if turns < rival_turns:
                    projected = self._scores((home | claim) & ~rival_claim,
                                             (enemy_home & ~claim) | rival_claim)
                elif turns > rival_turns:
                    projected = self._scores((home & ~rival_claim) | claim,
                                             (enemy_home | rival_claim) & ~claim)
                else:
                    ours = claim & ~rival_claim
                    theirs = rival_claim & ~claim
                    projected = self._scores((home | ours) & ~theirs, (enemy_home | theirs) & ~ours)
                # A safe close at a trail already inside our territory can
                # enable a quick follow-up rather than an immediate race.
                end = self._endpoint(pos, path)
                adjacent = self.bits[end] | sum(self.bits[p] for p in {p for action in self.actions[end] for p in action})
                follow_up = turns + 2 < rival_turns and bool(adjacent & home & rival_trail)
                joint.append((projected - current) / (max(turns, rival_turns) + 5) + 0.75 * follow_up)
            return min(joint), score

        selected = max(shortlist.values(), key=rank)
        if selected[1] != plan and rank(selected)[0] > rank(original)[0] + 0.35:
            value, plan, _ = selected
            self.race_choice = plan
        return value, plan

    def _remember(self, pos, plan, old_plan=()):
        if plan == self.race_choice:
            self.experiment_counts["close_race_selected"] += 1
        super()._remember(pos, plan, old_plan)
