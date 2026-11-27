"""Candidates extending the frozen bait strategy."""
from heapq import nlargest


class RouteStrategy(MatchupStrategy):
    def _find_routes(self, pos, options, home, enemy_home, trail, threats, caution, limit, deadline):
        if "bends" not in self.features:
            return super()._find_routes(pos, options, home, enemy_home, trail, threats, caution, limit, deadline)
        regular = super()._find_routes(pos, options, home, enemy_home, trail, threats, caution, limit, deadline - 0.003)
        if limit < 4 or perf_counter() >= deadline:
            return regular
        known = {item[2] for item in regular}
        before = self._scores(home, enemy_home)
        # Keep alternatives for each first direction. This searches short
        # arcs with up to five bends, including staircases and obstacle detours.
        beam = [(pos, d, trail, ()) for d in options]
        completed = []
        for turns in range(1, min(9, limit) + 1):
            expanded = []
            seen = set()
            for cell, heading, marks, path in beam:
                if perf_counter() >= deadline:
                    return (*regular, *completed)
                for d in legal_directions(heading) if path else (heading,):
                    route = (*path, d)
                    move = self._advance(cell, d, home, marks)
                    if not move or sum(a != b for a, b in zip(route, route[1:])) > 5:
                        continue
                    end, trace, closed = move
                    if trace & threats[turns]:
                        continue
                    if closed:
                        if route not in known:
                            claim = self._claim(home, trace)
                            gain = self._scores(home | claim, enemy_home & ~claim) - before
                            if gain > 0:
                                known.add(route)
                                completed.append((gain * self._efficiency(turns, 0, caution), 0, route, trace))
                        continue
                    key = end, d, trace, route[0]
                    if key in seen:
                        continue
                    seen.add(key)
                    weight = POPCOUNT(trace) + 2 * POPCOUNT(trace & self.keys) + POPCOUNT(trace & enemy_home)
                    expanded.append((weight, end, d, trace, route))
            beam = []
            for first in options:
                top = nlargest(8, (entry for entry in expanded if entry[-1][0] == first))
                beam.extend(entry[1:] for entry in top)
            if not beam:
                break
        if completed:
            self.experiment_counts["bends_available"] += 1
        return (*regular, *completed)

    def _special_move(self, game, pos, tactics, remaining, start):
        special = super()._special_move(game, pos, tactics, remaining, start)
        if (special is not None or "long-defense" not in self.features
                or not 8 <= remaining <= 220 or not game.beams[self.rival].alive):
            return special
        margin = game.score(self.seat) - game.score(self.rival)
        if margin <= 0 or game.trail.count(self.rival) < 8 or self.seat in game.trail:
            return None
        replies = self._replies(game, self.rival)
        options = tuple(d for d, rank in tactics.items() if rank[0] == len(replies))
        if not options or any(tactics[d][2] for d in options):
            return None

        home, enemy_home, enemy_trail = (sum(bit for bit, owner in zip(self.bits, field) if owner == seat)
                                        for field, seat in ((game.owner, self.seat), (game.owner, self.rival),
                                                            (game.trail, self.rival)))
        enemy = game.beams[self.rival]
        location = game.idx(enemy.x, enemy.y)
        heading = DIRECTIONS.index(enemy.dir)
        earliest = self._return_lower_bound(location, heading, enemy_home)
        if not 4 <= earliest <= 8:
            return None
        deadline = min(start + 0.025, perf_counter() + 0.006)
        # Search as the rival on the static board. Zero threat masks allow
        # plausible closures to be considered even if they can be intercepted.
        routes = super()._find_routes(location, legal_directions(heading), enemy_home, home,
                                     enemy_trail, [0] * 9, 0.0, 8, deadline)
        for _, _, route, marks in routes:
            if perf_counter() >= start + 0.028:
                return None
            claim = self._claim(enemy_home, marks)
            swing = margin - self._scores(home & ~claim, enemy_home | claim)
            if swing < max(35, margin * 0.75):
                continue
            self.experiment_counts["dangerous_close"] += 1
            threats, _ = self._enemy_arrivals(game, earliest - 1)
            cut = self._home_cut(pos, options, home, enemy_trail, threats)
            if cut is not None:
                self.experiment_counts["early_intercept"] += 1
                return cut
            return None
        return None

    def _return_lower_bound(self, pos, heading, home):
        queue = deque([(pos, heading, 0)])
        seen = {(pos, heading)}
        while queue:
            pos, heading, depth = queue.popleft()
            if depth == 8:
                break
            for d in legal_directions(heading):
                move = self.moves[pos][d]
                if any(self.bits[cell] & home for cell in self.actions[pos][d]):
                    return depth + 1
                if move and (move[0], d) not in seen:
                    seen.add((move[0], d))
                    queue.append((move[0], d, depth + 1))
        return 9

    def _home_cut(self, pos, options, home, trail, threats):
        queue = deque((pos, d, d, 1) for d in options)
        seen = set()
        while queue:
            pos, direction, first, turn = queue.popleft()
            move = self.moves[pos][direction]
            if not move:
                continue
            end, a, b = move
            if (a | b) & threats[turn]:
                continue
            if a & trail or (a & home and b & trail):
                return first
            if turn + 1 == len(threats) or (a | b) & ~home or (end, direction) in seen:
                continue
            seen.add((end, direction))
            for d in legal_directions(direction):
                queue.append((end, d, first, turn + 1))
        return None
