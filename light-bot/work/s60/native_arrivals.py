"""Standalone source extension that changes only the arrival-search kernel."""
from ctypes import CDLL, POINTER, c_int, c_uint64
from os import environ
from sys import byteorder


_arrivals = CDLL(environ["LIGHT_BOT_ARRIVAL_LIBRARY"]).enemy_arrivals
_arrivals.argtypes = [c_int, POINTER(c_int), c_int, c_int, c_int, c_int,
                      POINTER(c_int), POINTER(c_uint64)]
_arrivals.restype = None


class Strategy(Strategy):
    def __init__(self, init):
        super().__init__(init)
        inputs = []
        for actions, moves in zip(self.actions, self.moves):
            for path, move in zip(actions, moves):
                inputs.extend((path[0] if path else -1, path[1] if len(path) > 1 else -1,
                               move[0] if move else -1))
        self.native_moves = (c_int * len(inputs))(*inputs)
        self.native_distances = (c_int * self.cells)()
        self.native_words = (self.cells + 63) // 64
        self.native_masks = (c_uint64 * (self.native_words * (THREAT_HORIZON + 1)))()

    def _enemy_arrivals(self, game, limit):
        enemy = game.beams[self.rival]
        if enemy.alive:
            offset = 0
            pos = game.idx(enemy.x, enemy.y)
            heading = DIRECTIONS.index(enemy.dir)
        else:
            offset = enemy.respawn
            pos = self.spawns[self.rival]
            heading = 0 if self.rival == 0 else 2
        stride = 8 * self.native_words
        _arrivals(self.cells, self.native_moves, pos, heading, offset, limit,
                  self.native_distances, self.native_masks)
        if byteorder == "little":
            raw = memoryview(self.native_masks).cast("B")
            masks = [int.from_bytes(raw[t * stride:(t + 1) * stride], "little") for t in range(limit + 1)]
        else:
            masks = [sum(self.native_masks[t * self.native_words + w] << (64 * w)
                         for w in range(self.native_words)) for t in range(limit + 1)]
        return masks, list(self.native_distances)
