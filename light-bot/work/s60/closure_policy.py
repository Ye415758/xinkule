"""Independent return, interception, enclosure and frontier changes."""


class ClosurePolicy(Strategy):
    def __init__(self, init):
        super().__init__(init)
        mine, rival = (init.map.distances(init.map.calib[seat]) for seat in (self.seat, self.rival))
        self.middle = sum(bit for i, bit in enumerate(self.bits)
                          if (point := (self.cols[i], self.rows[i])) in mine
                          and abs(mine[point] - rival[point]) <= 5)

    def act(self, state):
        self.pending = None
        self.cash_route = ()
        return super().act(state)

    def _masks(self, game, field, seat):
        return sum(bit for bit, owner in zip(self.bits, field) if owner == seat)

    def _return_state(self, pos, heading, home, trail, depth, deadline):
        """Return, exhaustion, or an inconclusive bounded static search."""
        if self.bits[pos] & home and not trail:
            return "return"
        queue = deque([(pos, heading, trail, 0)])
        seen = {(pos, heading, trail)}
        unknown = False
        while queue:
            if perf_counter() >= deadline or len(seen) > 192:
                return "unknown"
            pos, heading, trail, turns = queue.popleft()
            for direction in legal_directions(heading):
                move = self._advance(pos, direction, home, trail)
                if move is None:
                    continue
                end, marks, closed = move
                if closed:
                    return "return"
                state = end, direction, marks
                if state in seen:
                    continue
                if turns + 1 >= depth:
                    unknown = True
                else:
                    seen.add(state)
                    queue.append((*state, turns + 1))
        return "unknown" if unknown else "dead"

    def _filter_options(self, game, pos, options, remaining, start):
        if self.experiment != "escape" or remaining < 3 or len(options) < 2:
            return options
        # Search only when a first step is constrained or already exposed.
        trail = self._masks(game, game.trail, self.seat)
        if not trail and all(self.moves[pos][d] and sum(
                self.moves[self.moves[pos][d][0]][n] is not None
                for n in legal_directions(d)) > 1 for d in options):
            return options
        home = self._masks(game, game.owner, self.seat)
        statuses = {}
        for d in options:
            move = self._advance(pos, d, home, trail)
            if move is None:
                statuses[d] = "dead"
                continue
            end, marks, closed = move
            statuses[d] = "return" if closed else self._return_state(
                end, d, home, marks, min(6, remaining - 1), start + 0.007)
        if "dead" in statuses.values() and "return" in statuses.values():
            self.experiment_counts["dead_end_excluded"] += 1
            return tuple(d for d in options if statuses[d] != "dead")
        if "dead" in statuses.values():
            self.experiment_counts["dead_end_without_proven_exit"] += 1
        return options

    def _special_move(self, game, pos, tactics, remaining, start):
        original = super()._special_move(game, pos, tactics, remaining, start)
        if original is not None or remaining <= 2:
            return original
        if self.experiment == "intercept":
            return self._interception(game, tactics, start + 0.020)
        if self.experiment == "enclosure" and game.turn >= 40 and game.turn % 3 == 0:
            self.cash_route = self._cash_enclosure(game, pos, tactics, start + 0.017)
            if self.cash_route:
                self.experiment_counts["enclosure_selected"] += 1
                return self.cash_route[0]
        return original

    def _interception(self, game, tactics, deadline):
        enemy, own = game.beams[self.rival], game.beams[self.seat]
        if (not enemy.alive or abs(enemy.x - own.x) + abs(enemy.y - own.y) > 9
                or not any(mark >= 0 for mark in game.trail)):
            return None
        if any(rank[2] for rank in tactics.values()):
            return None  # Existing one-turn guaranteed cut.
        replies = self._replies(game, self.rival)
        candidates = []
        for direction, rank in tactics.items():
            if rank[0] != len(replies):
                continue
            branches = []
            for reply in replies:
                if perf_counter() >= deadline:
                    return None
                after, _ = self._simulate(game, direction, reply)
                branches.append(after)
            candidates.append((direction, branches))
        if not candidates:
            return None
        assessment = {}
        for direction, branches in candidates:
            results = [self._exchange(after, deadline) for after in branches]
            if None in results:
                return None
            assessment[direction] = min(results)
        self.experiment_counts["exchange_checked"] += 1
        baseline = max(assessment, key=tactics.__getitem__)
        best = max(assessment, key=lambda d: (assessment[d], tactics[d]))
        if assessment[best] == 2 or assessment[baseline] < 0 <= assessment[best]:
            self.experiment_counts["forced_cut" if assessment[best] == 2 else "cut_avoided"] += 1
            return best
        return None

    def _exchange(self, game, deadline):
        """One more simultaneous turn: forced loss, neutral, or cut with retreat."""
        if not game.beams[self.seat].alive:
            return -1
        if not game.beams[self.rival].alive:
            return 2 if self._has_retreat(game, deadline) else 0
        replies = self._replies(game, self.rival)
        can_live = False
        for move in self._replies(game, self.seat):
            wins = lives = True
            for reply in replies:
                if perf_counter() >= deadline:
                    return None
                after, _ = self._simulate(game, move, reply)
                lives &= after.beams[self.seat].alive
                if not lives:
                    wins = False
                    break
                wins &= not after.beams[self.rival].alive and self._has_retreat(after, deadline)
            if wins:
                return 2
            can_live |= lives
        return 0 if can_live else -1

    def _has_retreat(self, game, deadline):
        beam = game.beams[self.seat]
        return self._return_state(
            game.idx(beam.x, beam.y), DIRECTIONS.index(beam.dir),
            self._masks(game, game.owner, self.seat), self._masks(game, game.trail, self.seat),
            min(4, game.beams[self.rival].respawn), deadline) == "return"

    def _pending_enclosure(self, game):
        home = self._masks(game, game.owner, self.seat)
        enemy = self._masks(game, game.owner, self.rival)
        return home, self._claim(home, 0) & enemy

    def _cash_enclosure(self, game, pos, tactics, deadline):
        home, pending = self._pending_enclosure(game)
        if POPCOUNT(pending) < 6:
            return ()
        self.experiment_counts["enclosure_detected"] += 1
        replies = self._replies(game, self.rival)
        trail = self._masks(game, game.trail, self.seat)
        queue = deque((pos, trail, (direction,)) for direction, rank in tactics.items()
                      if rank[0] == len(replies))
        routes = []
        while queue and perf_counter() < deadline:
            cell, marks, path = queue.popleft()
            move = self._advance(cell, path[-1], home, marks)
            if move is None:
                continue
            end, new_marks, closed = move
            if closed:
                routes.append(path)
                if len(routes) == 6:
                    break
            elif len(path) < 3:
                queue.extend((end, new_marks, (*path, direction))
                             for direction in legal_directions(path[-1]))
        for route in routes:
            if self._prove_cash(game, route, pending, deadline):
                return route
        return ()

    def _prove_cash(self, game, route, pending, deadline):
        for reply in self._replies(game, self.rival):
            if perf_counter() >= deadline:
                return False
            after, events = self._simulate(game, route[0], reply)
            if not after.beams[self.seat].alive:
                return False
            if any(event["t"] == "close" and event["s"] == self.seat for event in events):
                if POPCOUNT(self._masks(after, after.owner, self.seat) & pending) * 2 < POPCOUNT(pending):
                    return False
            elif len(route) == 1 or after.done or not self._prove_cash(after, route[1:], pending, deadline):
                return False
        return True

    def _keep_route(self, game, plan):
        if self.experiment == "frontier" and 60 <= game.turn < 440 and game.turn % 5 == 0:
            return False
        return super()._keep_route(game, plan)

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        value, plan = super()._choose_route(game, pos, home, enemy_home, threats, evaluated, value, plan)
        if self.experiment != "frontier" or not plan or not 60 <= game.turn < 440:
            return value, plan
        original = plan
        best = value
        for score, route, marks in evaluated:
            if score < value - 1.0 or marks & threats[len(route)]:
                continue
            if perf_counter() >= self.directional_start + 0.085:
                break
            claim = self._claim(home, marks) & self.middle
            end = self._endpoint(pos, route)
            bonus = min(1.5, 0.06 * POPCOUNT(claim) + 0.25 * bool(self.bits[end] & self.middle))
            if score + bonus > best:
                best, plan = score + bonus, route
        if plan[0] != original[0]:
            self.pending = plan
        return best, plan

    def _remember(self, pos, plan, old_plan=()):
        if self.cash_route and plan[0] == self.cash_route[0]:
            plan, old_plan = self.cash_route, ()
        if self.pending == plan:
            self.experiment_counts["frontier_changed_first"] += 1
        super()._remember(pos, plan, old_plan)
