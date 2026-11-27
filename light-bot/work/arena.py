"""In-process check of strategies against the supplied engine fragments."""
import argparse
import json
import random
import re
import sys
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import quantiles
from time import perf_counter
from types import ModuleType, SimpleNamespace
from typing import NamedTuple


sys.modules.setdefault("arena", sys.modules[__name__])

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
DIRECTIONS = tuple("ULDR")
DX = (0, -1, 0, 1)
DY = (-1, 0, 1, 0)
Point = NamedTuple("Point", [("x", int), ("y", int)])


class GameMap:
    size = 41
    stage = "prelim"

    def __init__(self, seed, size=None):
        rng = random.Random(seed)
        self.id = f"arena-{seed}"
        x, y = ((10, 10), (7, 18), (17, 7), (6, 6), (33, 10))[seed % 5]
        if size is not None:
            if not 21 <= size <= 100:
                raise ValueError("generated board size must be between 21 and 100")
            self.size = size
            x, y = rng.randrange(4, size - 4), rng.randrange(4, size // 2 - 4)
            self.id += f"-{size}"
        self.calib = (Point(x, y), Point(self.size - 1 - x, self.size - 1 - y))
        self.base = [-1] * (self.size ** 2)
        self.tiles = ["."] * len(self.base)
        for seat, (x, y) in enumerate(self.calib):
            for cy in range(y - 1, y + 2):
                for cx in range(x - 1, x + 2):
                    self.base[cy * self.size + cx] = seat

        density = (0.01, 0.08, 0.15, 0, 0.12)[seed % 5]
        feature_density = (0.12, 0.20, 0.07, 0.35, 0.16)[seed % 5]
        for k in range((len(self.tiles) + 1) // 2 if size is not None else len(self.tiles) // 2 + 1):
            opposite = len(self.tiles) - 1 - k
            x, y = k % self.size, k // self.size
            if self.base[k] != -1:
                continue
            if rng.random() < feature_density:
                self.tiles[k] = self.tiles[opposite] = "*"
            if min(max(abs(x - cx), abs(y - cy)) for cx, cy in self.calib) <= 4:
                continue
            previous = self.tiles[k]
            if rng.random() < density:
                self.tiles[k] = self.tiles[opposite] = "#"
                if size is None and len(self.distances(self.calib[0])) != len(self.tiles) - self.tiles.count("#"):
                    self.tiles[k] = self.tiles[opposite] = previous

        if size is not None:
            connected = self.distances(self.calib[0])
            # Keep the workshop component and restore any disconnected pockets.
            # Fall back to a connected open board if rotational symmetry or the
            # second workshop would be lost.
            if len(connected) != len(self.tiles) - self.tiles.count("#"):
                for k, tile in enumerate(self.tiles):
                    if tile != "#" and (k % self.size, k // self.size) not in connected:
                        self.tiles[k] = "#"
                if self.calib[1] not in connected or self.tiles != self.tiles[::-1]:
                    self.tiles = ["." if tile == "#" else tile for tile in self.tiles]
        distances_a, distances_b = (self.distances(point) for point in self.calib)
        equal = sorted((cost, point) for point, cost in distances_a.items()
                       if distances_b[point] == cost)
        minimum = equal[0][0]
        markers = [point for cost, point in equal if cost <= minimum + 2
                   and min(max(abs(point.x - cx), abs(point.y - cy))
                           for cx, cy in self.calib) > 4]
        if len(markers) < 3:
            if size is None:
                raise ValueError("insufficient wind markers")
            self.__init__(rng.getrandbits(64), size)
            self.id = f"arena-{seed}-{size}"
            return
        rng.shuffle(markers)
        self.boost_zones = []
        self.boost = set()
        for marker in markers[:3]:
            radius = rng.choice((1, 2, 3))
            cells = tuple(point for point in distances_a
                          if abs(marker.x - point.x) + abs(marker.y - point.y) <= radius)
            self.boost_zones.append(SimpleNamespace(marker=marker, cells=cells))
            self.boost.update(cells)
        self.terrain = tuple("".join(self.tiles[start:start + self.size])
                             for start in range(0, len(self.tiles), self.size))

    def distances(self, start):
        distances = {start: 0}
        queue = deque([start])
        while queue:
            x, y = queue.popleft()
            cost = distances[Point(x, y)] + 1
            for dx, dy in zip(DX, DY):
                nx, ny = x + dx, y + dy
                if not (0 <= nx < self.size and 0 <= ny < self.size):
                    continue
                target = Point(nx, ny)
                if target not in distances and self.tiles[ny * self.size + nx] != "#":
                    distances[target] = cost
                    queue.append(target)
        return distances

    def move_steps(self, x, y):
        return 1 + int((x, y) in self.boost)


def compare_metrics(metrics):
    for key in ("score", "lead_turns", "time_us"):
        a, b = metrics[key]
        if a != b:
            return int(b < a if key == "time_us" else b > a), key
    return None, None


def load_engine():
    rules = ModuleType("engine.rules")
    rules.DIRS = DIRECTIONS
    rules.DX = dict(zip(DIRECTIONS, DX))
    rules.DY = dict(zip(DIRECTIONS, DY))
    rules.OPP = dict(zip(DIRECTIONS, "DRUL"))
    rules.PARAMS = {"max_turns": 600, "key_value": 3, "restart": 5}
    rules.RULESET = "prelim"
    rules.compare_metrics = compare_metrics

    maps = ModuleType("engine.maps")
    maps.GameMap = GameMap
    sdk = ModuleType("sdk")
    sdk.InitState = sdk.TurnState = SimpleNamespace
    sdk.Point = Point
    sdk.GameMap = GameMap
    engine = ModuleType("engine")
    engine.__path__ = []
    sys.modules.update({"engine": engine, "engine.maps": maps, "engine.rules": rules, "sdk": sdk})

    blocks = re.findall(r"```python\n(.*?)```", (ROOT / "赛题补充材料.md").read_text(encoding="utf-8"), re.S)
    engine_ns = {"__package__": "engine"}
    exec("\n\n".join(blocks[1:]), engine_ns)
    sample_ns = {}
    exec(blocks[0], sample_ns)
    return engine_ns["Game"], sample_ns["Strategy"]


Game, Sample = load_engine()


def board_rows(values, n):
    chars = {-1: ".", 0: "0", 1: "1"}
    encoded = "".join(chars[i] for i in values)
    return tuple(encoded[i:i + n] for i in range(0, len(encoded), n))


def turn_state(game, seat, score):
    beams = tuple(SimpleNamespace(**b.to_dict(i)) for i, b in enumerate(game.beams))
    n = game.map.size
    return SimpleNamespace(game=game, seat=seat, me=beams[seat], enemy=beams[1 - seat],
                           map=game.map, owner=board_rows(game.owner, n),
                           contour=board_rows(game.trail, n), score=score, beams=beams,
                           turn=game.turn + 1, lead_turns=tuple(game.lead_turns),
                           time_us=tuple(game.time_us), max_turns=game.max_turns)


def legal(heading):
    current = DIRECTIONS.index(heading)
    return heading, DIRECTIONS[(current + 1) % 4], DIRECTIONS[(current - 1) % 4]


class Greedy:
    """Looks for immediate closure, taking larger exploratory loops every other excursion."""
    hunting = False

    def __init__(self, init):
        self.seat = init.seat

    def act(self, state):
        game = state.game
        s = self.seat
        me, enemy = game.beams[s], game.beams[1 - s]
        if not me.alive:
            return me.dir
        n = game.map.size
        trail = [k for k, side in enumerate(game.trail) if side == s]
        rival_trail = [(k % n, k // n) for k, side in enumerate(game.trail) if side == 1 - s]
        home = [(k % n, k // n) for k, side in enumerate(game.owner) if side == s]
        target_length = 6 + 5 * ((game.turn // 45) % 2)
        hunt = (self.hunting and rival_trail and
                min(abs(me.x - x) + abs(me.y - y) for x, y in rival_trail) <= 13
                and (not trail or len(trail) < 8))
        me_k = game.idx(me.x, me.y)
        near_home = min(abs(me.x - x) + abs(me.y - y) for x, y in home)
        best = None
        choice = me.dir
        for order, cmd in enumerate(legal(me.dir)):
            sim = game.copy()
            cmds = [enemy.dir, enemy.dir]
            cmds[s] = cmd
            events = sim.step(cmds)
            result = sim.beams[s]
            cuts = enemy.alive and not sim.beams[1 - s].alive
            swing = (sim.score(s) - state.score[s]) - (sim.score(1 - s) - state.score[1 - s])
            reach_home = min(abs(result.x - x) + abs(result.y - y) for x, y in home)
            nxt = game.idx(result.x, result.y)
            if hunt:
                hunt_bias = -min(abs(result.x - x) + abs(result.y - y) for x, y in rival_trail)
            else:
                hunt_bias = -99
            if game.owner[me_k] == s:
                expansion = (2 * (game.owner[nxt] != s) +
                             (abs(me.x - 20) + abs(me.y - 20) -
                              abs(result.x - 20) - abs(result.y - 20)))
            elif len(trail) >= target_length or near_home > 6:
                expansion = -reach_home
            else:
                expansion = min(reach_home, 4)
            if any(e["t"] == "close" and e["s"] == s for e in events):
                expansion += 2
            rank = (result.alive, cuts, swing, hunt_bias, expansion, -order)
            if best is None or rank > best:
                best = rank
                choice = cmd
        return choice


class Hunter(Greedy):
    hunting = True


def load_strategy(name):
    if name == "sample":
        return Sample
    if name == "greedy":
        return Greedy
    if name == "hunter":
        return Hunter
    if name == "former":
        name = str(WORK / "previous_strategy.py")
    spec = spec_from_file_location("arena_bot", Path(name).absolute())
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Strategy


def run_match(job):
    candidate, opponent, seed, seat, turns = job
    board = GameMap(seed)
    game = Game(board, max_turns=turns)
    implementations = [load_strategy(opponent), load_strategy(opponent)]
    implementations[seat] = load_strategy(candidate)
    bots = [impl(SimpleNamespace(map=board, seat=i, max_turns=turns))
            for i, impl in enumerate(implementations)]
    elapsed_ms = []
    closes, falls = [0, 0], [0, 0]
    for _ in range(turns):
        score = tuple(game.score(i) for i in (0, 1))
        commands = []
        for i, bot in enumerate(bots):
            snapshot = game.copy()
            state = turn_state(snapshot, i, score)
            start = perf_counter()
            command = bot.act(state)
            if i == seat:
                elapsed_ms.append(1000 * (perf_counter() - start))
                assert snapshot.owner == game.owner and snapshot.trail == game.trail
                assert snapshot.turn == game.turn
                assert [b.to_dict(j) for j, b in enumerate(snapshot.beams)] == [
                    b.to_dict(j) for j, b in enumerate(game.beams)]
            if command not in DIRECTIONS:
                raise ValueError(f"invalid command {command!r} from seat {i} on turn {game.turn + 1}")
            commands.append(command)
        for event in game.step(commands):
            if event["t"] == "close":
                closes[event["s"]] += 1
            elif event["t"] == "down":
                falls[event["s"]] += 1
    return {"opponent": opponent, "seed": seed, "seat": seat, "winner": game.winner,
            "score": [game.score(i) for i in (0, 1)], "lead": game.lead_turns,
            "closes": closes, "falls": falls, "turns": game.turn,
            "p95_ms": round(quantiles(elapsed_ms, n=100)[94] if len(elapsed_ms) > 1
                            else elapsed_ms[0], 2),
            "max_ms": round(max(elapsed_ms), 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="?", default=str(ROOT / "output" / "strategy.py"))
    parser.add_argument("--opponents", nargs="+", default=["sample", "former", "greedy", "hunter"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    parser.add_argument("--seats", nargs="+", type=int, choices=(0, 1), default=[0, 1])
    parser.add_argument("--turns", type=int, default=600)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    jobs = [(args.candidate, opponent, seed, seat, args.turns)
            for opponent in args.opponents for seed in args.seeds for seat in args.seats]
    results = []

    def collect(rows):
        for row in rows:
            print(json.dumps(row), flush=True)
            results.append(row)

    if args.jobs == 1:
        collect(map(run_match, jobs))
    else:
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            collect(pool.map(run_match, jobs))
    wins = sum(row["winner"] == row["seat"] for row in results)
    ties = sum(row["winner"] is None for row in results)
    print(json.dumps({"wins": wins, "losses": len(results) - wins - ties, "ties": ties,
                      "max_ms": max(row["max_ms"] for row in results)}))


if __name__ == "__main__":
    main()
