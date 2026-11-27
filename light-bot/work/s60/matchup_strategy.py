"""Experimental strategy extension. The benchmark appends it to strategy_escape.py."""
from collections import Counter


class MatchupStrategy(Strategy):
    features = frozenset()

    def __init__(self, init):
        super().__init__(init)
        self.experiment_counts = Counter()
        self.previous_enemy = None
        self.pressure_side = None
        self.pressure_turn = -100

    def act(self, state):
        if "opening" in self.features:
            self._observe_enemy(state.game)
        return super().act(state)

    def _observe_enemy(self, game):
        enemy = game.beams[self.rival]
        current = (enemy.x, enemy.y) if enemy.alive else None
        previous, self.previous_enemy = self.previous_enemy, current
        if not current or not previous or game.turn > 70:
            return
        x, y = current
        dx, dy = self.spawn_axis
        for cell, side in enumerate(game.trail):
            if side != self.seat:
                continue
            tx, ty = self.cols[cell], self.rows[cell]
            distance = abs(x - tx) + abs(y - ty)
            if distance <= 6 and distance < abs(previous[0] - tx) + abs(previous[1] - ty):
                cross = self._flank(x, y, dx, dy)
                if cross:
                    self.pressure_side = 1 if cross > 0 else -1
                self.pressure_turn = game.turn
                return

    @property
    def spawn_axis(self):
        a, b = self.spawns[self.seat], self.spawns[self.rival]
        return self.cols[b] - self.cols[a], self.rows[b] - self.rows[a]

    def _flank(self, x, y, dx, dy):
        return (2 * x - self.size + 1) * dy - (2 * y - self.size + 1) * dx

    def _keep_route(self, game, plan):
        return not ("opening" in self.features and game.turn < 70
                    and game.turn - self.pressure_turn <= 8 and len(plan) > 5)

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        early = game.turn < 70
        opening = early and "opening" in self.features
        bait = early and "bait" in self.features and game.beams[self.rival].alive
        frontier = not early and "frontier" in self.features and game.max_turns - game.turn > 30
        if not (opening or bait or frontier) or not evaluated:
            return value, plan

        dx, dy = self.spawn_axis
        scale = abs(dx) + abs(dy)
        safe = [(score, route, marks) for score, route, marks in evaluated
                if not marks & threats[len(route)]]
        original = plan
        if opening and safe:
            pressured = game.turn - self.pressure_turn <= 8
            flank = self.pressure_side if game.turn - self.pressure_turn <= 24 else None
            ranked = []
            for score, route, marks in safe:
                pos_at_end = self._endpoint(pos, route)
                cross = self._flank(self.cols[pos_at_end], self.rows[pos_at_end], dx, dy)
                weight = 0.045 * (12 - min(len(route), 12)) if pressured else 0.025 * min(len(route), 20)
                if flank and flank * cross < 0:
                    weight += min(0.60, 0.10 * abs(cross) / scale)
                ranked.append((score + weight, route))
            score, route = max(ranked)
            # Accept a small baseline valuation tradeoff for conservative timing.
            if score >= value - (0.8 if pressured else 0.20):
                value, plan = score, route
                if plan != original:
                    self.experiment_counts["opening_route"] += 1

        if frontier and safe:
            enemy = game.beams[self.rival]
            horizon = min(10, len(threats) - 1)
            # Packed scoring and flood fill only for the best short, safe options.
            short = sorted((item for item in safe if len(item[1]) <= 10), reverse=True)[:8]
            for score, route, marks in short:
                claimed = self._claim(home, marks)
                flips = POPCOUNT(claimed & enemy_home)
                if not claimed or (not flips and not claimed & threats[horizon]):
                    continue
                land = self._endpoint(pos, route)
                forward = ((self.cols[land] - self.cols[pos]) * dx
                           + (self.rows[land] - self.rows[pos]) * dy) / scale
                # Prefer taking useful footholds that the opponent cannot contest immediately.
                exposed = POPCOUNT(claimed & threats[min(horizon, len(route) + 3)])
                bonus = 0.10 * max(0, forward) + 0.035 * min(14, flips) - 0.025 * exposed
                if not enemy.alive and len(route) <= enemy.respawn:
                    bonus += 0.35
                if score + bonus > value:
                    value, plan = score + bonus, route
            if plan != original:
                self.experiment_counts["frontier_route"] += 1

        if bait and safe:
            # Permit one more turn of a long route only with a short exit
            # sharing that very first command. Reconsider after the next reply.
            exits = {route[0]: route for _, route, _ in reversed(sorted(safe))
                     if len(route) <= 7}
            for score, route, marks in sorted(evaluated, reverse=True):
                exit_route = exits.get(route[0])
                risk = POPCOUNT(marks & threats[len(route)])
                if (exit_route and len(route) >= len(exit_route) + 4 and 0 < risk <= 6
                        and score + 0.50 > value):
                    self.experiment_counts["bait_route"] += 1
                    # Keep the safe exit cached, not the speculative long route.
                    return score + 0.50, exit_route
        return value, plan

    def _endpoint(self, pos, route):
        for direction in route:
            pos = self.moves[pos][direction][0]
        return pos

    def _special_move(self, game, pos, tactics, remaining, start):
        enemy, me = game.beams[self.rival], game.beams[self.seat]
        if not enemy.alive or remaining <= 2:
            return None
        replies = self._replies(game, self.rival)
        survival = max(rank[0] for rank in tactics.values())
        if not survival or any(rank[2] and rank[0] == survival for rank in tactics.values()):
            return None

        if ("bait" in self.features and game.turn < 70 and self.seat in game.trail
                and abs(me.x - enemy.x) + abs(me.y - enemy.y) <= 4):
            for direction, rank in tactics.items():
                if rank[0] == len(replies) or not rank[3]:
                    continue
                outcomes = [self._simulate(game, direction, reply) for reply in replies]
                if all(not sim.beams[self.rival].alive
                       and (sim.beams[self.seat].alive or any(e["t"] == "collide" for e in events))
                       and not any(e["t"] == "close" and e["s"] == self.rival for e in events)
                       for sim, events in outcomes):
                    self.experiment_counts["bait_collision"] += 1
                    return direction

        if "reset" not in self.features or remaining <= 8 or game.turn < 4:
            return None
        sp = self.spawns[self.seat]
        trail = [k for k, seat in enumerate(game.trail) if seat == self.rival]
        if len(trail) < 5:
            return None
        from_spawn = min(abs(self.cols[sp] - self.cols[k]) + abs(self.rows[sp] - self.rows[k]) for k in trail)
        from_here = min(abs(me.x - self.cols[k]) + abs(me.y - self.rows[k]) for k in trail)
        if from_spawn > 4 or from_here <= 2 * (5 + (from_spawn + 1) // 2):
            return None
        for direction, rank in tactics.items():
            if rank[0] or self.moves[pos][direction] is not None:
                continue
            self.experiment_counts["reset_checked"] += 1
            budget = [480]
            deadline = min(start + SEARCH_SECONDS, perf_counter() + 0.014)
            if self._force_reset_cut(game, direction, 8, budget, deadline, root=True):
                self.experiment_counts["reset_proven"] += 1
                return direction
        return None

    @staticmethod
    def _replies(game, seat):
        beam = game.beams[seat]
        return legal_directions(DIRECTIONS.index(beam.dir)) if beam.alive else (None,)

    def _simulate(self, game, direction, reply):
        commands = [None, None]
        commands[self.seat] = DIRECTIONS[direction] if direction is not None else None
        commands[self.rival] = DIRECTIONS[reply] if reply is not None else None
        sim = game.copy()
        return sim, sim.step(commands)

    def _force_reset_cut(self, game, direction, depth, budget, deadline, *, root=False):
        """Bounded full-engine search. A timeout or any escaping reply vetoes the reset."""
        if depth == 0:
            return False
        for reply in self._replies(game, self.rival):
            budget[0] -= 1
            if budget[0] < 0 or perf_counter() >= deadline:
                return False
            sim, events = self._simulate(game, direction, reply)
            if any(e["t"] == "close" and e["s"] == self.rival for e in events):
                return False
            if root and not any(e["t"] == "crash" and e["s"] == self.seat for e in events):
                return False
            mine, theirs = sim.beams[self.seat], sim.beams[self.rival]
            if not theirs.alive:
                if not mine.alive:
                    return False
                if any((e["t"] == "cut" or
                        (e["t"] == "respawn" and game.trail[self.spawns[self.seat]] == self.rival))
                       and e.get("s") == self.seat for e in events):
                    continue
                return False
            if not root and game.beams[self.seat].alive and not mine.alive:
                return False
            if not any(self._force_reset_cut(sim, reply_to_enemy, depth - 1, budget, deadline)
                       for reply_to_enemy in self._replies(sim, self.seat)):
                return False
        return True
