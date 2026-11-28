"""光点对决策略。对手逼近描线时优先完成安全闭圈。"""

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
        special = self._special_move(game, pos, tactics, remaining, start)
        if special is not None:
            self._remember(pos, (special,), old_plan)
            return DIRECTIONS[special]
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
        urgent_return = bool(trail & threats[min(4, len(threats) - 1)])

        # A cut guaranteed against every legal reply is usually worth one turn.
        kill = max(options, key=lambda d: (tactics[d][2], tactics[d][1]))
        if tactics[kill][2] and tactics[kill][1] >= -3:
            self._remember(pos, (kill,), old_plan)
            return DIRECTIONS[kill]

        if (not urgent_return and game.beams[self.rival].alive
                and margin >= 25 and POPCOUNT(enemy_trail) >= 8):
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
        old_route = self._check_route(pos, old_plan, home, trail, limit) if old_plan else None
        if old_route and old_plan[0] in options:
            old_plan, old_trail = old_route
            exposure = POPCOUNT(old_trail & threats[len(old_plan)])
            # Keep a safe route to avoid wasting turns by switching plans.
            if (exposure == 0 and remaining > 40 and max(tactics[d][1] for d in options) <= 5
                    and self._keep_route(game, old_plan)):
                self._remember(pos, old_plan)
                return DIRECTIONS[old_plan[0]]
        else:
            old_route = None

        scores = self._scores(home, enemy_home)
        best_value = float("-inf")
        best_plan = ()
        safe_return = ()
        safe_rank = None
        evaluated = []
        if old_route:
            best_plan = old_plan
            best_value = self._route_value(
                old_trail, len(old_plan), home, enemy_home, scores, threats, caution, remaining
            ) + 0.20
            if urgent_return and not old_trail & threats[len(old_plan)]:
                safe_return = old_plan
                safe_rank = len(old_plan), -best_value
        route = self._find_routes(
            pos, options, home, enemy_home, trail, threats, caution,
            limit, start + SEARCH_SECONDS,
        )
        for _, _, directions, capture_trail in route:
            value = self._route_value(
                capture_trail, len(directions), home, enemy_home, scores, threats, caution, remaining
            )
            evaluated.append((value, directions, capture_trail))
            if urgent_return and not capture_trail & threats[len(directions)]:
                rank = len(directions), -value
                if safe_rank is None or rank < safe_rank:
                    safe_return, safe_rank = directions, rank
            if value > best_value:
                best_value, best_plan = value, directions

        if safe_return:
            self._remember(pos, safe_return)
            return DIRECTIONS[safe_return[0]]

        best_value, best_plan = self._choose_route(
            game, pos, home, enemy_home, threats, evaluated, best_value, best_plan
        )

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
            return DIRECTIONS[best_plan[0]]

        direction = self._fallback(pos, options, home, trail, threats, tactics)
        self._remember(pos, (direction,), old_plan)
        return DIRECTIONS[direction]

    def _special_move(self, game, pos, tactics, remaining, start):
        return None

    def _keep_route(self, game, plan):
        return True

    def _choose_route(self, game, pos, home, enemy_home, threats, evaluated, value, plan):
        return value, plan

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

    def _quiet_outcomes(self, game, side):
        """Survival by direction; None means this move needs the rules engine."""
        beam = game.beams[side]
        pos = game.idx(beam.x, beam.y)
        already_drawing = side in game.trail
        outcomes = {}
        for d in legal_directions(DIRECTIONS.index(beam.dir)):
            drawing = already_drawing
            # actions includes a legal first substep even if wind's second
            # substep hits a wall. Process it before resolving the crash.
            for k in self.actions[pos][d]:
                if game.trail[k] == side:
                    outcome = False
                    break
                if game.trail[k] == 1 - side:
                    outcome = None
                    break
                if game.owner[k] == side:
                    if drawing:
                        outcome = None
                        break
                else:
                    drawing = True
            else:
                outcome = self.moves[pos][d] is not None
            outcomes[d] = outcome
        return outcomes

    def _tactics(self, game, heading, margin, remaining):
        enemy = game.beams[self.rival]
        me = game.beams[self.seat]
        independent = (remaining > 1 and me.alive and enemy.alive
                       and abs(me.x - enemy.x) + abs(me.y - enemy.y) > 4)
        if independent:
            mine = self._quiet_outcomes(game, self.seat)
            theirs = self._quiet_outcomes(game, self.rival)
        replies = (None,)
        if enemy.alive:
            replies = tuple(DIRECTIONS[d] for d in legal_directions(DIRECTIONS.index(enemy.dir)))
        ranks = {}
        for direction in legal_directions(heading):
            alive = kills = wins = 0
            margins = []
            for reply in replies:
                if independent:
                    survive = mine[direction]
                    enemy_survives = theirs[DIRECTIONS.index(reply)]
                    if survive is not None and enemy_survives is not None:
                        alive += survive
                        kills += not enemy_survives
                        margins.append(0)
                        continue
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

    def _claim(self, home, trail):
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
        return self.capturable & ~(outside | home)

    def _route_value(self, trail, turns, home, enemy_home, current, threats, caution, remaining):
        claim = self._claim(home, trail)
        gain = self._scores(home | claim, enemy_home & ~claim) - current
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


class Strategy(RouteStrategy):
    features = frozenset(('bends',))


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


Strategy = CloseRaceStrategy
