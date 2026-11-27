"""Independent rule-aware improvements to the frozen bent-route baseline."""


class RuleStrategy(RouteStrategy, ContinuationStrategy):
    def __init__(self, init):
        super().__init__(init)
        self.followed = None

    def act(self, state):
        self.rule_routes = {}
        self.selected_rule = None
        command = super().act(state)
        if self.followed and DIRECTIONS[self.followed[1][0]] != command:
            self.followed = None
        if self.selected_rule and self.followed is None:
            self.followed = self.selected_rule
        return command

    def _remember(self, pos, plan, old_plan=()):
        rule = self.rule_routes.get(plan)
        if rule:
            self.selected_rule = rule, plan
            self.experiment_counts[f"{rule}_selected"] += 1
        super()._remember(pos, plan, old_plan)

    def observe_outcome(self, events):
        if not self.followed:
            return
        rule, path = self.followed
        own = {event["t"] for event in events if event.get("s") == self.seat}
        if "close" in own:
            self.experiment_counts[f"{rule}_closed"] += 1
            self.followed = None
        elif "down" in own or len(path) == 1:
            self.followed = None
        else:
            self.followed = rule, path[1:]

    def _gate_candidates(self, pos, home, trail, enemy_home, deadline):
        # Inspect nearby empty/enemy cells touching our wall on multiple sides.
        # The full flood (including obstacle cells) verifies what each seal gains.
        wall = home | trail
        sides = ((wall & self.from_left) << 1, (wall & self.from_right) >> 1,
                 wall << self.size, wall >> self.size)
        near = 0
        for i, a in enumerate(sides):
            for b in sides[:i]:
                near |= a & b
        near &= self.capturable & ~wall
        nearby = sorted((abs(self.cols[k] - self.cols[pos]) + abs(self.rows[k] - self.rows[pos]), k)
                        for k in range(self.cells) if near & self.bits[k])
        before = self._claim(home, trail)
        gates = []
        for distance, k in nearby[:16]:
            if distance > 9 or perf_counter() >= deadline:
                break
            bit = self.bits[k]
            pocket = self._claim(home, trail | bit) & ~(before | bit)
            value = POPCOUNT(pocket) + 2 * POPCOUNT(pocket & self.keys) + POPCOUNT(pocket & enemy_home)
            if value >= 5:
                gates.append((value, bit))
        return sum(bit for _, bit in sorted(gates, reverse=True)[:3])

    def _find_routes(self, pos, options, home, enemy_home, trail, threats, caution, limit, deadline):
        if "gaps" not in self.features or limit < 4:
            return super()._find_routes(pos, options, home, enemy_home, trail, threats, caution, limit, deadline)
        regular = super()._find_routes(pos, options, home, enemy_home, trail, threats, caution, limit, deadline - 0.003)
        if perf_counter() >= deadline:
            return regular
        gates = self._gate_candidates(pos, home, trail, enemy_home, deadline)
        if not gates:
            return regular
        known = {route for _, _, route, _ in regular}
        gate_cells = [k for k, bit in enumerate(self.bits) if gates & bit]
        queue = [(pos, d, trail, ()) for d in options]
        completed = []
        for depth in range(1, min(limit, 9) + 1):
            expanded = []
            for cell, heading, marks, route in queue:
                if perf_counter() >= deadline:
                    return (*regular, *completed)
                for d in legal_directions(heading) if route else (heading,):
                    next_step = self._advance(cell, d, home, marks)
                    if not next_step:
                        continue
                    to, trace, close = next_step
                    if trace & threats[depth]:
                        continue
                    path = (*route, d)
                    if close:
                        if trace & gates and path not in known:
                            completed.append((0, 0, path, trace))
                            self.rule_routes[path] = "gap"
                            self.experiment_counts["gap_found"] += 1
                            known.add(path)
                    else:
                        expanded.append((to, d, trace, path))
            queue = nlargest(10, expanded, key=lambda x: (
                16 + POPCOUNT(x[2] & self.keys) if x[2] & gates else
                -min(abs(self.cols[x[0]] - self.cols[k]) + abs(self.rows[x[0]] - self.rows[k]) for k in gate_cells)))
            if not queue:
                break
        return (*regular, *completed)

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        value, plan = super()._choose_route(game, pos, home, enemy_home, threats, evaluated, value, plan)
        if "retain" in self.features and game.turn >= 70:
            value, plan = self._prefer_retained(pos, home, enemy_home, threats, evaluated, value, plan)
        if "wind-timing" in self.features and evaluated:
            candidates = [item for item in evaluated if self._includes_wind(pos, item[1])]
            score, route = self._choose_timed(game, pos, home, enemy_home, threats, candidates, value, plan)
            if route != plan:
                self.rule_routes[route] = "wind_timing"
            value, plan = score, route
        if "wind-close" in self.features and plan and evaluated:
            value, plan = self._check_wind_candidates(game, pos, home, threats, evaluated, value, plan)
        return value, plan

    def _includes_wind(self, pos, route):
        for d in route:
            if len(self.actions[pos][d]) == 2:
                return True
            pos = self.moves[pos][d][0]
        return False

    def _first_step_closes(self, pos, route, home, trail):
        for i, d in enumerate(route):
            end, first, second = self.moves[pos][d]
            if trail and first & home:
                return bool(second) and i == len(route) - 1
            pos, trail, closed = self._advance(pos, d, home, trail)
            if closed:
                return False
        return False

    def _check_wind_candidates(self, game, pos, home, threats, evaluated, value, plan):
        if len(plan) > 3 or perf_counter() - self.turn_start >= 0.052:
            return value, plan
        trail = sum(bit for bit, side in zip(self.bits, game.trail) if side == self.seat)
        if not self._first_step_closes(pos, plan, home, trail):
            return value, plan
        deadline = self.turn_start + 0.061
        if self._survives_route(game, plan, deadline):
            self.experiment_counts["wind_close_verified"] += 1
            return value, plan
        if perf_counter() >= deadline:
            return value, plan
        self.experiment_counts["wind_close_veto"] += 1
        for score, route, marks in sorted(evaluated, reverse=True):
            if route != plan and len(route) <= 3 and not marks & threats[len(route)]:
                if self._survives_route(game, route, deadline):
                    self.rule_routes[route] = "wind_close"
                    return score, route
                if perf_counter() >= deadline:
                    break
        return value, plan

    def _survives_route(self, game, route, deadline):
        for reply in self._replies(game, self.rival):
            if perf_counter() >= deadline:
                return False
            sim, events = self._simulate(game, route[0], reply)
            if not sim.beams[self.seat].alive:
                return False
            if len(route) == 1:
                if not any(e["t"] == "close" and e["s"] == self.seat for e in events):
                    return False
            elif sim.done or not self._survives_route(sim, route[1:], deadline):
                return False
        return True

    def _prefer_retained(self, pos, home, enemy_home, threats, evaluated, value, plan):
        if not plan or perf_counter() - self.turn_start > 0.053:
            return value, plan
        shortlist = sorted((row for row in evaluated if row[0] >= value - 0.7
                            and not row[2] & threats[len(row[1])]), reverse=True)[:5]
        if not any(route == plan for _, route, _ in shortlist):
            return value, plan
        ranked = []
        for score, route, marks in shortlist:
            claimed = self._claim(home, marks)
            horizon = min(len(threats) - 1, len(route) + 4)
            vulnerable = claimed & threats[horizon]
            # Quickly reachable exposed new territory is easier to attack.
            anchor = home | claimed
            internal = ((anchor & self.from_left) << 1) & ((anchor & self.from_right) >> 1)
            internal |= (anchor << self.size) & (anchor >> self.size)
            penalty = min(0.7, 0.035 * POPCOUNT(vulnerable & ~internal))
            ranked.append((score - penalty, score, route))
        _, score, selected = max(ranked)
        if selected != plan:
            self.rule_routes[selected] = "retain"
        return score, selected

    def _special_move(self, game, pos, tactics, remaining, start):
        base = super()._special_move(game, pos, tactics, remaining, start)
        if base is not None or not ({"sync", "landing"} & self.features) or remaining <= 1:
            return base
        rival = game.beams[self.rival]
        if not rival.alive or game.trail.count(self.rival) < 5:
            return None
        replies = self._replies(game, self.rival)
        options = [d for d, score in tactics.items() if score[0] == len(replies)]
        if len(options) < 2 or any(tactics[d][2] for d in options):
            return None
        return self._contest_close(game, options, replies)

    def _contest_close(self, game, options, replies):
        choices = {}
        for d in options:
            for r in replies:
                sim, events = self._simulate(game, d, r)
                closes = {event["s"]: event["gain"] for event in events if event["t"] == "close"}
                choices[d, r] = (closes, sim.score(self.seat) - sim.score(self.rival))
        for r in replies:
            worst = max(choices[d, r][0].get(self.rival, 0) for d in options)
            if worst < 18:
                continue
            rival = game.beams[self.rival]
            cell = game.idx(rival.x, rival.y)
            return_cells = [k for k in self.actions[cell][r] if game.owner[k] == self.rival]
            best = max(options, key=lambda d: min(choices[d, other][1] for other in replies))
            closes, _ = choices[best, r]
            if self.seat not in closes or worst - closes.get(self.rival, 0) < 12:
                continue
            sim, _ = self._simulate(game, best, r)
            if "landing" in self.features and self.rival not in closes and any(
                    sim.owner[k] == self.seat for k in return_cells):
                self.experiment_counts["landing_override"] += 1
                return best
            if "sync" in self.features and self.rival in closes and self._shared_cells(game, best, r):
                self.experiment_counts["sync_override"] += 1
                return best
        return None

    def _shared_cells(self, game, mine, reply):
        # Calls made by a single simultaneous closure share the same pre-claim
        # trail snapshot. Different wind substeps clear the previous trail.
        sim = game.copy()
        original = sim.fill_cells
        claims = []

        def capture(seat):
            cells = original(seat)
            claims.append((seat, tuple(sim.trail), set(cells)))
            return cells

        sim.fill_cells = capture
        commands = [None, None]
        commands[self.seat] = DIRECTIONS[mine]
        commands[self.rival] = DIRECTIONS[reply]
        sim.step(commands)
        return any(seat != other and trail == marks and bool(cells & candidate)
                   for i, (seat, trail, cells) in enumerate(claims)
                   for other, marks, candidate in claims[i + 1:])
