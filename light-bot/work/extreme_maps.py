"""Symmetric 41x41 stress maps for movement and closure planning."""
from random import Random
from types import SimpleNamespace

from arena import GameMap, Point


EXTREME_PROFILES = ("wind-teeth", "broken-gates", "nested-chambers")


def extreme_map(seed, profile):
    rng = Random(seed)
    board = GameMap.__new__(GameMap)
    board.id = f"arena-{seed}-{profile}"
    n = board.size
    center = n // 2

    def mirror(x, y):
        return n - 1 - x, n - 1 - y

    def transform(x, y):
        if orientation & 1:
            x, y = y, x
        if orientation & 2:
            x = n - 1 - x
        return Point(x, y)

    orientation = rng.randrange(4)
    spawn = (8, center)
    board.calib = (transform(*spawn), transform(*mirror(*spawn)))
    board.base = [-1] * (n * n)
    board.tiles = ["."] * (n * n)
    walls = set()
    if profile == "wind-teeth":
        for x in (15, 18):
            walls.update((x, y) for y in range(4, 19) if y not in (8, 15))
        walls.update((x, 13) for x in range(23, 29) if x != 26)
    elif profile == "broken-gates":
        walls.update((20, y) for y in range(2, 39) if y not in (8, 19, 20, 21, 32))
        walls.update((14, y) for y in range(7, 29) if y not in (14, 20, 22))
    elif profile == "nested-chambers":
        walls.update((x, y) for x in range(14, 27) for y in range(10, 31)
                     if (x in (14, 26) or y in (10, 30))
                     and (x, y) not in ((14, 20), (26, 20), (17, 10), (23, 30)))
        walls.update((17, y) for y in range(12, 20) if y != 16)
    else:
        raise ValueError(f"Unknown stress profile {profile}")
    for x, y in walls | {mirror(*point) for point in walls}:
        point = transform(x, y)
        board.tiles[point.y * n + point.x] = "#"
    for seat, (x, y) in enumerate(board.calib):
        for cy in range(y - 1, y + 2):
            for cx in range(x - 1, x + 2):
                board.base[cy * n + cx] = seat
    for k in range(n * n // 2 + 1):
        opposite = n * n - 1 - k
        if board.tiles[k] == "." and board.base[k] == -1 and rng.random() < 0.16:
            board.tiles[k] = board.tiles[opposite] = "*"

    a, b = (board.distances(p) for p in board.calib)
    if len(a) != n * n - board.tiles.count("#"):
        raise ValueError(f"Disconnected stress map {profile}")
    equal = sorted((cost, point) for point, cost in a.items() if cost == b[point])
    minimum = equal[0][0]
    markers = [p for cost, p in equal if cost <= minimum + 2 and
               all(max(abs(p.x - x), abs(p.y - y)) > 4 for x, y in board.calib)]
    if len(markers) < 3:
        raise ValueError(f"Insufficient wind markers on {profile}")
    lengths = (9, 12, 15)
    board.boost_zones = []
    board.boost = set()
    for index, (marker, length) in enumerate(zip(markers, lengths)):
        # The encounter step depends on its source. Put wind beside walls,
        # at turns, and across narrow gaps, with sparse branches.
        x, y = marker
        dx, dy = (0, 1) if index < 2 and (index ^ (orientation & 1)) == 1 else (1, 0)
        proposed = {marker}
        for off in range(-length, length + 1):
            if profile == "wind-teeth" and off % 4 != 0:
                proposed.add(Point(x + dx * off, y + dy * off))
            elif profile != "wind-teeth":
                proposed.add(Point(x + dx * off, y + dy * off))
            if off % (3 if profile == "broken-gates" else 2) == 0:
                for side in (-1, 1):
                    proposed.add(Point(x + dx * off + dy * side, y + dy * off + dx * side))
        if profile == "nested-chambers":
            proposed.update(Point(x + u, y + v) for u in range(-6, 7) for v in range(-6, 7)
                            if abs(u) == 6 or abs(v) == 6)
        cells = tuple(sorted(proposed & a.keys()))
        board.boost_zones.append(SimpleNamespace(marker=marker, cells=cells))
        board.boost.update(cells)
    board.terrain = tuple("".join(board.tiles[i:i + n]) for i in range(0, n * n, n))
    return board
