"""对手池与地图采样。

设计原则：
- dev 池用于日常迭代；holdout 池是"从未参与迭代的对手"，只在发布门槛里用一次，防止对着对手池过拟合。
- 对手池按类型分组（lineage=同族近亲；bomber=大圈轰炸代理；ref=独立参考策略；arch=我们自写的异质原型），
  报告按组、按对手给出，不被"同族互打"的平均数掩盖。
- 每个对手 × 每个阶段使用独立的地图种子（由阶段名 + 对手名 + 序号哈希得到），地图多样性随对手数增长，
  且 confirm/holdout 的地图与 screen 完全不重叠（防止选择偏差）。
"""
import hashlib
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STRESS = ("wind-teeth", "broken-gates", "nested-chambers")

# (名称, 分组)。名称由 evaluate.resolve 解析：现役版本名 / 参考策略名 / 文件路径。
DEV = [
    ("Python-Directional-Combined", "lineage"),
    ("Python-Directional-Reply-Escape", "lineage"),
    ("Python-Diverse-Routes", "lineage"),
    ("Python-NoBait-CloseRace", "lineage"),
    ("Python-Bends-Retain", "lineage"),
    ("Python-Match214-Proxy", "bomber"),
    ("Python-Match214-Zone", "bomber"),
    ("boxer", "ref"),
    ("pressure-rival", "ref"),
    ("forcing-rival", "ref"),
    ("hunter", "ref"),
]
HOLDOUT = [
    ("Python-Bait-Frontier", "lineage"),
    ("Python-Wave", "lineage"),
    ("Python-Escape", "lineage"),
    ("Python-Fast", "lineage"),
    ("Python-S60", "ref"),
    ("Python-Retention", "lineage"),
    ("greedy", "ref"),
]
ARCHETYPES_DIR = Path(__file__).resolve().parent / "archetypes"
POOLS = {"dev": DEV, "holdout": HOLDOUT}

# 阶段：每个对手的地图数（native + stress），均双座位。
STAGES = {
    "smoke":   {"pool": "dev",     "native": 1, "stress": 0, "only": ["Python-Directional-Combined", "boxer"]},
    "screen":  {"pool": "dev",     "native": 2, "stress": 2},
    "confirm": {"pool": "dev",     "native": 3, "stress": 3},
    "holdout": {"pool": "holdout", "native": 3, "stress": 3},
}


def pool_entries(pool):
    entries = list(POOLS[pool])
    if ARCHETYPES_DIR.is_dir():
        group = "arch"
        for p in sorted(ARCHETYPES_DIR.glob("*.py")):
            if not p.name.startswith("_"):
                if pool == "dev" and p.stem in HOLDOUT_ARCH:
                    continue
                if pool == "holdout" and p.stem not in HOLDOUT_ARCH:
                    continue
                entries.append((str(p), group))
    return entries


# 哪些原型留给 holdout（其余进入 dev）。
HOLDOUT_ARCH = {"raider", "giantloop"}


def stage_maps(stage, opponent):
    """返回 [(seed, profile)]：该阶段该对手使用的地图。"""
    cfg = STAGES[stage]
    out = []
    for kind, count in (("native", cfg["native"]), ("stress", cfg["stress"])):
        for i in range(count):
            h = hashlib.sha256(f"{stage}|{opponent}|{kind}|{i}".encode()).digest()
            seed = int.from_bytes(h[:4], "big") % 2_000_000_000
            profile = "native" if kind == "native" else STRESS[i % 3]
            out.append((seed, profile))
    return out


def stage_games(stage):
    """展开为 [(opponent, group, seed, profile, seat)]。"""
    cfg = STAGES[stage]
    entries = pool_entries(cfg["pool"])
    if "only" in cfg:
        entries = [e for e in entries if e[0] in cfg["only"]]
    games = []
    for name, group in entries:
        for seed, profile in stage_maps(stage, name):
            for seat in (0, 1):
                games.append((name, group, seed, profile, seat))
    return games


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]
