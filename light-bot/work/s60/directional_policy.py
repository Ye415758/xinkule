"""Experiments appended to the frozen Retain policy by directional_benchmark."""


class DirectionalPolicy(Strategy):
    def act(self, state):
        self.directional_start = perf_counter()
        self.directional_choice = None
        return super().act(state)

    def _remember(self, pos, plan, old_plan=()):
        if self.directional_choice == plan:
            self.experiment_counts["changed_first_step"] += 1
        super()._remember(pos, plan, old_plan)

    def _keep_route(self, game, plan):
        if ({"varied-routes", "directional-reply"} & self.features
                and 65 <= game.turn and game.turn % 4 == 0):
            return False
        return super()._keep_route(game, plan)

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        value, plan = super()._choose_route(game, pos, home, enemy_home, threats, evaluated, value, plan)
        original = plan
        if not plan or not evaluated:
            return value, plan
        if "precise-risk" in self.features:
            value, plan = self._choose_timed(game, pos, home, enemy_home, threats, evaluated, value, plan)
        if "varied-routes" in self.features:
            remaining = game.max_turns - game.turn
            for score, route, marks in evaluated:
                if len(route) < 15 or marks & threats[len(route)]:
                    continue
                if perf_counter() > self.directional_start + 0.059:
                    break
                self.experiment_counts["safe_long_candidate"] += 1
                if remaining > 25 and score * 1.20 > value:
                    value, plan = score * 1.20, route
        if ("directional-reply" in self.features and 65 <= game.turn
                and game.turn % 4 == 0 and game.max_turns - game.turn >= 12):
            value, plan = self._compare_replies(game, pos, home, enemy_home, threats, evaluated, value, plan)
        if plan[0] != original[0]:
            self.directional_choice = plan
            self.rule_routes[plan] = "directional"
        return value, plan

    def _compare_replies(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        enemy = game.beams[self.rival]
        me = game.beams[self.seat]
        remaining = game.max_turns - game.turn
        horizon = min(22, remaining)
        deadline = self.directional_start + 0.078
        if not enemy.alive or perf_counter() >= deadline:
            return value, plan
        if abs(enemy.x - me.x) + abs(enemy.y - me.y) > 28:
            return value, plan

        safe = {}
        for score, route, trace in evaluated:
            if len(route) <= horizon and not trace & threats[len(route)]:
                if route[0] not in safe or score > safe[route[0]][0]:
                    safe[route[0]] = score, route
        # Include one-turn repositioning inside existing territory. The
        # continuation can still change at the next live planning call.
        if not any(mark == self.seat for mark in game.trail):
            for direction in self._replies(game, self.seat):
                move = self.moves[pos][direction]
                if move and not (move[1] | move[2]) & (~home | threats[1]):
                    safe.setdefault(direction, (0.0, (direction,)))
        if len(safe) < 2 or len(plan) > horizon:
            return value, plan
        safe[plan[0]] = value, plan

        enemy_pos = game.idx(enemy.x, enemy.y)
        marks = sum(bit for bit, side in zip(self.bits, game.trail) if side == self.rival)
        routes = super(MatchupStrategy, self)._find_routes(
            enemy_pos, self._replies(game, self.rival), enemy_home, home, marks,
            [0] * (horizon + 1), 0.0, horizon,
            min(deadline, perf_counter() + 0.004),
        )
        if not routes:
            return value, plan
        # Measure absolute adverse net score; keep distinct capture shapes.
        replies = []
        for _, _, route, trace in sorted(routes, reverse=True)[:8]:
            claim = self._claim(enemy_home, trace)
            replies.append((self._scores(home & ~claim, enemy_home | claim), route, claim))
        adverse = sorted(replies)
        enemy_routes = [adverse[0][1]]
        fastest = min(adverse, key=lambda item: (len(item[1]), item[0]))[1]
        if fastest != enemy_routes[0]:
            enemy_routes.append(fastest)
        own_marks = sum(bit for bit, side in zip(self.bits, game.trail) if side == self.seat)
        cut = self._cut_reply(enemy_pos, DIRECTIONS.index(enemy.dir), marks, own_marks, deadline)
        if cut is not None and cut not in enemy_routes:
            enemy_routes.append(cut)

        scores = {}
        for direction, (score, route) in safe.items():
            outcomes = []
            for reply in enemy_routes:
                if perf_counter() >= deadline:
                    return value, plan
                outcomes.append(self._play_reply(game, route, reply, horizon, deadline))
            if None in outcomes:
                return value, plan
            scores[direction] = min(outcomes), score, route
        self.experiment_counts["reply_compared"] += 1
        best = max(scores.values())
        if best[0] >= scores[plan[0]][0] + 14 and best[2][0] != plan[0]:
            self.experiment_counts["reply_preferred"] += 1
            return max(0.05, best[1]), best[2]
        return value, plan

    def _cut_reply(self, pos, heading, trail, targets, deadline):
        if not targets:
            return None
        queue = deque([(pos, heading, ())])
        seen = {(pos, heading)}
        while queue and perf_counter() < deadline:
            cell, facing, path = queue.popleft()
            if len(path) == 6:
                break
            for direction in legal_directions(facing):
                move = self.moves[cell][direction]
                if move is None:
                    continue
                end, first, second = move
                if (first | second) & trail:
                    continue
                route = (*path, direction)
                if (first | second) & targets:
                    return route
                key = end, direction
                if key not in seen:
                    seen.add(key)
                    queue.append((end, direction, route))
        return None

    def _play_reply(self, game, route, reply, horizon, deadline):
        sim = game.copy()
        paths = (route, reply) if self.seat == 0 else (reply, route)
        for turn in range(horizon):
            if sim.done:
                break
            if turn % 4 == 0 and perf_counter() >= deadline:
                return None
            commands = []
            for side, path in enumerate(paths):
                if turn < len(path):
                    commands.append(DIRECTIONS[path[turn]])
                else:
                    commands.append(self._stay_home(sim, side))
            sim.step(commands)
        margin = sim.score(self.seat) - sim.score(self.rival)
        return margin + 20 * (int(sim.beams[self.seat].alive) - int(sim.beams[self.rival].alive))

    def _stay_home(self, game, seat):
        beam = game.beams[seat]
        if not beam.alive:
            return None
        pos = game.idx(beam.x, beam.y)
        options = legal_directions(DIRECTIONS.index(beam.dir))
        for direction in options:
            if self.moves[pos][direction] and all(
                    game.owner[k] == seat and game.trail[k] != seat
                    for k in self.actions[pos][direction]):
                return DIRECTIONS[direction]
        for direction in options:
            if self.moves[pos][direction] and all(
                    game.trail[k] != seat for k in self.actions[pos][direction]):
                return DIRECTIONS[direction]
        return beam.dir


Strategy = DirectionalPolicy
