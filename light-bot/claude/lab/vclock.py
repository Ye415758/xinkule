"""虚拟时钟：把策略内部的 perf_counter 换成"按调用次数计时"的确定性时钟。

动机：对手（以及旧版候选）用墙钟预算搜索，结果依赖机器负载，并行跑局时会被拖慢而变弱，
导致同一对局两次结果不同。虚拟时钟让"预算"变成"可做的检查次数"，与机器速度无关，
于是同一输入必得同一结果，可以并行、可以缓存、可以做成对比较。

校准：tick = 真实时钟下每次 perf_counter 调用对应的平均耗时（见 calibrate()）。
正式的耗时与超时风险仍然只能在真实时钟下测（见 stage prod）。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "work" / "s60", ROOT / "work"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

DEFAULT_TICK = 0.00035  # 秒/次；由 calibrate() 在 Combined 对局中测得后写入（见 lab/CLOCK.txt）


class VClock:
    __slots__ = ("t", "tick", "calls")

    def __init__(self, tick):
        self.t = 0.0
        self.tick = tick
        self.calls = 0

    def __call__(self):
        self.t += self.tick
        self.calls += 1
        return self.t


def _patch_class(cls, clock, arena_globals):
    seen = set()
    for klass in cls.__mro__:
        for attr in vars(klass).values():
            fn = getattr(attr, "__func__", attr)
            g = getattr(fn, "__globals__", None)
            if g is None or id(g) in seen or g is arena_globals:
                continue
            seen.add(id(g))
            for name in ("perf_counter", "monotonic"):
                if name in g:
                    g[name] = clock
    return len(seen)


def install(tick=None):
    """让 head_to_head.run_match 加载的所有策略使用各自独立的虚拟时钟。"""
    import arena
    import head_to_head

    tick = DEFAULT_TICK if tick is None else tick
    original = arena.load_strategy
    arena_globals = vars(arena)

    def load(name):
        cls = original(name)
        if name in ("sample", "greedy", "hunter"):
            return cls
        _patch_class(cls, VClock(tick), arena_globals)
        return cls

    head_to_head.load_strategy = load
    return tick


def install_ticks(ticks):
    """按策略文件名（stem）选择 tick；未登记者用 ticks["default"]。"""
    import arena
    import head_to_head

    original = arena.load_strategy
    arena_globals = vars(arena)
    default = ticks.get("default", DEFAULT_TICK)

    def load(name):
        cls = original(name)
        if name in ("sample", "greedy", "hunter"):
            return cls
        stem = Path(name).stem if name not in ("boxer", "pressure-rival", "forcing-rival", "former") else name
        if stem in ticks.get("_candidates", ()):
            # 候选：保持真实时钟，仅关闭"确定性模式守卫"，预算由 CLAUDE_OPS_LIMIT 决定，结果与机器负载无关。
            for klass in cls.__mro__:
                for attr in vars(klass).values():
                    g = getattr(getattr(attr, "__func__", attr), "__globals__", None)
                    if g is not None and g is not arena_globals and "GUARD_BUDGET" in g:
                        g["GUARD_BUDGET"] = 1e9
            return cls
        _patch_class(cls, VClock(ticks.get(stem, default)), arena_globals)
        return cls

    head_to_head.load_strategy = load

