"""Independent follow-up experiments, appended after the matchup extension."""
from itertools import islice


class ContinuationStrategy(MatchupStrategy):
    def __init__(self, init):
        super().__init__(init)
        self.first_circle_done = False
        self.probe_direction = None
        self.probe_turn = -2
        self.turn_start = 0.0

    def act(self, state):
        game = state.game
        self.turn_start = perf_counter()
        if "first-circle" in self.features and not self.first_circle_done:
            if game.turn >= 70 or not game.beams[self.seat].alive or game.score(self.seat) != 9:
                self.first_circle_done = True
            elif any(owner == self.seat and not bit & self.bases[self.seat]
                     for owner, bit in zip(game.owner, self.bits)):
                self.first_circle_done = True
        self.probe_direction = None
        command = super().act(state)
        if self.probe_direction is not None and command == DIRECTIONS[self.probe_direction]:
            self.experiment_counts["first_circle_probe"] += 1
            self.probe_turn = game.turn
        return command

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        value, plan = super()._choose_route(game, pos, home, enemy_home, threats, evaluated, value, plan)
        if not evaluated:
            return value, plan
        if "first-circle" in self.features and not self.first_circle_done:
            if not self.experiment_counts["first_circle_probe"]:
                value, plan = self._choose_probe(game, home, enemy_home, threats, evaluated, value, plan)
            elif game.turn == self.probe_turn + 1:
                value, plan = self._extend_probe(home, enemy_home, threats, evaluated, value, plan)
        if "two-circles" in self.features:
            value, plan = self._choose_continuation(pos, home, enemy_home, threats, evaluated, value, plan)
        if "trail-timing" in self.features:
            value, plan = self._choose_timed(game, pos, home, enemy_home, threats, evaluated, value, plan)
        return value, plan

    def _choose_probe(self, game, home, enemy_home, threats, evaluated, value, plan):
        if not plan or not game.beams[self.rival].alive:
            return value, plan
        exits = {}
        for score, route, marks in sorted(evaluated, reverse=True):
            if 2 <= len(route) <= 8 and not marks & threats[len(route)]:
                exits.setdefault(route[0], (score, route, marks))
        baseline = next((marks for _, route, marks in evaluated if route == plan), 0)
        before = self._scores(home, enemy_home)
        baseline_gain = self._gain(home, enemy_home, baseline, before) if baseline else 0
        for score, route, marks in sorted(evaluated, reverse=True):
            exit = exits.get(route[0])
            if (not exit or route[0] == plan[0] or len(route) < len(exit[1]) + 4
                    or not 0 < POPCOUNT(threats[len(route)] & marks) <= 6):
                continue
            if exit[0] < value - 0.55 or self._gain(home, enemy_home, marks, before) < baseline_gain + 5:
                continue
            self.probe_direction = exit[1][0]
            return max(value, exit[0]), exit[1]
        return value, plan

    def _keep_route(self, game, plan):
        return (self.first_circle_done or game.turn != self.probe_turn + 1) and super()._keep_route(game, plan)

    def _extend_probe(self, home, enemy_home, threats, evaluated, value, plan):
        before = self._scores(home, enemy_home)
        exit_marks = next((marks for _, route, marks in evaluated if route == plan), 0)
        min_gain = (self._gain(home, enemy_home, exit_marks, before) if exit_marks else 0) + 5
        for score, route, marks in sorted(evaluated, reverse=True):
            if (len(route) >= 8 and not marks & threats[len(route)]
                    and score >= value - 0.25 and self._gain(home, enemy_home, marks, before) >= min_gain):
                self.experiment_counts["first_circle_extension"] += 1
                return max(value, score), route
        return value, plan

    def _gain(self, home, enemy_home, marks, before):
        captured = self._claim(home, marks)
        return self._scores(home | captured, enemy_home & ~captured) - before

    def _choose_continuation(self, pos, home, enemy_home, threats, evaluated, value, plan):
        safe = sorted((item for item in evaluated if len(item[1]) <= 17
                       and not item[2] & threats[len(item[1])]), reverse=True)
        before = self._scores(home, enemy_home)
        best = value
        original = plan
        for score, route, marks in islice(safe, 5):
            if score < value - 0.85 or perf_counter() - self.turn_start > 0.054:
                break
            captured = self._claim(home, marks)
            next_home = home | captured
            next_enemy = enemy_home & ~captured
            end = self._endpoint(pos, route)
            landing_gain = self._scores(next_home, next_enemy) - before
            if landing_gain <= 0 or self.bits[end] & (threats[len(route)] & ~next_home):
                continue
            next_value = self._short_followup(end, route[-1], next_home, next_enemy, threats, len(route))
            new = score + min(0.85, 0.25 * next_value)
            if new > best:
                best, plan = new, route
        if original != plan:
            self.experiment_counts["two_circle_route"] += 1
        return best, plan

    def _short_followup(self, pos, heading, home, enemy_home, threats, offset):
        budget = min(8, len(threats) - 1 - offset)
        best = 0.0
        before = self._scores(home, enemy_home)
        # Three straight legs suffice for a short arc between two owned cells.
        for first in legal_directions(heading):
            for a, p, marks, closed in self._runs(pos, first, home, 0, min(3, budget)):
                if closed:
                    if not marks & threats[offset + a]:
                        best = max(best, self._gain(home, enemy_home, marks, before) / (a + 5))
                    break
                for bend in ((first + 1) % 4, (first - 1) % 4):
                    for b, q, trail, closed in self._runs(p, bend, home, marks, min(3, budget - a)):
                        if closed:
                            if not trail & threats[offset + a + b]:
                                best = max(best, self._gain(home, enemy_home, trail, before) / (a + b + 5))
                            break
                        for c, _, trace, done in self._runs(q, first ^ 2, home, trail, budget - a - b):
                            if done and not trace & threats[offset + a + b + c]:
                                best = max(best, self._gain(home, enemy_home, trace, before) / (a + b + c + 5))
        return best

    def _choose_timed(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        if not game.beams[self.rival].alive or perf_counter() - self.turn_start > 0.051:
            return value, plan
        margin = self._scores(home, enemy_home)
        remaining = game.max_turns - game.turn
        caution = (0.58 if margin > 0 else 0.12) if remaining <= 70 else (0.48 if margin >= -24 else 0.22)
        initial = sum(bit for bit, side in zip(self.bits, game.trail) if side == self.seat)
        enemy_trail = sum(bit for bit, side in zip(self.bits, game.trail) if side == self.rival)
        shortlist = []
        for score, route, marks in evaluated:
            if len(route) > 14 or not marks & threats[len(route)]:
                continue
            gain = self._gain(home, enemy_home, marks, margin)
            ceiling = gain * self._efficiency(len(route), 0, caution)
            if remaining <= 70:
                ceiling += gain / max(12, remaining / 2)
                if margin < 0 < margin + gain:
                    ceiling += 3
            if ceiling > value:
                shortlist.append((ceiling, score, route))
        if not shortlist:
            return value, plan
        original = plan
        enemy = game.beams[self.rival]
        frames = self._movement_frames(game.idx(enemy.x, enemy.y), DIRECTIONS.index(enemy.dir))
        for ceiling, _, route in sorted(shortlist, reverse=True)[:4]:
            if perf_counter() - self.turn_start > 0.056:
                break
            if ceiling > value and self._clear_timed_route(pos, route, home, initial, enemy_trail, frames):
                value, plan = ceiling, route
        if plan != original:
            self.experiment_counts["timed_route"] += 1
        return value, plan

    def _movement_frames(self, pos, heading):
        """Possible moves by substep, retaining heading and wind continuity."""
        states = {(pos, heading)}
        while states:
            first_targets = second_targets = 0
            next_states = set()
            for cell, direction in states:
                for d in legal_directions(direction):
                    path = self.actions[cell][d]
                    if not path:
                        continue
                    first_targets |= self.bits[path[0]]
                    if len(path) == 2:
                        second_targets |= self.bits[path[1]]
                    if self.moves[cell][d]:
                        next_states.add((path[-1], d))
            yield first_targets, second_targets
            states = next_states
        while True:
            yield 0, 0

    def _clear_timed_route(self, pos, route, home, trail, enemy_trail, frames):
        # Frames deliberately ignore enemy trails and future ownership changes.
        # Checking both ends conservatively covers head-on collisions and swaps.
        for direction, targets in zip(route, frames):
            path = self.actions[pos][direction]
            closed = False
            for i, target in enumerate(path):
                bit = self.bits[target]
                if targets[i] & (trail | bit | self.bits[pos]) or bit & (trail | enemy_trail):
                    return False
                if bit & home:
                    if trail:
                        home |= self._claim(home, trail)
                        trail = 0
                        closed = True
                else:
                    trail |= bit
                pos = target
            if len(path) == 1 and targets[1] & trail:
                return False
            if closed:
                return True
        return False

    def _special_move(self, game, pos, tactics, remaining, start):
        special = super()._special_move(game, pos, tactics, remaining, start)
        if special is not None or "protect-lead" not in self.features or remaining > 200 or remaining < 3:
            return special
        enemy = game.beams[self.rival]
        margin = game.score(self.seat) - game.score(self.rival)
        if not enemy.alive or margin <= 0 or game.trail.count(self.rival) < 5:
            return None
        replies = self._replies(game, self.rival)
        options = [d for d, rank in tactics.items() if rank[0] == len(replies)]
        if len(options) < 2:
            return None
        # Consider immediate and next-turn replies when a large enemy closure
        # can threaten the lead. Keep only moves that preserve survival now.
        enemy_home = sum(bit for bit, side in zip(self.bits, game.owner) if side == self.rival)
        home = sum(bit for bit, side in zip(self.bits, game.owner) if side == self.seat)
        trail = sum(bit for bit, side in zip(self.bits, game.trail) if side == self.rival)
        possible = self._claim(enemy_home, trail)
        if POPCOUNT(possible) < 8:
            return None
        potential = (self._score(enemy_home | possible, self.rival) - self._score(enemy_home, self.rival)
                     + self._score(home, self.seat) - self._score(home & ~possible, self.seat))
        if potential < max(12, margin // 2):
            return None
        self.experiment_counts["lead_checked"] += 1
        ranked = {}
        for direction in options:
            if perf_counter() - start > 0.042:
                return None
            ranked[direction] = min(self._lead_reply(game, direction, reply) for reply in replies)
        best = max(ranked, key=ranked.get)
        if ranked[best] - min(ranked.values()) >= 10 and min(ranked.values()) < margin - 10:
            self.experiment_counts["lead_override"] += 1
            return best
        return None

    def _lead_reply(self, game, direction, reply):
        sim, _ = self._simulate(game, direction, reply)
        if not sim.beams[self.rival].alive:
            return sim.score(self.seat) - sim.score(self.rival)
        replies = self._replies(sim, self.rival)
        return max(min(self._lead_score(sim, d, r) for r in replies)
                   for d in self._replies(sim, self.seat))

    def _lead_score(self, game, direction, reply):
        sim, _ = self._simulate(game, direction, reply)
        return sim.score(self.seat) - sim.score(self.rival) - 8 * (not sim.beams[self.seat].alive)
