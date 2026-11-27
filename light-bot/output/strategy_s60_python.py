"""Territory bot for the official Python player kit."""

from collections import deque
from heapq import heappush, heapreplace
from time import perf_counter

DIR = "URDL"
DX = (0, 1, 0, -1)
DY = (-1, 0, 1, 0)
COUNT = getattr(int, "bit_count", lambda bits: bin(bits).count("1"))
LENGTHS = (1, 2, 3, 4, 6, 8, 10, 13, 16)


def choices(d):
    return d, (d + 1) % 4, (d - 1) % 4


class Strategy:
    def __init__(self, init):
        self.seat = init.seat
        self.enemy = 1 - self.seat
        self.n = n = init.map.size
        self.cells = n * n
        self.bits = [1 << k for k in range(self.cells)]
        self.xy = [(k % n, k // n) for k in range(self.cells)]
        self.spawn = [y * n + x for x, y in init.map.calib]
        self.compact = self._gap(*self.spawn) <= 16
        self.enemy_alive = False
        self.last_length = self.short_loops = 0
        self.long_loop = False
        self.route = ()
        self.expected = None
        self.recent = deque(maxlen=14)

        terrain = "".join(init.map.terrain)
        self.moves = []
        self.rays = []
        for x, y in self.xy:
            rays = []
            moves = []
            steps = init.map.move_steps(x, y)
            for dx, dy in zip(DX, DY):
                path = []
                for k in range(1, steps + 1):
                    xx, yy = x + dx * k, y + dy * k
                    if not (0 <= xx < n and 0 <= yy < n) or terrain[yy * n + xx] == "#":
                        break
                    path.append(yy * n + xx)
                rays.append(tuple(path))
                moves.append(tuple(path) if len(path) == steps else ())
            self.rays.append(tuple(rays))
            self.moves.append(tuple(moves))

    def _gap(self, a, b):
        x, y = self.xy[a]
        u, v = self.xy[b]
        return abs(x - u) + abs(y - v)

    def act(self, state):
        deadline = perf_counter() + 0.038
        g = state.game
        me, enemy = g.beams[self.seat], g.beams[self.enemy]
        if not me.alive:
            self.route = ()
            self.expected = None
            self.recent.clear()
            return me.dir

        p = g.idx(me.x, me.y)
        heading = DIR.index(me.dir)
        self.recent.append(p)
        options = choices(heading)
        replies = choices(DIR.index(enemy.dir)) if enemy.alive else (None,)
        margin = state.score[self.seat] - state.score[self.enemy]
        remaining = g.max_turns - g.turn

        ranks = {}
        for d in options:
            lives = kills = wins = 0
            worst = float("inf")
            for reply in replies:
                child = g.copy()
                cmd = [None, None]
                cmd[self.seat] = DIR[d]
                cmd[self.enemy] = DIR[reply] if reply is not None else None
                events = child.step(cmd)
                lives += child.beams[self.seat].alive
                kills += enemy.alive and not child.beams[self.enemy].alive
                delta = 0
                if any(e["t"] == "close" for e in events):
                    delta = child.score(self.seat) - child.score(self.enemy) - margin
                worst = min(worst, delta)
                wins += remaining == 1 and child.winner == self.seat
            ranks[d] = (wins, worst, lives, kills) if remaining == 1 else (lives, worst, kills)
        fallback = max(options, key=ranks.__getitem__)
        safe = tuple(d for d in options if ranks[d][0] == ranks[fallback][0])
        if remaining <= 1 or len(safe) == 1 or ranks[fallback][0] == 0:
            return self._choose(p, (fallback,))

        home = trail = 0
        enemy_marks = 0
        for bit, owner, mark in zip(self.bits, g.owner, g.trail):
            if owner == self.seat:
                home |= bit
            if mark == self.seat:
                trail |= bit
            enemy_marks += mark == self.enemy
        if enemy.alive and self.enemy_alive and 3 <= self.last_length <= 12 and enemy_marks <= 1:
            self.short_loops += 1
        self.enemy_alive, self.last_length = enemy.alive, enemy_marks
        self.long_loop |= enemy_marks >= 17
        invade = self.compact and (self.long_loop or self.short_loops < 2)

        kill = max(safe, key=lambda d: (ranks[d][2], ranks[d][1]))
        if ranks[kill][2] == len(replies) and ranks[kill][1] >= ranks[fallback][1] - 3:
            return self._choose(p, (kill,))

        limit = min(remaining, 34 if margin < -75 else 30)
        risks = self._risks(g, limit)
        if self.expected == (p, heading) and self.route and self.route[0] in safe:
            result = self._walk_route(p, home, trail, self.route[:limit])
            if result and not (result[0] & risks[result[1]]) and ranks[fallback][1] < 8:
                return self._choose(p, self.route[:result[1]])

        best_plan, best_value = (), -float("inf")
        caution = 0.45 if margin >= -35 else 0.24
        for _, _, plan, marks in self._loops(p, safe, home, trail, risks, limit, deadline, caution):
            if perf_counter() >= deadline:
                break
            child = g.copy()
            child.trail = [(-1 if mark == self.seat else mark) for mark in g.trail]
            pending = marks
            while pending:
                bit = pending & -pending
                child.trail[bit.bit_length() - 1] = self.seat
                pending ^= bit
            captured = child.fill_cells(self.seat)
            stolen = 0
            for k in captured:
                stolen += child.owner[k] == self.enemy
                child.owner[k] = self.seat
            gain = child.score(self.seat) - child.score(self.enemy) - margin
            exposed = COUNT(marks & risks[len(plan)])
            value = (gain + (0.16 * stolen if invade else 0.0)) / (len(plan) + 6)
            value /= 1 + caution * exposed
            if value > best_value:
                best_value, best_plan = value, plan
        if ranks[fallback][1] > 0 and ranks[fallback][1] / 5 > best_value + 0.3:
            return self._choose(p, (fallback,))
        if best_plan and best_value > 0:
            return self._choose(p, best_plan)
        direction = self._retreat(p, safe, home, trail, risks, limit, deadline, ranks, fallback)
        return self._choose(p, (direction,))

    def _choose(self, p, route):
        d = route[0]
        self.route = route[1:]
        path = self.moves[p][d]
        self.expected = (path[-1], d) if path else None
        return DIR[d]

    def _risks(self, game, limit):
        b = game.beams[self.enemy]
        offset = 0 if b.alive else b.respawn
        p = game.idx(b.x, b.y) if b.alive else self.spawn[self.enemy]
        heading = DIR.index(b.dir) if b.alive else (0 if self.enemy == 0 else 2)
        masks = [0] * (limit + 1)
        queue = deque([(p, heading, offset)])
        seen = {4 * p + heading}
        if offset <= limit:
            masks[offset] = self.bits[p]
        while queue:
            p, heading, t = queue.popleft()
            if t >= limit:
                continue
            for d in choices(heading):
                for k in self.rays[p][d]:
                    masks[t + 1] |= self.bits[k]
                path = self.moves[p][d]
                if path:
                    key = 4 * path[-1] + d
                    if key not in seen:
                        seen.add(key)
                        queue.append((path[-1], d, t + 1))
        for t in range(1, limit + 1):
            masks[t] |= masks[t - 1]
        return masks

    def _advance(self, p, d, home, trail):
        path = self.moves[p][d]
        if not path:
            return None
        for k in path:
            bit = self.bits[k]
            if trail & bit:
                return None
            if home & bit:
                if trail:
                    return path[-1], trail, True
            else:
                trail |= bit
        return path[-1], trail, False

    def _walk_route(self, p, home, trail, route):
        for t, d in enumerate(route, 1):
            move = self._advance(p, d, home, trail)
            if not move:
                return None
            p, trail, closed = move
            if closed:
                return trail, t
        return None

    def _loops(self, p, safe, home, trail, risks, limit, deadline, caution):
        heaps = {d: [] for d in safe}
        serial = 0

        def visit(pos, marks, plan, directions, index, x0, y0, x1, y1):
            nonlocal serial
            d = directions[index]
            for length in range(1, min(16, limit - len(plan)) + 1):
                if perf_counter() >= branch_deadline:
                    break
                move = self._advance(pos, d, home, marks)
                if not move:
                    break
                pos, marks, closed = move
                x, y = self.xy[pos]
                x0, x1 = min(x, x0), max(x, x1)
                y0, y1 = min(y, y0), max(y, y1)
                if closed:
                    steps = plan + (d,) * length
                    t = len(steps)
                    risk = COUNT(marks & risks[t])
                    rating = ((x1-x0+1)*(y1-y0+1) + 0.7 * COUNT(marks)) / ((t+6)*(1+caution*risk))
                    heap = heaps[steps[0]]
                    item = rating, serial, steps, marks
                    serial += 1
                    if len(heap) < 9:
                        heappush(heap, item)
                    elif rating > heap[0][0]:
                        heapreplace(heap, item)
                    break
                if index < 3 and length in LENGTHS:
                    visit(pos, marks, plan + (d,) * length, directions, index + 1, x0, y0, x1, y1)

        x, y = self.xy[p]
        begin = perf_counter()
        window = max(0.0, deadline - begin - 0.008)
        for index, (d, side) in enumerate(((d, side) for d in safe for side in (-1, 1)), 1):
            branch_deadline = begin + window * index / (2 * len(safe))
            turn = (d + side) % 4
            visit(p, trail, (), (d, turn, d ^ 2, turn ^ 2), 0, x, y, x, y)
        return sorted((entry for h in heaps.values() for entry in h), reverse=True)

    def _retreat(self, p, options, home, trail, risks, limit, deadline, ranks, fallback):
        queue = deque((p, d, d, trail, 1) for d in options)
        seen = set()
        best = (-float("inf"), fallback)
        while queue and perf_counter() < deadline:
            p, d, root, marks, t = queue.popleft()
            move = self._advance(p, d, home, marks)
            if not move:
                continue
            end, marks, closed = move
            risk = COUNT(marks & risks[t])
            value = 30 * closed + 3 * bool(home & self.bits[end]) - 3 * risk - t
            value += 0.1 * ranks[root][1] - 4 * (end in self.recent)
            if value > best[0]:
                best = value, root
            key = 4 * end + d
            if not closed and key not in seen and t < min(limit, 8):
                seen.add(key)
                queue.extend((end, nxt, root, marks, t + 1) for nxt in choices(d))
        return best[1]
