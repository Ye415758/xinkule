"""Claude 光点策略：精确威胁模型 + 必杀判定 + 精确收益路线搜索。

坐标 k = y * n + x，位图第 k 位表示格子 k。方向编号 0=U 1=R 2=D 3=L。
"""
from collections import deque
from time import perf_counter

from sdk import InitState, TurnState


DIR_CHARS = "URDL"
DX = (0, 1, 0, -1)
DY = (-1, 0, 1, 0)
INF = 10 ** 6

SEARCH_BUDGET = 0.110      # 每回合路线搜索预算（秒）
HARD_BUDGET = 0.110        # 包含战术校验的总上限
MARGIN = 0                 # 闭合安全余量（回合）
REACH_HORIZON = 90
SWITCH_GAIN = 1.08         # 新路线要比现有计划好 8% 才切换
RESTART = 5                # 对手被切断后的检修回合数（复活延迟）
RESP_CLEARANCE = 12        # 复活后至少需要多少回合才能触达我的描线，才允许攻击
ATTACK_TIE = 30            # 对手领先或落后不超过该分差时，攻击有优先权
ATTACK_STAKE = 120         # 对手描线价值达到该值时，无论比分如何都攻击
RETAIN_PENALTY = 0.5       # 易被包围孤岛的价值折扣
POCKET_REACH = 2           # 对手能轻易封堵的缺口半宽
HARASS_MIN = 40            # 对手描线一旦闭合，双方分差变化达到该值才施压
HARASS_GAP = 4            # 我触达其描线的时间比其回家时间最多慢这么多回合


def popcount(x):
    return bin(x).count("1")  # 兼容 Python 3.9（比赛环境无 int.bit_count）


class Strategy:
    def __init__(self, init: InitState):
        self.seat = init.seat
        self.rival = 1 - init.seat
        board = init.map
        n = self.n = board.size
        N = self.N = n * n
        self.ALL = (1 << N) - 1
        col0 = sum(1 << (y * n) for y in range(n))
        self.not_first = self.ALL ^ col0
        self.not_last = self.ALL ^ (col0 << (n - 1))
        row = (1 << n) - 1
        self.border = col0 | (col0 << (n - 1)) | row | (row << (n * (n - 1)))

        terrain = "".join(board.terrain)
        self.wall = sum(1 << k for k, c in enumerate(terrain) if c == "#")
        self.keys = sum(1 << k for k, c in enumerate(terrain) if c == "*")
        self.passable = self.ALL & ~self.wall
        wind = set()
        for zone in board.boost_zones:
            for p in zone.cells:
                x, y = p
                wind.add(y * n + x)
        self.is_wind = [k in wind for k in range(N)]
        self.windbits = sum(1 << k for k in wind)
        self.spawn = []
        self.base = []
        for x, y in board.calib:
            self.spawn.append(y * n + x)
            self.base.append(sum(1 << (cy * n + cx) for cy in range(y - 1, y + 2)
                                 for cx in range(x - 1, x + 2)))
        self.bases = self.base[0] | self.base[1]
        self.capturable = self.passable & ~self.bases

        # trans[k*4+d] = (touched cells tuple, landing) or None when crashing.
        passable = [c != "#" for c in terrain]
        trans = [None] * (N * 4)
        for k in range(N):
            if not passable[k]:
                continue
            x0, y0 = k % n, k // n
            steps = 2 if self.is_wind[k] else 1
            for d in range(4):
                x, y = x0, y0
                touched = []
                ok = True
                for _ in range(steps):
                    x += DX[d]
                    y += DY[d]
                    if not (0 <= x < n and 0 <= y < n) or not passable[y * n + x]:
                        ok = False
                        break
                    touched.append(y * n + x)
                if ok:
                    trans[k * 4 + d] = (tuple(touched), touched[-1])
        self.trans = trans
        # reverse: landing -> list of (source, touched)
        rev = [[] for _ in range(N)]
        for k in range(N):
            for d in range(4):
                t = trans[k * 4 + d]
                if t is not None:
                    rev[t[1]].append((k, t[0]))
        self.rev = rev

        self.plan = []            # remaining planned actions
        self.plan_pos = None
        self.gain_cache = {}
        self.cache_key = None
        self.turn = 0
        self.max_turns = getattr(init, "max_turns", 600) or 600
        self.stats = {"attack": 0, "veto": 0, "emergency": 0}

    # ------------------------------------------------------------ bit helpers
    def shift(self, x, d):
        if d == 0:
            return x >> self.n
        if d == 2:
            return (x << self.n) & self.ALL
        if d == 1:
            return (x & self.not_last) << 1
        return (x & self.not_first) >> 1

    def reach(self, start, t_start, movable, horizon):
        """Cumulative touch sets R[t] (t = 0..horizon) for a beam starting at `start`."""
        R = [0] * (horizon + 1)
        if t_start > horizon:
            return R
        shift = self.shift
        wind = self.windbits
        vis = start
        frontier = start
        cum = start
        R[t_start] = cum
        t = t_start
        while t < horizon:
            t += 1
            if frontier:
                single = frontier & ~wind
                gust = frontier & wind
                land = 0
                touch = 0
                for d in range(4):
                    if single:
                        land |= shift(single, d) & movable
                    if gust:
                        mid = shift(gust, d) & movable
                        if mid:
                            l2 = shift(mid, d) & movable
                            if l2:
                                land |= l2
                                touch |= shift(l2, d ^ 2) & mid
                cum |= touch | land
                frontier = land & ~vis
                vis |= land
            R[t] = cum
        return R

    def reach_dir(self, starts, t_start, movable, horizon):
        """Direction-aware touch sets. A beam cannot reverse, so it is tracked per heading.

        starts: list of (cell_bit, heading); heading None means any heading.
        Returns R with R[t] = cells the beam can touch by time t (cumulative).
        """
        R = [0] * (horizon + 1)
        if t_start > horizon:
            return R
        S = [0, 0, 0, 0]
        for bit, h in starts:
            for hh in (range(4) if h is None else (h,)):
                S[hh] |= bit
        shift = self.shift
        wind = self.windbits
        cum = S[0] | S[1] | S[2] | S[3]
        for t in range(t_start, horizon + 1):
            R[t] = cum
            if t == horizon:
                break
            NS = [0, 0, 0, 0]
            touch = 0
            for h in range(4):
                src = S[h]
                if not src:
                    continue
                single = src & ~wind
                gust = src & wind
                back = (h + 2) % 4
                for d in range(4):
                    if d == back:
                        continue
                    if single:
                        land = shift(single, d) & movable
                        if land:
                            NS[d] |= land
                            touch |= land
                    if gust:
                        mid = shift(gust, d) & movable
                        if mid:
                            l2 = shift(mid, d) & movable
                            if l2:
                                NS[d] |= l2
                                # a middle cell counts only when the second step is possible
                                touch |= l2 | (shift(l2, d ^ 2) & mid)
            cum |= touch
            S = NS
        return R

    @staticmethod
    def first_time(R, bits):
        """Earliest t with R[t] & bits, or INF."""
        if not bits or not (R[-1] & bits):
            return INF
        lo, hi = 0, len(R) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if R[mid] & bits:
                hi = mid
            else:
                lo = mid + 1
        return lo

    def score_of(self, terr, base):
        face = popcount(terr) + 2 * popcount(terr & self.keys)
        y = terr & ~base
        edges = 0
        for d in range(4):
            edges += popcount(y & ~self.shift(terr, d ^ 2))
        return face - edges // 3

    def enclosed(self, blockers):
        free = self.ALL & ~blockers
        out = self.border & free
        shift = self.shift
        n = self.n
        nf, nl, A = self.not_first, self.not_last, self.ALL
        while True:
            grown = (out | (out >> n) | ((out << n) & A) | ((out & nl) << 1)
                     | ((out & nf) >> 1)) & free
            if grown == out:
                break
            out = grown
        return A & ~out

    def gain(self, trail):
        g = self.gain_cache.get(trail)
        if g is not None:
            return g
        H, E = self.H, self.E
        inside = self.enclosed(H | trail)
        got = (trail | inside) & ~H & self.capturable
        H2 = H | got
        E2 = E & ~got
        delta = (self.score_of(H2, self.my_base) - self.my_score) + \
                (self.en_score - self.score_of(E2, self.en_base))
        delta -= RETAIN_PENALTY * (self.exposure(H2, E2) - self.base_exposure)
        self.gain_cache[trail] = delta
        return delta

    def exposure(self, H, E):
        """Value of my territory sitting in pockets the enemy can seal with short lines."""
        wall = E
        for _ in range(POCKET_REACH):
            wall |= (self.shift(wall, 0) | self.shift(wall, 1) |
                     self.shift(wall, 2) | self.shift(wall, 3))
        pocket = self.enclosed(wall & ~H | E) & H & ~self.my_base
        return popcount(pocket) + 2 * popcount(pocket & self.keys)

    # ------------------------------------------------------------ state
    def parse(self, rows, ch):
        s = "".join(rows)[::-1]
        return int(s.translate(self.tables[ch]), 2) if ch in s else 0

    def home_distance(self, H):
        """D[k]: actions needed from position k to touch my territory (ignoring trail)."""
        N = self.N
        D = [INF] * N
        trans = self.trans
        q = deque()
        hb = H
        for k in range(N):
            if (hb >> k) & 1:
                D[k] = 0
                continue
            base = k * 4
            for d in range(4):
                t = trans[base + d]
                if t is None:
                    continue
                if any((hb >> c) & 1 for c in t[0]):
                    D[k] = 1
                    q.append(k)
                    break
        rev = self.rev
        while q:
            k = q.popleft()
            nd = D[k] + 1
            for src, _ in rev[k]:
                if D[src] > nd:
                    D[src] = nd
                    q.append(src)
        return D

    # ------------------------------------------------------------ simulation
    def run(self, pos, heading, trail, actions, t0=0):
        """Simulate my actions. Returns (status, pos, heading, trail, t, lb_ok).
        status: 'closed', 'open', 'dead'."""
        trans = self.trans
        H = self.H
        t = t0
        for d in actions:
            if d == heading ^ 2:
                return "dead", pos, heading, trail, t
            tr = trans[pos * 4 + d]
            if tr is None:
                return "dead", pos, heading, trail, t
            t += 1
            heading = d
            for c in tr[0]:
                b = 1 << c
                if trail & b:
                    return "dead", pos, heading, trail, t
                if H & b:
                    if trail:
                        return "closed", c, heading, trail, t
                else:
                    trail |= b
            pos = tr[1]
        return "open", pos, heading, trail, t

    def greedy_return(self, pos, heading, trail, t, limit=60):
        """Walk down the home-distance field avoiding my trail."""
        trans = self.trans
        D = self.D
        H = self.H
        acts = []
        for _ in range(limit):
            best = None
            for d in (heading, (heading + 1) % 4, (heading + 3) % 4):
                tr = trans[pos * 4 + d]
                if tr is None:
                    continue
                bad = False
                home = False
                for c in tr[0]:
                    b = 1 << c
                    if trail & b:
                        bad = True
                        break
                    if H & b:
                        home = True
                        break
                if bad:
                    continue
                cost = 0 if home else D[tr[1]]
                key = (cost, d != heading)
                if best is None or key < best[0]:
                    best = (key, d)
            if best is None:
                return None
            d = best[1]
            acts.append(d)
            status, pos, heading, trail, t = self.run(pos, heading, trail, (d,), t)
            if status == "closed":
                return acts, trail, t
            if status == "dead":
                return None
        return None

    # ------------------------------------------------------------ evaluation
    def evaluate(self, actions):
        """Exact-ish evaluation of a full route from the current state."""
        status, pos, heading, trail, t = self.run(self.pos, self.heading, self.T, actions)
        if status == "dead":
            return None
        full = list(actions)
        if status == "open":
            if t >= self.remaining:
                return None
            ret = self.greedy_return(pos, heading, trail, t)
            if ret is None:
                return None
            acts, trail, t = ret
            full.extend(acts)
        if t > self.remaining:
            return None
        hit = self.first_time(self.R, trail)
        slack = hit - t
        delta = self.gain(trail)
        return (full, t, delta, slack)

    def value(self, cand):
        full, t, delta, slack = cand
        safe = slack > MARGIN
        rate = delta / (t + 1.0)
        return (safe, rate if safe else slack, -t)

    # ------------------------------------------------------------ candidate generation
    def leg_routes(self, deadline, coarse):
        """Structured 1-2 leg excursions from the current position."""
        lengths = (1, 2, 3, 5, 8, 12, 17) if coarse else (1, 2, 3, 4, 5, 6, 7, 9, 11, 14, 18, 23)
        h = self.heading
        out = []
        for d1 in (h, (h + 1) % 4, (h + 3) % 4):
            for L1 in lengths:
                out.append([d1] * L1)
                for d2 in ((d1 + 1) % 4, (d1 + 3) % 4):
                    for L2 in lengths:
                        out.append([d1] * L1 + [d2] * L2)
                        if L2 in (2, 5, 9, 14):
                            for d3 in ((d2 + 1) % 4, (d2 + 3) % 4):
                                for L3 in (2, 5, 9, 14):
                                    out.append([d1] * L1 + [d2] * L2 + [d3] * L3)
        return out

    def exit_routes(self, deadline):
        """From inside my territory: paths to the frontier, then 1-2 leg excursions."""
        n = self.n
        H = self.H
        trans = self.trans
        start = self.pos
        # BFS inside territory with parent pointers (positions only in H)
        prev = {start: None}
        q = deque([(start, self.heading, 0)])
        exits = []
        while q:
            k, h, t = q.popleft()
            if t > 18:
                continue
            for d in (h, (h + 1) % 4, (h + 3) % 4):
                tr = trans[k * 4 + d]
                if tr is None:
                    continue
                leaves = any(not ((H >> c) & 1) for c in tr[0])
                if leaves:
                    exits.append((t, k, d))
                    continue
                nk = tr[1]
                if nk not in prev:
                    prev[nk] = (k, d)
                    q.append((nk, d, t + 1))
        # path to each exit
        routes = []
        seen = set()
        exits.sort()
        self.exit_points = []
        lengths = (1, 2, 3, 5, 8, 12, 17)
        for t, k, d in exits[:40]:
            if (k, d) in seen:
                continue
            seen.add((k, d))
            path = []
            cur = k
            while prev[cur] is not None:
                pk, pd = prev[cur]
                path.append(pd)
                cur = pk
            path.reverse()
            self.exit_points.append((path, k, d))
            for L1 in lengths:
                routes.append(path + [d] * L1)
                for d2 in ((d + 1) % 4, (d + 3) % 4):
                    for L2 in lengths:
                        routes.append(path + [d] * L1 + [d2] * L2)
        return routes

    def contour_routes(self, starts):
        """Follow the iso-distance line D == k around my territory (left/right hand)."""
        trans, D, H = self.trans, self.D, self.H
        routes = []
        checkpoints = (4, 7, 10, 14, 19, 25, 32, 40)
        for prefix, pos0, head0, trail0 in starts:
            here = D[pos0] if not (H >> pos0) & 1 else 0
            ks = sorted({k for k in (here - 1, here, here + 1, 2, 3, 4, 6) if k >= 1})
            for k in ks:
                for hand in (1, 3):           # 1: prefer right turns, 3: prefer left turns
                    pos, head, trail = pos0, head0, trail0
                    acts = list(prefix)
                    steps = 0
                    for _ in range(48):
                        order = (head, (head + hand) % 4, (head + 4 - hand) % 4) \
                            if D[pos] < k else ((head + 4 - hand) % 4, head, (head + hand) % 4)
                        pick = None
                        for d in order:
                            tr = trans[pos * 4 + d]
                            if tr is None:
                                continue
                            if any((trail >> c) & 1 or (H >> c) & 1 for c in tr[0]):
                                continue
                            dl = D[tr[1]]
                            if D[pos] < k:
                                if dl >= D[pos] or dl >= k:
                                    pick = (d, tr)
                                    break
                            elif dl == k:
                                pick = (d, tr)
                                break
                        if pick is None:
                            for d in order:
                                tr = trans[pos * 4 + d]
                                if tr is not None and not any(
                                        (trail >> c) & 1 or (H >> c) & 1 for c in tr[0]):
                                    pick = (d, tr)
                                    break
                        if pick is None:
                            break
                        d, tr = pick
                        for c in tr[0]:
                            trail |= 1 << c
                        acts.append(d)
                        pos, head = tr[1], d
                        steps += 1
                        if steps in checkpoints:
                            routes.append(list(acts))
        return routes

    def mutate(self, actions, rng):
        if not actions:
            return actions
        # compress into legs
        legs = []
        for d in actions:
            if legs and legs[-1][0] == d:
                legs[-1][1] += 1
            else:
                legs.append([d, 1])
        i = rng.randrange(len(legs))
        legs[i][1] = max(1, legs[i][1] + rng.choice((-3, -2, -1, 1, 2, 3)))
        if rng.random() < 0.3 and len(legs) >= 1:
            cut = rng.randrange(1, len(legs) + 1)
            legs = legs[:cut]
        out = []
        for d, L in legs:
            out.extend([d] * L)
        return out

    # ------------------------------------------------------------ attack
    def attack_worth(self):
        """Attack when the enemy is ahead (or level), or when its open trail is valuable."""
        lead = self.en_score - self.my_score
        return lead >= -ATTACK_TIE or self.enemy_stake() >= ATTACK_STAKE

    def attack(self):
        """Guaranteed kill: reach an enemy trail cell before the enemy can close."""
        TE = self.TE
        self.atk_dbg = None
        if not TE or not self.enemy_alive:
            return None
        epos = self.enemy_pos
        # Enemy return time: it cannot cross its own trail.
        movable = self.passable & ~(TE & ~(1 << epos))
        Rh = self.reach(1 << epos, 0, movable, 60)
        h = self.first_time(Rh, self.E)
        if h >= INF:
            h = 61
        mine_dbg = self.reach(1 << self.pos, 0, self.passable & ~self.T, 60)
        self.atk_dbg = (popcount(TE), h, self.first_time(mine_dbg, TE))
        self.enemy_home_time = h
        # Quick bitboard feasibility: my reach ignoring heading.
        mine = self.reach(1 << self.pos, 0, self.passable & ~self.T, min(h, 60))
        if not (mine[min(h, 60)] & TE):
            return None
        # Python BFS with parents (heading-constrained) to find concrete path.
        trans = self.trans
        H = self.H
        T0 = self.T
        start = (self.pos, self.heading)
        parent = {start: None}
        q = deque([(self.pos, self.heading, 0)])
        best = None
        while q:
            k, hd, t = q.popleft()
            if t + 1 > h:
                break
            for d in (hd, (hd + 1) % 4, (hd + 3) % 4):
                tr = trans[k * 4 + d]
                if tr is None:
                    continue
                ok = True
                hit = None
                for i, c in enumerate(tr[0]):
                    b = 1 << c
                    if T0 & b:
                        ok = False
                        break
                    if TE & b:
                        hit = (i, c)
                        break
                if not ok:
                    continue
                state = (tr[1], d)
                if hit is not None:
                    # touch at substep 0 on the closing turn still wins (sweep before close)
                    if t + 1 < h or (t + 1 == h and hit[0] == 0):
                        node = (k, hd)
                        if self._attack_safe(parent, node, d, t + 1, hit[1]):
                            best = (t + 1, parent, node, d)
                            break
                    continue
                if state not in parent:
                    parent[state] = ((k, hd), d)
                    q.append((tr[1], d, t + 1))
            if best:
                break
        if not best:
            return None
        tk, parent, node, last = best
        first = last
        while parent[node] is not None:
            node, first = parent[node]
        self.stats["attack"] += 1
        return first, tk

    def _attack_safe(self, parent, node, last, tk, target):
        """Every trail cell I own during the chase must be untouchable before tk."""
        acts = [last]
        cur = node
        while parent[cur] is not None:
            cur, d = parent[cur]
            acts.append(d)
        acts.reverse()
        trans = self.trans
        H = self.H
        pos, trail = self.pos, self.T
        for d in acts:
            tr = trans[pos * 4 + d]
            for c in tr[0]:
                b = 1 << c
                if c == target:
                    break
                if not (H & b):
                    trail |= b
            pos = tr[1]
        # enemy must not touch my trail before the kill lands...
        if self.first_time(self.R, trail) < tk:
            return False
        # ...and after it is cut it re-enters at spawn: the trail must survive that counterattack
        return RESTART + self.first_time(self.R0, trail) >= RESP_CLEARANCE

    # ------------------------------------------------------------ enclosure planning
    def leg(self, src, started, T, goal, to_home=False, root_back=None):
        """Shortest trail-safe move sequence from cell `src`.

        started=False: still inside home, so moves that stay in home lay no trail.
        goal: bitmask of target cells (ignored when to_home).
        to_home: finish on the first move that touches home while trailing (closing move).
        root_back: direction the beam may not take first (it cannot reverse).
        Returns (actions, end_cell, trail_mask) or None.
        """
        H, trans = self.H, self.trans
        root = (src, started)
        par = {root: None}
        dq = deque([root])
        end = None
        while dq and end is None:
            cur = dq.popleft()
            k, st = cur
            for d in range(4):
                if root_back is not None and cur == root and d == root_back:
                    continue
                tr = trans[k * 4 + d]
                if tr is None:
                    continue
                touched, land = tr
                nin = 0
                bad = False
                for c in touched:
                    if (H >> c) & 1:
                        nin += 1
                    elif (T >> c) & 1:
                        bad = True
                        break
                if bad:
                    continue
                if not st:
                    if nin == len(touched):
                        nxt = (land, False)
                    elif nin == 0:
                        nxt = (land, True)
                    else:
                        continue
                    if nxt in par:
                        continue
                    par[nxt] = (cur, d)
                    dq.append(nxt)
                else:
                    if to_home:
                        if nin:
                            end = ("home", cur, d)
                            break
                    elif nin:
                        continue
                    nxt = (land, True)
                    if nxt in par:
                        continue
                    par[nxt] = (cur, d)
                    if not to_home and (goal >> land) & 1:
                        end = ("goal", nxt, None)
                        break
                    dq.append(nxt)
        if end is None:
            return None
        kind, state, last = end
        acts = []
        s_ = state
        while par[s_] is not None:
            prev, d = par[s_]
            acts.append(d)
            s_ = prev
        acts.reverse()
        if last is not None:
            acts.append(last)
        mask, cur = 0, src
        for d in acts:
            tr = trans[cur * 4 + d]
            for c in tr[0]:
                if not (H >> c) & 1:
                    mask |= 1 << c
            cur = tr[1]
        return acts, cur, mask

    def lasso_candidates(self, deadline):
        """U-shaped loops: leave home, sweep a far U-shaped side, return to home.

        The enclosed area is whatever lies between the far side and home, so the
        candidates are only waypoints; their value comes from the exact gain evaluator.
        """
        if self.T or not self.H:
            return []
        n, H, E = self.n, self.H, self.E
        bases_by_dir = [[], [], [], []]
        for k in range(self.N):
            if not (H >> k) & 1:
                continue
            x, y = k % n, k // n
            for u in range(4):
                nx, ny = x + DX[u], y + DY[u]
                if 0 <= nx < n and 0 <= ny < n:
                    nk = ny * n + nx
                    if not (H >> nk) & 1 and (self.passable >> nk) & 1:
                        bases_by_dir[u].append((x, y))
        out = []
        for u in range(4):
            cand = bases_by_dir[u]
            if not cand:
                continue
            picks = [cand[len(cand) // 4], cand[(3 * len(cand)) // 4]]
            px, py = (1, 0) if u in (0, 2) else (0, 1)
            for bx, by in picks:
                for D, W in ((6, 4), (10, 6)):
                    fx, fy = bx + DX[u] * D, by + DY[u] * D
                    c0 = (fx - px * W, fy - py * W)
                    c1 = (fx + px * W, fy + py * W)
                    ok = True
                    ks = []
                    for x, y in (c0, c1):
                        if not (0 <= x < n and 0 <= y < n):
                            ok = False
                            break
                        k = y * n + x
                        if not (self.passable >> k) & 1 or (H >> k) & 1 or (E >> k) & 1 \
                                or (self.bases >> k) & 1:
                            ok = False
                            break
                        ks.append(k)
                    if not ok:
                        continue
                    if perf_counter() > deadline:
                        return out
                    A = self.leg(self.pos, False, 0, 1 << ks[0],
                                 root_back=(self.heading + 2) % 4)
                    if A is None:
                        continue
                    acts_a, cell_a, mask_a = A
                    B = self.leg(ks[0], True, mask_a, 1 << ks[1])
                    if B is None:
                        continue
                    acts_b, cell_b, mask_b = B
                    C = self.leg(ks[1], True, mask_a | mask_b, 0, to_home=True)
                    if C is None:
                        continue
                    out.append(acts_a + acts_b + C[0])
        return out

    # ------------------------------------------------------------ pressure
    def enemy_stake(self):
        """Score swing if the enemy closed its current trail right now."""
        TE, E = self.TE, self.E
        inside = self.enclosed(E | TE)
        got = (TE | inside) & ~E & self.passable & ~self.bases
        lost = got & self.H
        return (popcount(got) + 2 * popcount(got & self.keys)
                + popcount(lost) + 2 * popcount(lost & self.keys))

    def harass(self):
        """Approach the enemy trail while always keeping a safe way home."""
        dbg = getattr(self, "atk_dbg", None)
        if not dbg or not self.enemy_alive:
            return None
        _, h, touch = dbg
        if touch >= INF or touch - h > HARASS_GAP:
            return None
        stake = self.enemy_stake()
        if stake < HARASS_MIN:
            return None
        TE = self.TE
        best = None
        for d in (self.heading, (self.heading + 1) % 4, (self.heading + 3) % 4):
            tr = self.trans[self.pos * 4 + d]
            if tr is None:
                continue
            status, pos, heading, trail, t = self.run(self.pos, self.heading, self.T, (d,))
            if status == "dead":
                continue
            if trail:
                cand = self.evaluate([d])
                if cand is None or cand[3] <= MARGIN:
                    continue
            movable = self.passable & ~trail
            R = self.reach(1 << pos, 1, movable, 60)
            td = self.first_time(R, TE)
            key = (td, 0 if not trail else 1)
            if best is None or key < best[0]:
                best = (key, d)
        if best is None or best[0][0] >= touch + 1:
            return None
        self.stats["harass"] = self.stats.get("harass", 0) + 1
        return best[1]

    # ------------------------------------------------------------ tactics
    def tactical(self, game, preferred, ranked):
        """One-ply exact check against every enemy reply. Returns a safe direction."""
        if game is None:
            return preferred
        seat = self.seat
        replies = [None]
        eb = game.beams[self.rival]
        if eb.alive:
            od = "UDLR"
            rev = {"U": "D", "D": "U", "L": "R", "R": "L"}
            replies = [c for c in "URDL" if c != rev[eb.dir]]
        verdict = {}
        for d in ranked:
            ch = DIR_CHARS[d]
            worst = None
            for r in replies:
                sim = game.copy()
                cmds = [None, None]
                cmds[seat] = ch
                cmds[self.rival] = r
                sim.step(cmds)
                alive = sim.beams[seat].alive
                killed = eb.alive and not sim.beams[self.rival].alive
                outcome = (alive, killed)
                if worst is None or outcome < worst:
                    worst = outcome
                if not alive:
                    break
            verdict[d] = worst
            if d == preferred and worst[0]:
                return preferred
        safe = [d for d in ranked if verdict.get(d, (False,))[0]]
        if safe:
            if preferred not in safe:
                self.stats["veto"] += 1
            return safe[0]
        return preferred

    # ------------------------------------------------------------ main
    def act(self, state: TurnState) -> str:
        start = perf_counter()
        me = state.beams[self.seat]
        if not me.alive:
            self.plan = []
            return me.dir
        if not hasattr(self, "tables"):
            self.tables = {ch: str.maketrans({c: ("1" if c == ch else "0") for c in ".01"})
                           for ch in "01"}
        n = self.n
        self.turn = state.turn
        self.remaining = self.max_turns - state.turn + 1
        sc, rc = str(self.seat), str(self.rival)
        self.H = self.parse(state.owner, sc)
        self.E = self.parse(state.owner, rc)
        self.T = self.parse(state.contour, sc)
        self.TE = self.parse(state.contour, rc)
        self.my_base = self.base[self.seat]
        self.en_base = self.base[self.rival]
        self.pos = me.y * n + me.x
        self.heading = DIR_CHARS.index(me.dir)
        en = state.beams[self.rival]
        self.enemy_alive = en.alive
        self.enemy_pos = en.y * n + en.x
        key = (self.H, self.E)
        if key != self.cache_key:
            self.gain_cache = {}
            self.cache_key = key
            self.D = self.home_distance(self.H)
            self.my_score = self.score_of(self.H, self.my_base)
            self.en_score = self.score_of(self.E, self.en_base)
            self.base_exposure = self.exposure(self.H, self.E)
        # enemy threat field
        if en.alive:
            epos_bit = 1 << self.enemy_pos
            d0 = DIR_CHARS.index(en.dir) if en.dir in DIR_CHARS else None
            free = self.reach_dir([(epos_bit, d0)], 0, self.passable, REACH_HORIZON)
            if self.TE:
                blocked = self.reach_dir([(epos_bit, d0)], 0,
                                         self.passable & ~(self.TE & ~epos_bit), REACH_HORIZON)
                h = self.first_time(blocked, self.E)
                # until it closes, the enemy cannot cross its own trail
                self.R = [blocked[t] if t < h else free[t] for t in range(REACH_HORIZON + 1)]
            else:
                self.R = free
        else:
            r = max(1, getattr(en, "restart_in", RESTART))
            self.R = self.reach_dir([(1 << self.spawn[self.rival], None)], r,
                                    self.passable, REACH_HORIZON)
        # respawn threat measured from the moment the enemy re-enters at its spawn
        self.R0 = self.reach_dir([(1 << self.spawn[self.rival], None)], 0, self.passable, 40)

        game = getattr(state, "game", None)

        # 1) guaranteed kill
        atk = self.attack()
        if atk is not None and self.attack_worth():
            d = atk[0]
            self.plan = []
            ranked = [d] + [x for x in (self.heading, (self.heading + 1) % 4,
                                        (self.heading + 3) % 4) if x != d]
            return DIR_CHARS[self.tactical(game, d, ranked)]

        # 2) pressure on a valuable open enemy trail
        hd = self.harass()
        if hd is not None:
            self.plan = []
            ranked = [hd] + [x for x in (self.heading, (self.heading + 1) % 4,
                                         (self.heading + 3) % 4) if x != hd]
            return DIR_CHARS[self.tactical(game, hd, ranked)]

        # 3) route search
        deadline = start + SEARCH_BUDGET
        best = None
        best_val = None
        by_first = {}

        def consider(actions):
            nonlocal best, best_val
            cand = self.evaluate(actions)
            if cand is None:
                return None
            v = self.value(cand)
            f = cand[0][0] if cand[0] else None
            if f is not None and (f not in by_first or v > by_first[f]):
                by_first[f] = v
            if best_val is None or v > best_val:
                best, best_val = cand, v
            return v

        # current plan (with commitment bonus)
        plan_val = None
        if self.plan and self.plan_pos == (self.pos, self.heading):
            plan_val = consider(self.plan)
            if plan_val is not None and plan_val[0]:
                plan_val = (True, plan_val[1] * SWITCH_GAIN, plan_val[2])
                best_val = plan_val
        # return now
        for d in (self.heading, (self.heading + 1) % 4, (self.heading + 3) % 4):
            consider([d])

        in_home = not self.T and (self.H >> self.pos) & 1
        if in_home:
            pool = self.exit_routes(deadline)
            starts = []
            for path, k, d in self.exit_points[:12]:
                status, p2, h2, tr2, _ = self.run(self.pos, self.heading, self.T, path + [d])
                if status == "open":
                    starts.append((path + [d], p2, h2, tr2))
        else:
            pool = self.leg_routes(deadline, coarse=False)
            starts = [([], self.pos, self.heading, self.T)]
        contour = self.contour_routes(starts)
        self.contour_count = len(contour)
        for r in contour:
            consider(r)
        if in_home:
            for acts in self.lasso_candidates(start + 0.045):
                consider(acts)
        import random
        rng = random.Random(self.turn * 7919 + self.seat)
        rng.shuffle(pool)
        # prioritise shorter candidates first to fill the safe set quickly
        pool.sort(key=len)
        i = 0
        while i < len(pool) and perf_counter() < deadline:
            consider(pool[i])
            i += 1
        # local refinement
        while best is not None and perf_counter() < deadline:
            consider(self.mutate(best[0], rng))

        self.debug = (f"in_home={bool(in_home)} pool={len(pool)} evald={i} "
                      f"best={None if best is None else (len(best[0]), best[1], best[2], best[3])} val={best_val}")
        if best is None:
            # nothing simulates without dying: keep heading, rely on tactics
            choice = self.heading
            self.plan = []
        else:
            choice = best[0][0]
            self.plan = best[0][1:]
            if not best_val[0]:
                self.stats["emergency"] += 1
        # remember expected state after the move
        tr = self.trans[self.pos * 4 + choice]
        self.plan_pos = (tr[1], choice) if tr else None
        ranked = sorted(by_first, key=lambda f: by_first[f], reverse=True)
        if choice not in ranked:
            ranked.insert(0, choice)
        for d in (self.heading, (self.heading + 1) % 4, (self.heading + 3) % 4):
            if d not in ranked:
                ranked.append(d)
        final = self.tactical(game, choice, ranked)
        if final != choice:
            self.plan = []
        return DIR_CHARS[final]
