"""Independent rectangular land-grab opponent for the local practice arena."""

from arena import Greedy, DIRECTIONS, DX, DY


class Strategy(Greedy):
    def __init__(self, init):
        super().__init__(init)
        self.n = init.map.size
        self.plan = ()
        self.travel = []
        n = self.n
        for k, tile in enumerate(init.map.tiles):
            x, y = k % n, k // n
            speed = init.map.move_steps(x, y)
            options = []
            for dx, dy in zip(DX, DY):
                cells = []
                for i in range(1, speed + 1):
                    xx, yy = x + i * dx, y + i * dy
                    if not 0 <= xx < n or not 0 <= yy < n or init.map.tiles[yy * n + xx] == "#":
                        cells = []
                        break
                    cells.append(yy * n + xx)
                options.append(tuple(cells))
            self.travel.append(tuple(options))

    def act(self, state):
        game = state.game
        side = self.seat
        me, other = game.beams[side], game.beams[1 - side]
        if not me.alive:
            self.plan = ()
            return me.dir
        cell = game.idx(me.x, me.y)
        heading = DIRECTIONS.index(me.dir)
        if self.plan and self.plan[0] != heading ^ 2:
            next_cells = self.travel[cell][self.plan[0]]
            if next_cells and not any(game.trail[k] == side for k in next_cells):
                if not other.alive or abs(other.x - me.x) + abs(other.y - me.y) > 4:
                    result = self.plan[0]
                    self.plan = self.plan[1:]
                    return DIRECTIONS[result]
        self.plan = ()
        if game.owner[cell] != side:
            return super().act(state)
        self.plan = self.find_plan(game, cell, heading)
        if not self.plan:
            return super().act(state)
        result = self.plan[0]
        self.plan = self.plan[1:]
        return DIRECTIONS[result]

    def find_plan(self, game, cell, heading):
        side = self.seat
        n = self.n
        ox, oy = game.beams[1 - side].x, game.beams[1 - side].y
        owner = game.owner
        terrain = game.map.tiles
        base = game.map.base
        best = None
        best_plan = ()

        def extend(anchor, seen, directions, direction, length):
            steps = list(directions)
            passed = seen.copy()
            start = anchor
            for _ in range(length):
                route = self.travel[start][direction]
                if not route or any(k in passed for k in route):
                    return
                steps.append(direction)
                for k in route:
                    if owner[k] == side:
                        if passed:
                            return k, passed, tuple(steps), True
                    else:
                        passed.add(k)
                start = route[-1]
            return start, passed, tuple(steps), False

        for first in (heading, (heading + 1) % 4, (heading - 1) % 4):
            for length in (5, 9, 14, 20):
                initial = extend(cell, set(), (), first, length)
                if initial is None or initial[3] or not initial[1]:
                    continue
                for delta in (1, -1):
                    turn = (first + delta) % 4
                    for width in (3, 7, 11, 16):
                        corner = extend(*initial[:3], turn, width)
                        if corner is None or corner[3]:
                            continue
                        parallel = extend(*corner[:3], first ^ 2, length)
                        if parallel is None:
                            continue
                        closure = parallel if parallel[3] else extend(*parallel[:3], turn ^ 2, width + 2)
                        if closure is None or not closure[3]:
                            continue
                        _, claimed, route, _ = closure
                        xs = [k % n for k in claimed | {cell}]
                        ys = [k // n for k in claimed | {cell}]
                        value = 0
                        danger = min(abs(k % n - ox) + abs(k // n - oy) for k in claimed)
                        for y in range(min(ys), max(ys) + 1):
                            for x in range(min(xs), max(xs) + 1):
                                k = y * n + x
                                if owner[k] != side and terrain[k] != "#" and base[k] < 0:
                                    value += (3 if terrain[k] == "*" else 1) * (2 if owner[k] >= 0 else 1)
                        estimated = value / (5 + len(route)) - max(0, len(route) // 2 - danger) * 0.18
                        rank = (estimated, value)
                        if best is None or rank > best:
                            best, best_plan = rank, route
        return best_plan
