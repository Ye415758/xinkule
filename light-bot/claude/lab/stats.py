"""统计与门槛：聚类自助法（同一对手×同一地图的两个座位为一个簇）、分组报告、晋级判定。

主指标 share = (我方分 - 对手分) / (我方分 + 对手分)，取值 [-1, 1]。
相比原始净分，它不被"大胜/大败"的极端值主导，逐局方差小得多，因此同样局数下更灵敏。
胜率（平局计 0.5）作为第二指标，因为官方排名按胜局数。
"""
import math
import random
import statistics
from collections import defaultdict


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def cluster_key(r):
    return (r["opponent"], r["seed"], r["profile"])


def _clusters(rows, metric, other=None):
    """按簇聚合：返回 [(opponent, 簇内指标均值)]；other 给定时为成对差。"""
    by = defaultdict(list)
    if other is None:
        for r in rows:
            by[cluster_key(r)].append(r[metric])
    else:
        om = {r["key"]: r for r in other}
        for r in rows:
            o = om.get(r["key"])
            if o is not None:
                by[cluster_key(r)].append(r[metric] - o[metric])
    return [(k[0], statistics.mean(v)) for k, v in by.items()]


def boot_ci(clusters, level=0.95, iters=3000, seed=12345, macro=True):
    """对簇做自助：macro=True 时先在每个对手内重抽样再对手等权平均，避免局数多的对手主导。"""
    if not clusters:
        return float("nan"), float("nan"), float("nan")
    rng = random.Random(seed)
    groups = defaultdict(list)
    for opp, v in clusters:
        groups[opp].append(v)

    def point(gs):
        if macro:
            return statistics.mean(statistics.mean(v) for v in gs.values())
        return statistics.mean(x for v in gs.values() for x in v)

    est = point(groups)
    samples = []
    items = list(groups.items())
    for _ in range(iters):
        gs = {k: [rng.choice(v) for _ in v] for k, v in items}
        samples.append(point(gs))
    samples.sort()
    lo = samples[int((1 - level) / 2 * iters)]
    hi = samples[int((1 + level) / 2 * iters) - 1]
    return est, lo, hi


def summarize(rows):
    n = len(rows)
    out = {"games": n}
    if not n:
        return out
    out["win"] = sum(r["win"] for r in rows) / n
    out["win_ci"] = wilson(sum(r["win"] for r in rows), n)
    out["share"] = boot_ci(_clusters(rows, "share"))
    out["margin_mean"] = statistics.mean(r["margin"] for r in rows)
    out["deaths"] = statistics.mean(r["me_down"] for r in rows)
    out["opp_deaths"] = statistics.mean(r["opp_down"] for r in rows)
    out["max_ms"] = max(r["max_ms"] for r in rows)
    out["over200"] = sum(r.get("over200", 0) for r in rows)
    out["errors"] = sum(1 for r in rows if r.get("error"))
    by_opp = defaultdict(list)
    by_grp = defaultdict(list)
    by_prof = defaultdict(list)
    for r in rows:
        by_opp[r["opponent"]].append(r)
        by_grp[r["group"]].append(r)
        by_prof["native" if r["profile"] == "native" else "stress"].append(r)
    out["by_opp"] = {k: _agg(v) for k, v in sorted(by_opp.items())}
    out["by_group"] = {k: _agg(v) for k, v in sorted(by_grp.items())}
    out["by_profile"] = {k: _agg(v) for k, v in sorted(by_prof.items())}
    out["worst_opp_win"] = min(a["win"] for a in out["by_opp"].values())
    return out


def _agg(rows):
    return {"n": len(rows), "win": sum(r["win"] for r in rows) / len(rows),
            "share": statistics.mean(r["share"] for r in rows),
            "deaths": statistics.mean(r["me_down"] for r in rows)}


def paired(cand, base):
    """候选相对基线的成对比较（只比较两边都有的局）。"""
    bm = {r["key"] for r in base}
    cand = [r for r in cand if r["key"] in bm]
    cm = {r["key"] for r in cand}
    base = [r for r in base if r["key"] in cm]
    out = {"games": len(cand)}
    if not cand:
        return out
    out["share"] = boot_ci(_clusters(cand, "share", base))
    out["win"] = boot_ci(_clusters(cand, "win", base))
    out["margin"] = boot_ci(_clusters(cand, "margin", base))
    out["deaths"] = boot_ci(_clusters(cand, "me_down", base))
    bo = {r["key"]: r for r in base}
    pos = sum(1 for r in cand if r["share"] > bo[r["key"]]["share"])
    neg = sum(1 for r in cand if r["share"] < bo[r["key"]]["share"])
    out["better"], out["worse"] = pos, neg
    flips_up = sum(1 for r in cand if r["win"] > bo[r["key"]]["win"])
    flips_dn = sum(1 for r in cand if r["win"] < bo[r["key"]]["win"])
    out["flips"] = (flips_up, flips_dn)
    # 分组差
    gsh = defaultdict(list)
    osh = defaultdict(list)
    for r in cand:
        d = r["share"] - bo[r["key"]]["share"]
        gsh[r["group"]].append((r["win"] - bo[r["key"]]["win"], d))
        osh[r["opponent"]].append((r["win"] - bo[r["key"]]["win"], d))
    out["by_group"] = {k: {"n": len(v), "dwin": statistics.mean(a for a, _ in v),
                           "dshare": statistics.mean(b for _, b in v)} for k, v in sorted(gsh.items())}
    out["by_opp"] = {k: {"n": len(v), "dwin": statistics.mean(a for a, _ in v),
                         "dshare": statistics.mean(b for _, b in v)} for k, v in sorted(osh.items())}
    return out


# 门槛：每个阶段的通过规则（点估计 + 置信下界）。confirm/holdout 用全新种子，单次检验，无选择偏差。
GATES = {
    "screen":  {"share_point": 0.01, "share_lo": None, "group_floor": -0.10},
    "confirm": {"share_point": 0.0, "share_lo": 0.0, "group_floor": -0.08},
    "holdout": {"share_point": 0.0, "share_lo": -0.02, "group_floor": -0.10},
}


def verdict(stage, cand_sum, comp):
    g = GATES[stage]
    reasons, ok = [], True
    est, lo, hi = comp["share"]
    if est < g["share_point"]:
        ok = False
        reasons.append(f"Δshare 点估计 {est:+.3f} < {g['share_point']:+.3f}")
    if g["share_lo"] is not None and lo < g["share_lo"]:
        ok = False
        reasons.append(f"Δshare 95% 下界 {lo:+.3f} < {g['share_lo']:+.3f}")
    for grp, v in comp["by_group"].items():
        if v["n"] >= 8 and v["dshare"] < g["group_floor"]:
            ok = False
            reasons.append(f"分组 {grp} 退步 Δshare {v['dshare']:+.3f}")
    if cand_sum.get("errors"):
        ok = False
        reasons.append(f"{cand_sum['errors']} 局出现异常/非法响应")
    wd = comp["win"][0]
    if wd < -0.05:
        ok = False
        reasons.append(f"胜率差 {wd:+.3f} 低于 -0.05")
    return ok, reasons
