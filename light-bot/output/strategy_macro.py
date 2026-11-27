"""光点对决策略。沿用短程规划，增加按地图尺寸采样的大矩形路线。"""

from collections import deque
from heapq import heappush, heapreplace
from time import perf_counter

from sdk import InitState, TurnState


DIRECTIONS = "URDL"
DELTAS = ((0, -1), (1, 0), (0, 1), (-1, 0))
POPCOUNT = getattr(int, "bit_count", lambda bits: bin(bits).count("1"))
RUN_DEPTHS = {1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 18}
THREAT_HORIZON = 30
SEARCH_SECONDS = 0.048
SHORTLIST_SIZE = 18


def legal_directions(heading):
    return heading, (heading + 3) % 4, (heading + 1) % 4


class Strategy:
    def __init__(self, init: InitState):
        self.seat = init.seat
        self.rival = 1 - self.seat
        self.size = size = init.map.size
        self.cells = count = size * size
        self.bits = tuple(1 << k for k in range(count))
        self.all_cells = (1 << count) - 1
        self.rows = tuple(k // size for k in range(count))
        self.cols = tuple(k % size for k in range(count))
        left = sum(self.bits[y * size] for y in range(size))
        right = left << (size - 1)
        self.from_left = self.all_cells ^ right
        self.from_right = self.all_cells ^ left
        row = (1 << size) - 1
        self.boundary = left | right | row | (row << (size * (size - 1)))

        terrain = "".join(init.map.terrain)
        self.keys = sum(bit for bit, cell in zip(self.bits, terrain) if cell == "*")
        passable = sum(bit for bit, cell in zip(self.bits, terrain) if cell != "#")
        bases = []
        spawns = []
        for x, y in init.map.calib:
            spawns.append(y * size + x)
            bases.append(sum(self.bits[cy * size + cx]
                             for cy in range(y - 1, y + 2)
                             for cx in range(x - 1, x + 2)))
        self.spawns = spawns
        self.bases = bases
        self.capturable = passable & ~(bases[0] | bases[1])

        self.actions = []
        self.rays = []
        for pos in range(count):
            x, y = self.cols[pos], self.rows[pos]
            steps = init.map.move_steps(x, y)
            actions = []
            for dx, dy in DELTAS:
                path = []
                for step in range(1, steps + 1):
                    nx, ny = x + dx * step, y + dy * step
                    if not (0 <= nx < size and 0 <= ny < size):
                        break
                    target = ny * size + nx
                    if terrain[target] == "#":
                        break
                    path.append(target)
                actions.append(tuple(path) if terrain[pos] != "#" else ())
            self.actions.append(tuple(actions))
        self.moves = tuple(
            tuple((path[-1], self.bits[path[0]], self.bits[path[1]] if len(path) == 2 else 0)
                  if path and len(path) == init.map.move_steps(pos % size, pos // size)
                  else None for path in actions)
            for pos, actions in enumerate(self.actions)
        )
        for pos in range(count):
            rays = []
            for direction in range(4):
                ray = 0
                move = self.moves[pos][direction]
                while move:
                    dest, first, second = move
                    ray |= first | second
                    move = self.moves[dest][direction]
                rays.append(ray)
            self.rays.append(tuple(rays))
        self.plan = ()
        self.macro_plan = ()
        self.expected = None
        self.recent = deque(maxlen=18)

    def act(self, state: TurnState) -> str:
        start = perf_counter()
        game = state.game
        me = state.me
        if not me.alive:
            self.plan = ()
            self.expected = None
            self.recent.clear()
            return me.dir

        pos = game.idx(me.x, me.y)
        heading = DIRECTIONS.index(me.dir)
        if self.expected != (pos, heading):
            self.plan = ()
        self.recent.append(pos)
        remaining = game.max_turns - game.turn
        margin = state.score[self.seat] - state.score[self.rival]
        old_plan = self.plan
        self.plan = ()
        self.expected = None

        tactics = self._tactics(game, heading, margin, remaining)
        best_survival = max(result[0] for result in tactics.values())
        options = tuple(d for d, result in tactics.items() if result[0] == best_survival)
        if len(options) == 1 or best_survival == 0 or remaining == 1:
            direction = max(options, key=tactics.__getitem__)
            self._remember(pos, (direction,), old_plan)
            return DIRECTIONS[direction]

        homes = [0, 0]
        trail = enemy_trail = 0
        for bit, owner, mark in zip(self.bits, game.owner, game.trail):
            if owner >= 0:
                homes[owner] |= bit
            if mark == self.seat:
                trail |= bit
            if mark == self.rival:
                enemy_trail |= bit
        home, enemy_home = homes[self.seat], homes[self.rival]
        threats, distances = self._enemy_arrivals(game, min(THREAT_HORIZON, remaining))

        # A cut guaranteed against every legal reply is usually worth one turn.
        kill = max(options, key=lambda d: (tactics[d][2], tactics[d][1]))
        if tactics[kill][2] and tactics[kill][1] >= -3:
            self._remember(pos, (kill,), old_plan)
            return DIRECTIONS[kill]

        if game.beams[self.rival].alive and margin >= 25 and POPCOUNT(enemy_trail) >= 8:
            pursuit = self._pursuit(
                pos, options, home, enemy_home, trail, enemy_trail, threats, tactics, [1000]
            )
            if pursuit is not None and pursuit[1] <= 5:
                direction, _ = pursuit
                self._remember(pos, (direction,))
                return DIRECTIONS[direction]

        caution = 0.48 if margin >= -24 else 0.22
        if remaining <= 70:
            caution = 0.58 if margin > 0 else 0.12
        limit = min(THREAT_HORIZON, remaining)
        macro_continuation = old_plan and old_plan == self.macro_plan
        old_limit = remaining if macro_continuation else limit
        old_route = self._check_route(pos, old_plan, home, trail, old_limit) if old_plan else None
        if old_route and old_plan[0] in options:
            old_plan, old_trail = old_route
            if macro_continuation:
                # Revalidate the whole path, and abandon it if the rival can reach
                # our exposed trail soon. Check farther ahead when first choosing it.
                danger = threats[min(8, len(old_plan))]
                if not old_trail & danger and max(tactics[d][1] for d in options) <= 5:
                    self._remember(pos, old_plan)
                    self.macro_plan = self.plan
                    return DIRECTIONS[old_plan[0]]
                if len(old_plan) > limit:
                    old_route = None
        if old_route and old_plan[0] in options:
            exposure = POPCOUNT(old_trail & threats[len(old_plan)])
            # Keep a safe route to avoid wasting turns by switching plans.
            if exposure == 0 and remaining > 40 and max(tactics[d][1] for d in options) <= 5:
                self._remember(pos, old_plan)
                return DIRECTIONS[old_plan[0]]
        else:
            old_route = None

        scores = self._scores(home, enemy_home)
        best_value = float("-inf")
        best_plan = ()
        if old_route:
            best_plan = old_plan
            best_value = self._route_value(
                old_trail, len(old_plan), home, enemy_home, scores, threats, caution, remaining
            ) + 0.20
        route = self._find_routes(
            pos, options, home, enemy_home, trail, threats, caution,
            limit, start + SEARCH_SECONDS,
        )
        for _, _, directions, capture_trail in route:
            value = self._route_value(
                capture_trail, len(directions), home, enemy_home, scores, threats, caution, remaining
            )
            if value > best_value:
                best_value, best_plan = value, directions

        macro = ()
        if not trail and self.size >= 28 and remaining > THREAT_HORIZON:
            for directions, marks in self._macro_routes(pos, options, home, remaining):
                turns = len(directions)
                # Enemy reach is an upper bound. Evaluate plausible near-term
                # interceptions, then repeat the safety check every action.
                horizon = min(THREAT_HORIZON, (turns + 2) // 3)
                risk = POPCOUNT(marks & threats[horizon])
                value = self._route_value(marks, turns, home, enemy_home, scores,
                                          threats, caution, remaining, risk)
                if value > best_value:
                    best_value, best_plan, macro = value, directions, directions

        # React to nearby exposed enemy trails that can be cut before a return.
        attack = self._intercept(pos, options, home, trail, enemy_trail, distances, game)
        if attack is not None:
            attack_dir, attack_turns = attack
            attack_value = 5.0 - 1.2 * (attack_turns - 1) + min(2.0, POPCOUNT(enemy_trail) / 12)
            if best_value < attack_value:
                self._remember(pos, (attack_dir,))
                return DIRECTIONS[attack_dir]

        immediate = max(options, key=lambda d: (tactics[d][1], tactics[d][3]))
        if tactics[immediate][1] > 0:
            immediate_value = tactics[immediate][1] / (4.0 if remaining <= 15 else 5.0)
            if immediate_value >= best_value + 0.4:
                self._remember(pos, (immediate,))
                return DIRECTIONS[immediate]

        if best_plan and (best_value > 0 or (trail and best_value > -1.0)):
            self._remember(pos, best_plan)
            self.macro_plan = self.plan if macro else ()
            return DIRECTIONS[best_plan[0]]

        direction = self._fallback(pos, options, home, trail, threats, tactics)
        self._remember(pos, (direction,), old_plan)
        return DIRECTIONS[direction]

    def _pursuit(self, pos, options, home, enemy_home, trail, enemy_trail,
                 threats, tactics, budget):
        x, y = self.cols[pos], self.rows[pos]
        max_turns = min(8, len(threats) - 1)
        nearest_target = min(max_turns * 2 + 1, self.size * 2)
        scan = enemy_trail
        while scan:
            bit = scan & -scan
            k = bit.bit_length() - 1
            nearest_target = min(nearest_target, abs(x - self.cols[k]) + abs(y - self.rows[k]))
            scan ^= bit
        if nearest_target > 2 * max_turns:
            return None

        earliest_return = len(threats) + 1
        for turns, threat in enumerate(threats[:max_turns + 1]):
            if enemy_home & threat:
                earliest_return = turns
                break
        # A short grace period lets pressure force an early return.
        limit = min(max_turns, earliest_return + 2)
        if nearest_target > 2 * limit:
            return None

        reply_count = 3
        roots = [d for d in options
                 if tactics[d][0] == reply_count and tactics[d][1] >= -4]
        queue = deque((pos, d, d, 1, trail) for d in roots)
        seen = set()
        best = None
        checked_returns = set()
        while queue:
            budget[0] -= 1
            if budget[0] < 0:
                break
            node, direction, root, turns, marks = queue.popleft()
            move = self.moves[node][direction]
            if move is None:
                continue
            end, first, second = move
            swept = first | second
            if swept & marks:
                continue
            new_marks = marks | (swept & ~home)
            if new_marks & threats[turns]:
                continue
            if swept & enemy_trail and (turns > 1 or tactics[root][3] > 0):
                attempt = end, direction
                if attempt not in checked_returns:
                    checked_returns.add(attempt)
                    retreat = self._pursuit_return(end, direction, home, new_marks, budget)
                    if retreat is not None:
                        rank = (2 * turns + retreat, turns, -tactics[root][3])
                        if best is None or rank < best[0]:
                            best = rank, (root, retreat)
            if turns >= limit or (best is not None and 2 * (turns + 1) > best[0][0]):
                continue
            key = end, direction, root
            if key in seen:
                continue
            seen.add(key)
            for d in legal_directions(direction):
                queue.append((end, d, root, turns + 1, new_marks))
        return best[1] if best else None

    def _pursuit_return(self, pos, heading, home, trail, budget):
        if self.bits[pos] & home:
            return 0
        queue = deque([(pos, heading, trail, 0)])
        seen = {(pos, heading)}
        while queue:
            budget[0] -= 1
            if budget[0] < 0:
                return None
            pos, heading, trail, turns = queue.popleft()
            if turns >= 7:
                continue
            for direction in legal_directions(heading):
                move = self._advance(pos, direction, home, trail)
                if move is None:
                    continue
                end, marks, closed = move
                if closed or self.bits[end] & home:
                    return turns + 1
                key = end, direction
                if key not in seen:
                    seen.add(key)
                    queue.append((end, direction, marks, turns + 1))
        return None

    def _remember(self, pos, plan, old_plan=()):
        direction = plan[0]
        self.plan = old_plan[1:] if old_plan[:1] == (direction,) else plan[1:]
        move = self.moves[pos][direction]
        self.expected = (move[0], direction) if move else None

    def _tactics(self, game, heading, margin, remaining):
        enemy = game.beams[self.rival]
        replies = (None,)
        if enemy.alive:
            replies = tuple(DIRECTIONS[d] for d in legal_directions(DIRECTIONS.index(enemy.dir)))
        ranks = {}
        for direction in legal_directions(heading):
            alive = kills = wins = 0
            margins = []
            for reply in replies:
                sim = game.copy()
                commands = [None, None]
                commands[self.seat] = DIRECTIONS[direction]
                commands[self.rival] = reply
                events = sim.step(commands)
                alive += sim.beams[self.seat].alive
                kills += enemy.alive and not sim.beams[self.rival].alive
                change = 0
                if any(event["t"] == "close" for event in events):
                    change = sim.score(self.seat) - sim.score(self.rival) - margin
                margins.append(change)
                if remaining == 1 and sim.winner == self.seat:
                    wins += 1
            ranks[direction] = (alive, min(margins), kills == len(replies), kills, wins)
        if remaining == 1:
            # The last turn has no survival requirement beyond its effect on the result.
            ranks = {d: (rank[4], rank[1], rank[0], rank[3], rank[2]) for d, rank in ranks.items()}
        return ranks

    def _enemy_arrivals(self, game, limit):
        # Ignore dynamic trails to estimate how early a rival could reach each cell.
        enemy = game.beams[self.rival]
        if enemy.alive:
            offset = 0
            pos = game.idx(enemy.x, enemy.y)
            heading = DIRECTIONS.index(enemy.dir)
        else:
            offset = enemy.respawn
            pos = self.spawns[self.rival]
            heading = 0 if self.rival == 0 else 2
        reached = [0] * (limit + 1)
        distances = [limit + 2] * self.cells
        if offset <= limit:
            reached[offset] = self.bits[pos]
            distances[pos] = offset
        queue = deque([(pos, heading, offset)])
        seen = bytearray(4 * self.cells)
        seen[4 * pos + heading] = 1
        while queue:
            pos, heading, time = queue.popleft()
            if time >= limit:
                break
            arrival = time + 1
            for direction in legal_directions(heading):
                path = self.actions[pos][direction]
                for target in path:
                    if distances[target] > arrival:
                        distances[target] = arrival
                        reached[arrival] |= self.bits[target]
                move = self.moves[pos][direction]
                if move:
                    target = move[0]
                    index = 4 * target + direction
                    if not seen[index]:
                        seen[index] = 1
                        queue.append((target, direction, arrival))
        for time in range(1, len(reached)):
            reached[time] |= reached[time - 1]
        return reached, distances

    def _advance(self, pos, direction, home, trail):
        move = self.moves[pos][direction]
        if move is None:
            return None
        dest, first, second = move
        if first & trail:
            return None
        if first & home:
            if trail:
                return dest, trail, True
        else:
            trail |= first
        if second & trail:
            return None
        if second & home:
            if trail:
                return dest, trail, True
        else:
            trail |= second
        return dest, trail, False

    def _check_route(self, pos, path, home, trail, limit):
        for n, direction in enumerate(path[:limit], 1):
            move = self._advance(pos, direction, home, trail)
            if move is None:
                return None
            pos, trail, closed = move
            if closed:
                return path[:n], trail
        return None

    def _runs(self, pos, direction, home, trail, limit):
        for length in range(1, limit + 1):
            move = self._advance(pos, direction, home, trail)
            if move is None:
                break
            pos, trail, closed = move
            yield length, pos, trail, closed
            if closed:
                break

    def _find_routes(self, pos, options, home, enemy_home, trail, threats, caution, limit, deadline):
        if limit < 1 or perf_counter() >= deadline or not (self.capturable & ~home):
            return ()
        rays = self.rays
        row, col = self.rows, self.cols
        area = self._area_prefix(home, enemy_home)
        x0, y0, x1, y1 = col[pos], row[pos], col[pos], row[pos]
        trace = trail
        while trace:
            bit = trace & -trace
            k = bit.bit_length() - 1
            x0, y0, x1, y1 = min(x0, col[k]), min(y0, row[k]), max(x1, col[k]), max(y1, row[k])
            trace ^= bit

        fixed_box = (x0, y0, x1, y1)
        heaps = {d: [] for d in options}
        serial = 0
        steps = 0

        def consider(legs, endpoints, marks, turns):
            nonlocal serial
            x0, y0, x1, y1 = fixed_box
            for p in endpoints:
                x0, y0, x1, y1 = min(x0, col[p]), min(y0, row[p]), max(x1, col[p]), max(y1, row[p])
            points = area[y1 + 1][x1 + 1] - area[y0][x1 + 1] - area[y1 + 1][x0] + area[y0][x0]
            risk = POPCOUNT(marks & threats[turns])
            rough = (points + 0.35 * POPCOUNT(marks)) * self._efficiency(turns, risk, caution)
            heap = heaps[legs[0][0]]
            if len(heap) == SHORTLIST_SIZE and rough <= heap[0][0]:
                return
            directions = tuple(d for d, steps in legs for _ in range(steps))
            serial += 1
            item = rough, serial, directions, marks
            if len(heap) < SHORTLIST_SIZE:
                heappush(heap, item)
            else:
                heapreplace(heap, item)

        # Interleave root headings to give each a chance before the planning deadline.
        first_runs = [self._runs(pos, d, home, trail, min(18, limit)) for d in options]
        for _ in range(min(18, limit)):
            for first_dir, run in zip(options, first_runs):
                steps += 1
                if steps >= 12000 or (steps % 128 == 0 and perf_counter() >= deadline):
                    return tuple(item for heap in heaps.values() for item in heap)
                first = next(run, None)
                if first is None:
                    continue
                a, p, marks, closed = first
                if closed:
                    consider(((first_dir, a),), (p,), marks, a)
                    continue
                if a not in RUN_DEPTHS:
                    continue
                for side_dir in ((first_dir + 1) % 4, (first_dir + 3) % 4):
                    for b, q, marks2, closed in self._runs(p, side_dir, home, marks, min(18, limit - a)):
                        steps += 1
                        if steps >= 12000 or (steps % 128 == 0 and perf_counter() >= deadline):
                            return tuple(item for heap in heaps.values() for item in heap)
                        legs = ((first_dir, a), (side_dir, b))
                        if closed:
                            consider(legs, (p, q), marks2, a + b)
                            break
                        if b not in RUN_DEPTHS:
                            continue
                        back = (first_dir + 2) % 4
                        for c, r, marks3, closed in self._runs(q, back, home, marks2, min(18, limit - a - b)):
                            steps += 1
                            if steps >= 12000 or (steps % 128 == 0 and perf_counter() >= deadline):
                                return tuple(item for heap in heaps.values() for item in heap)
                            if closed:
                                consider(legs + ((back, c),), (p, q, r), marks3, a + b + c)
                                break
                            if a + b + c >= limit:
                                break
                            for last in ((side_dir + 2) % 4, side_dir):
                                if not (rays[r][last] & home):
                                    continue
                                for d, s, marks4, closed in self._runs(r, last, home, marks3, limit - a - b - c):
                                    steps += 1
                                    if steps >= 12000 or (steps % 128 == 0 and perf_counter() >= deadline):
                                        return tuple(item for heap in heaps.values() for item in heap)
                                    if closed:
                                        consider(legs + ((back, c), (last, d)),
                                                 (p, q, r, s), marks4, a + b + c + d)
                                        break
        return tuple(item for heap in heaps.values() for item in heap)

    def _macro_routes(self, pos, options, home, remaining):
        # Lengths are in cells. The last two legs align with the launch
        # coordinates using actual wind substeps, allowing a one-cell overshoot.
        sizes = (max(5, self.size // 5), max(8, self.size // 3))
        budget = min(remaining, self.size * 2, 100)
        for first in options:
            for turn in (-1, 1):
                side = (first + turn) % 4
                for depth in sizes:
                    for width in sizes:
                        end, marks, route = pos, 0, []
                        for leg, direction in enumerate((first, side, first ^ 2, side ^ 2)):
                            axis = self.cols if direction % 2 else self.rows
                            distance = (depth, width)[leg] if leg < 2 else abs(axis[pos] - axis[end])
                            start = end
                            while abs(axis[start] - axis[end]) < distance and len(route) < budget:
                                move = self._advance(end, direction, home, marks)
                                if move is None:
                                    break
                                end, marks, closed = move
                                route.append(direction)
                                if closed:
                                    if len(route) > THREAT_HORIZON:
                                        yield tuple(route), marks
                                    break
                            else:
                                if len(route) < budget:
                                    continue
                            break

    def _area_prefix(self, home, enemy_home):
        size = self.size
        available = self.capturable & ~home
        prefix = [[0] * (size + 1)]
        for y in range(size):
            line = [0]
            total = 0
            above = prefix[-1]
            for x in range(size):
                bit = self.bits[y * size + x]
                if bit & available:
                    total += (3 if bit & self.keys else 1) * (2 if bit & enemy_home else 1)
                line.append(above[x + 1] + total)
            prefix.append(line)
        return prefix

    def _score(self, owned, side):
        outer = owned & ~self.bases[side]
        edges = 4 * POPCOUNT(outer)
        edges -= POPCOUNT(outer & ((owned & self.from_left) << 1))
        edges -= POPCOUNT(outer & ((owned & self.from_right) >> 1))
        edges -= POPCOUNT(outer & (owned << self.size))
        edges -= POPCOUNT(outer & (owned >> self.size))
        return POPCOUNT(owned) + 2 * POPCOUNT(owned & self.keys) - edges // 3

    def _scores(self, home, enemy_home):
        return self._score(home, self.seat) - self._score(enemy_home, self.rival)

    @staticmethod
    def _efficiency(turns, risk, caution):
        return (1 / (turns + 5) + 0.012) / (1 + caution * risk)

    def _route_value(self, trail, turns, home, enemy_home, current, threats, caution, remaining,
                     risk=None):
        # Flood from the boundary. Terrain blocks movement, while only owned cells
        # and the projected trail block this flood.
        wall = home | trail
        open_cells = self.all_cells ^ wall
        outside = self.boundary & open_cells
        wave = outside
        while wave:
            wave = (((wave & self.from_left) << 1) | ((wave & self.from_right) >> 1)
                    | (wave << self.size) | (wave >> self.size)) & open_cells & ~outside
            outside |= wave
        claim = self.capturable & ~(outside | home)
        gain = self._scores(home | claim, enemy_home & ~claim) - current
        if risk is None:
            risk = POPCOUNT(trail & threats[turns])
        value = gain * self._efficiency(turns, risk, caution) - 0.045 * risk
        if remaining <= 70:
            value += gain / (max(12, remaining / 2) * (1 + caution * risk))
            if current < 0 < current + gain:
                value += 3.0 / (1 + caution * risk)
        return value

    def _intercept(self, pos, options, home, trail, enemy_trail, distances, game):
        enemy = game.beams[self.rival]
        if not enemy.alive or not enemy_trail:
            return None
        nearest = min(distances[k] for k, occupant in enumerate(game.owner) if occupant == self.rival)
        if nearest <= 1:
            return None
        queue = deque((pos, d, d, 1, trail) for d in options)
        while queue:
            pos, direction, first, time, marks = queue.popleft()
            move = self.moves[pos][direction]
            if not move:
                continue
            end, a, b = move
            if (a | b) & marks:
                continue
            if (a | b) & enemy_trail:
                return first, time
            if time + 1 >= min(nearest, 4) or (a | b) & ~home:
                continue
            for d in legal_directions(direction):
                queue.append((end, d, first, time + 1, marks))
        return None

    def _fallback(self, pos, options, home, trail, threats, tactics):
        if trail:
            queue = deque((pos, d, d, 1, trail) for d in options)
            visited = set()
            while queue:
                position, direction, root, time, marks = queue.popleft()
                move = self._advance(position, direction, home, marks)
                if move is None:
                    continue
                end, new_marks, closed = move
                if closed:
                    return root
                if (end, direction) in visited or time >= 13:
                    continue
                visited.add((end, direction))
                for d in legal_directions(direction):
                    queue.append((end, d, root, time + 1, new_marks))
        # Move through safe territory to a new frontier when no loop starts here.
        queue = deque()
        seen = set()
        best = None
        recent = set(self.recent)
        frontier = self.capturable & ~home
        enemy_near = threats[min(4, len(threats) - 1)]
        for d in options:
            move = self.moves[pos][d]
            if move:
                end, a, b = move
                if not ((a | b) & trail):
                    queue.append((end, d, d, 1))
                    seen.add((end, d))
        while queue:
            end, direction, root, distance = queue.popleft()
            if distance > 12:
                break
            point = self.bits[end]
            neighbors = ((point << self.size) | (point >> self.size)
                         | ((point & self.from_left) << 1) | ((point & self.from_right) >> 1))
            free = (neighbors | point) & frontier & ~enemy_near
            if free:
                rank = (POPCOUNT(free) * 2 - distance - 4 * (end in recent),
                        tactics[root][1], tactics[root][3])
                if best is None or rank > best[0]:
                    best = rank, root
            if not (point & home):
                continue
            for d in legal_directions(direction):
                move = self.moves[end][d]
                if move and (move[0], d) not in seen and not ((move[1] | move[2]) & trail):
                    seen.add((move[0], d))
                    queue.append((move[0], d, root, distance + 1))
        if best:
            return best[1]
        return max(options, key=lambda d: (
            tactics[d][1], tactics[d][3],
            bool(self.moves[pos][d] and self.bits[self.moves[pos][d][0]] & home),
            not self.moves[pos][d] or self.moves[pos][d][0] not in recent,
        ))
