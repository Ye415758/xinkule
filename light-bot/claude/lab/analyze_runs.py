"""只读分析：找出我方策略最大的失分来源。

用法：python claude/lab/analyze_runs.py v15 v17 [v18 ...] [--stage screen] [--out 报告.md]
读取 claude/lab/runs/<label>.jsonl，输出 markdown 报告到 stdout（可选写文件）。
字段含义见 runner.py 的 _play/_row；统计口径参考 stats.py（share 为主指标）。
"""
import argparse
import io
import json
import statistics
import sys

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
GROUP_ORDER = ["lineage", "bomber", "ref", "arch"]


def load(label, stage):
    p = RUNS / f"{label}.jsonl"
    rows = []
    if not p.exists():
        return rows
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("stage") != stage or r.get("error"):
            continue
        r["label"] = label
        rows.append(r)
    return rows


def mean(xs):
    return statistics.mean(xs) if xs else float("nan")


def med(xs):
    return statistics.median(xs) if xs else float("nan")


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return float("nan")
    mx, my = mean(xs), mean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / (sxx * syy) ** 0.5 if sxx > 0 and syy > 0 else float("nan")


def spearman(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        ranks = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            r = (i + j) / 2 + 1
            for k in range(i, j + 1):
                ranks[order[k]] = r
            i = j + 1
        return ranks
    return pearson(rank(xs), rank(ys))


def f(x, d=3):
    return "nan" if x != x else f"{x:.{d}f}"


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def sec1(rows_by_label):
    lines = ["## 1. 按对手 × 版本（stage=screen）", ""]
    hdr = ["对手", "组", "版本", "局数", "胜率", "share均值", "我方死亡/局", "对手死亡/局", "我方close/局", "对手close/局", "我方cut/局", "对手cut/局"]
    body = []
    opps = {}
    for label, rows in rows_by_label.items():
        for r in rows:
            opps[r["opponent"]] = r["group"]
    for opp in sorted(opps, key=lambda o: (GROUP_ORDER.index(opps[o]) if opps[o] in GROUP_ORDER else 9, o)):
        for label, rows in rows_by_label.items():
            v = [r for r in rows if r["opponent"] == opp]
            if not v:
                continue
            body.append([opp, opps[opp], label, len(v), f(mean([r["win"] for r in v]), 2), f(mean([r["share"] for r in v])),
                         f(mean([r["me_down"] for r in v]), 2), f(mean([r["opp_down"] for r in v]), 2),
                         f(mean([r["me_close"] for r in v]), 1), f(mean([r["opp_close"] for r in v]), 1),
                         f(mean([r["me_cut"] for r in v]), 1), f(mean([r["opp_cut"] for r in v]), 1)])
    lines.append(table(hdr, body))
    lines += ["", "按组汇总：", ""]
    hdr2 = ["组", "版本", "局数", "胜率", "share均值", "我方死亡/局", "对手死亡/局", "我方close/局", "对手close/局"]
    body2 = []
    for g in GROUP_ORDER + ["ALL"]:
        for label, rows in rows_by_label.items():
            v = rows if g == "ALL" else [r for r in rows if r["group"] == g]
            if not v:
                continue
            body2.append([g, label, len(v), f(mean([r["win"] for r in v]), 2), f(mean([r["share"] for r in v])),
                          f(mean([r["me_down"] for r in v]), 2), f(mean([r["opp_down"] for r in v]), 2),
                          f(mean([r["me_close"] for r in v]), 1), f(mean([r["opp_close"] for r in v]), 1)])
    lines.append(table(hdr2, body2))
    return "\n".join(lines)


def bucket(d):
    if d == 0:
        return "0"
    if d <= 2:
        return "1-2"
    if d <= 5:
        return "3-5"
    return "6+"


def sec2(rows_by_label):
    lines = ["## 2. 死亡代价", ""]
    all_rows = [r for v in rows_by_label.values() for r in v]
    for name, rows in [("全部版本", all_rows)] + list(rows_by_label.items()):
        d = [r["me_down"] for r in rows]
        s = [r["share"] for r in rows]
        lines.append(f"- {name}（n={len(rows)}）：me_down 与 share 的 Pearson r = {f(pearson(d, s))}，Spearman ρ = {f(spearman(d, s))}；"
                     f"对手死亡 opp_down 与 share 的 Pearson r = {f(pearson([r['opp_down'] for r in rows], s))}；"
                     f"净死亡差 (opp_down−me_down) 与 share 的 Pearson r = {f(pearson([r['opp_down'] - r['me_down'] for r in rows], s))}")
    # 控制对手后的组内相关（去掉对手强弱混杂）
    by_opp = defaultdict(list)
    for r in all_rows:
        by_opp[r["opponent"]].append(r)
    dd, ss = [], []
    for v in by_opp.values():
        ms = mean([r["share"] for r in v])
        md = mean([r["me_down"] for r in v])
        for r in v:
            dd.append(r["me_down"] - md)
            ss.append(r["share"] - ms)
    lines.append(f"- 对手内去均值后（控制对手强弱）：me_down 与 share 的 Pearson r = {f(pearson(dd, ss))}")
    lines.append("")
    hdr = ["me_down 桶", "版本", "局数", "share均值", "share中位", "胜率", "margin均值", "对手死亡/局"]
    body = []
    for b in ["0", "1-2", "3-5", "6+"]:
        for name, rows in [("全部", all_rows)] + list(rows_by_label.items()):
            v = [r for r in rows if bucket(r["me_down"]) == b]
            if not v:
                continue
            body.append([b, name, len(v), f(mean([r["share"] for r in v])), f(med([r["share"] for r in v])),
                         f(mean([r["win"] for r in v]), 2), f(mean([r["margin"] for r in v]), 0), f(mean([r["opp_down"] for r in v]), 2)])
    lines.append(table(hdr, body))
    lines.append("")
    # 对手死亡桶（我们是否也能杀对手）
    hdr = ["opp_down 桶", "局数", "share均值", "胜率"]
    body = []
    for b in ["0", "1-2", "3-5", "6+"]:
        v = [r for r in all_rows if bucket(r["opp_down"]) == b]
        if v:
            body.append([b, len(v), f(mean([r["share"] for r in v])), f(mean([r["win"] for r in v]), 2)])
    lines.append("对手死亡分桶（全部版本）：")
    lines.append("")
    lines.append(table(hdr, body))
    # 零死亡局占比
    lines.append("")
    for label, rows in rows_by_label.items():
        z = sum(1 for r in rows if r["me_down"] == 0)
        zo = sum(1 for r in rows if r["opp_down"] == 0)
        lines.append(f"- {label}：我方零死亡局 {z}/{len(rows)}（{z / len(rows):.0%}），对手零死亡局 {zo}/{len(rows)}（{zo / len(rows):.0%}）；"
                     f"我方总死亡 {sum(r['me_down'] for r in rows)}，对手总死亡 {sum(r['opp_down'] for r in rows)}")
    return "\n".join(lines)


def cps(r):
    return {int(k): v for k, v in r.get("checkpoints", {}).items()}


def sec3(rows_by_label):
    lines = ["## 3. 时间曲线（checkpoints：我−敌 分差）", ""]
    all_rows = [r for v in rows_by_label.values() for r in v]
    ticks = sorted({k for r in all_rows for k in cps(r)})
    hdr = ["组", "版本", "局数"] + [f"t{t} 均值/中位" for t in ticks]
    body = []
    for g in GROUP_ORDER + ["ALL"]:
        for label, rows in rows_by_label.items():
            v = [r for r in rows if g == "ALL" or r["group"] == g]
            if not v:
                continue
            cells = []
            for t in ticks:
                xs = [cps(r)[t] for r in v if t in cps(r)]
                cells.append(f"{mean(xs):+.0f} / {med(xs):+.0f}")
            body.append([g, label, len(v)] + cells)
    lines.append(table(hdr, body))
    lines.append("")
    # 分段增量：各阶段分差变化均值
    segs = list(zip(ticks[:-1], ticks[1:]))
    hdr = ["组", "版本", "0→t50"] + [f"t{a}→t{b}" for a, b in segs]
    body = []
    for g in GROUP_ORDER + ["ALL"]:
        for label, rows in rows_by_label.items():
            v = [r for r in rows if g == "ALL" or r["group"] == g]
            if not v:
                continue
            cells = [f"{mean([cps(r)[ticks[0]] for r in v]):+.0f}"]
            for a, b in segs:
                xs = [cps(r)[b] - cps(r)[a] for r in v if a in cps(r) and b in cps(r)]
                neg = sum(1 for x in xs if x < 0)
                cells.append(f"{mean(xs):+.0f}（{neg}/{len(xs)} 局为负）")
            body.append([g, label] + cells)
    lines.append("分段分差增量（均值，括号内为该段分差下降的局数）：")
    lines.append("")
    lines.append(table(hdr, body))
    lines.append("")
    # 分类：开局落后 / 中期被反吃 / 终局崩盘
    lines.append("按局分类（领先=分差>0）：")
    lines.append("")
    hdr = ["版本", "t100 落后", "t100 落后→终局输", "t100 领先→终局输（被反吃）", "t450 领先→终局输（终局崩盘）", "t450→t600 下降>150", "t400/450→600 下降>150 且输"]
    body = []
    for label, rows in rows_by_label.items():
        t100b = [r for r in rows if cps(r).get(100, 0) < 0]
        t100b_lose = [r for r in t100b if r["win"] < 0.5]
        t100a_lose = [r for r in rows if cps(r).get(100, 0) > 0 and r["win"] < 0.5]
        t450a_lose = [r for r in rows if cps(r).get(450, 0) > 0 and r["win"] < 0.5]
        late_drop = [r for r in rows if cps(r).get(600, 0) - cps(r).get(450, 0) < -150]
        late_drop_lose = [r for r in late_drop if r["win"] < 0.5]
        body.append([label, len(t100b), len(t100b_lose), len(t100a_lose), len(t450a_lose), len(late_drop), len(late_drop_lose)])
    lines.append(table(hdr, body))
    lines.append("")
    # 最大回撤 & 后200回合下降>150
    lines.append("### 3.1 后 200 回合（t400→t600，近似用 t450→t600 与 t300→t600 两种口径）分差下降 > 150 的局")
    lines.append("")
    hdr = ["版本", "对手", "组", "profile", "seed", "seat", "结果", "比分", "me_down", "opp_down", "t300", "t450", "t600", "Δ(450→600)", "Δ(300→600)", "peak→end 回撤"]
    body = []
    for label, rows in rows_by_label.items():
        for r in rows:
            c = cps(r)
            d45 = c.get(600, 0) - c.get(450, 0)
            d30 = c.get(600, 0) - c.get(300, 0)
            peak = max(c.values()) if c else 0
            if d45 < -150 or (d30 < -150 and c.get(600, 0) - c.get(400, c.get(450, 0)) < -150):
                res = "WIN" if r["win"] == 1 else "TIE" if r["win"] == 0.5 else "LOSS"
                body.append([label, r["opponent"], r["group"], r["profile"], r["seed"], r["seat"], res,
                             f"{r['me_score']}:{r['opp_score']}", r["me_down"], r["opp_down"],
                             c.get(300), c.get(450), c.get(600), d45, d30, c.get(600, 0) - peak])
    lines.append(table(hdr, body) if body else "（无）")
    lines.append("")
    # 被反吃局 me_down 均值 vs 其他
    for label, rows in rows_by_label.items():
        drop = [r for r in rows if cps(r).get(600, 0) - cps(r).get(450, 0) < -150]
        rest = [r for r in rows if r not in drop]
        if drop:
            lines.append(f"- {label}：t450→t600 下降>150 的 {len(drop)} 局，me_down 均值 {mean([r['me_down'] for r in drop]):.2f}（其他局 {mean([r['me_down'] for r in rest]):.2f}），"
                         f"对手 close/局 {mean([r['opp_close'] for r in drop]):.1f}（其他 {mean([r['opp_close'] for r in rest]):.1f}），"
                         f"我方 close/局 {mean([r['me_close'] for r in drop]):.1f}（其他 {mean([r['me_close'] for r in rest]):.1f}）")
    # 最大回撤分布
    lines.append("")
    lines.append("峰值→终局回撤（max checkpoint − t600）分布：")
    lines.append("")
    hdr = ["版本", "回撤均值", "回撤中位", ">150 局数", ">300 局数", "回撤>150 且输 局数"]
    body = []
    for label, rows in rows_by_label.items():
        dd = []
        for r in rows:
            c = cps(r)
            dd.append((max(c.values()) - c.get(600, 0), r["win"]))
        body.append([label, f(mean([d for d, _ in dd]), 0), f(med([d for d, _ in dd]), 0), sum(1 for d, _ in dd if d > 150),
                     sum(1 for d, _ in dd if d > 300), sum(1 for d, w in dd if d > 150 and w < 0.5)])
    lines.append(table(hdr, body))
    return "\n".join(lines)


def sec4(rows_by_label):
    lines = ["## 4. 座位与地图", ""]
    hdr = ["维度", "取值", "版本", "局数", "胜率", "share均值", "我方死亡/局", "对手死亡/局"]
    body = []
    for label, rows in rows_by_label.items():
        for seat in (0, 1):
            v = [r for r in rows if r["seat"] == seat]
            body.append(["seat", seat, label, len(v), f(mean([r["win"] for r in v]), 2), f(mean([r["share"] for r in v])),
                         f(mean([r["me_down"] for r in v]), 2), f(mean([r["opp_down"] for r in v]), 2)])
    profiles = []
    for rows in rows_by_label.values():
        for r in rows:
            if r["profile"] not in profiles:
                profiles.append(r["profile"])
    profiles.sort(key=lambda p: (p != "native", p))
    for p in profiles:
        for label, rows in rows_by_label.items():
            v = [r for r in rows if r["profile"] == p]
            if v:
                body.append(["profile", p, label, len(v), f(mean([r["win"] for r in v]), 2), f(mean([r["share"] for r in v])),
                             f(mean([r["me_down"] for r in v]), 2), f(mean([r["opp_down"] for r in v]), 2)])
    for label, rows in rows_by_label.items():
        for kind in ("native", "stress"):
            v = [r for r in rows if (r["profile"] == "native") == (kind == "native")]
            if v:
                body.append(["native/stress", kind, label, len(v), f(mean([r["win"] for r in v]), 2), f(mean([r["share"] for r in v])),
                             f(mean([r["me_down"] for r in v]), 2), f(mean([r["opp_down"] for r in v]), 2)])
    lines.append(table(hdr, body))
    # 同簇座位差：同 (opp, seed, profile) 的 seat0 − seat1
    lines.append("")
    for label, rows in rows_by_label.items():
        by = defaultdict(dict)
        for r in rows:
            by[(r["opponent"], r["seed"], r["profile"])][r["seat"]] = r
        diffs = [v[0]["share"] - v[1]["share"] for v in by.values() if 0 in v and 1 in v]
        if diffs:
            lines.append(f"- {label}：同簇 seat0−seat1 的 share 差均值 {mean(diffs):+.3f}，中位 {med(diffs):+.3f}（{len(diffs)} 簇；"
                         f"seat0 更好 {sum(1 for d in diffs if d > 0)} 簇，seat1 更好 {sum(1 for d in diffs if d < 0)} 簇）")
    # profile × group
    lines.append("")
    lines.append("profile × 组 的 share 均值（全部版本合并）：")
    lines.append("")
    all_rows = [r for v in rows_by_label.values() for r in v]
    hdr = ["profile"] + GROUP_ORDER
    body = []
    for p in profiles:
        cells = []
        for g in GROUP_ORDER:
            v = [r for r in all_rows if r["profile"] == p and r["group"] == g]
            cells.append(f"{mean([r['share'] for r in v]):+.3f} (n={len(v)})" if v else "-")
        body.append([p] + cells)
    lines.append(table(hdr, body))
    return "\n".join(lines)


def sec5(rows_by_label):
    lines = ["## 5. 锁步同归于尽 / 极端死亡局", ""]
    hdr = ["版本", "对手", "组", "profile", "seed", "seat", "结果", "比分", "me_down", "opp_down", "me_close", "opp_close", "checkpoints"]
    body = []
    for label, rows in rows_by_label.items():
        for r in rows:
            if r["me_score"] == 9 and r["opp_score"] == 9:
                body.append([label, r["opponent"], r["group"], r["profile"], r["seed"], r["seat"],
                             "WIN" if r["win"] == 1 else "TIE" if r["win"] == 0.5 else "LOSS",
                             f"{r['me_score']}:{r['opp_score']}", r["me_down"], r["opp_down"], r["me_close"], r["opp_close"],
                             json.dumps(r.get("checkpoints"))])
    lines.append("### 5.1 me_score==9 且 opp_score==9（全程零得分）")
    lines.append("")
    lines.append(table(hdr, body) if body else "（无）")
    lines.append("")
    # 低分局（双方都 < 100）也列出，接近锁步
    body = []
    for label, rows in rows_by_label.items():
        for r in rows:
            if r["me_score"] + r["opp_score"] < 200 and not (r["me_score"] == 9 and r["opp_score"] == 9):
                body.append([label, r["opponent"], r["group"], r["profile"], r["seed"], r["seat"],
                             "WIN" if r["win"] == 1 else "TIE" if r["win"] == 0.5 else "LOSS",
                             f"{r['me_score']}:{r['opp_score']}", r["me_down"], r["opp_down"], r["me_close"], r["opp_close"],
                             json.dumps(r.get("checkpoints"))])
    lines.append("### 5.2 双方总分 < 200 的低分局（近似锁步/互相压制）")
    lines.append("")
    lines.append(table(hdr, body) if body else "（无）")
    lines.append("")
    body = []
    for label, rows in rows_by_label.items():
        for r in sorted(rows, key=lambda r: -r["me_down"]):
            if r["me_down"] >= 10:
                body.append([label, r["opponent"], r["group"], r["profile"], r["seed"], r["seat"],
                             "WIN" if r["win"] == 1 else "TIE" if r["win"] == 0.5 else "LOSS",
                             f"{r['me_score']}:{r['opp_score']}", r["me_down"], r["opp_down"], r["me_close"], r["opp_close"],
                             json.dumps(r.get("checkpoints"))])
    lines.append("### 5.3 me_down ≥ 10 的局")
    lines.append("")
    lines.append(table(hdr, body) if body else "（无）")
    return "\n".join(lines)


def sec_loss_list(rows_by_label):
    lines = ["## 附录：全部失利局", ""]
    hdr = ["版本", "对手", "组", "profile", "seed", "seat", "比分", "share", "me_down", "opp_down", "me_close", "opp_close", "t100", "t300", "t450", "t600"]
    body = []
    for label, rows in rows_by_label.items():
        for r in rows:
            if r["win"] < 1:
                c = cps(r)
                body.append([label, r["opponent"], r["group"], r["profile"], r["seed"], r["seat"], f"{r['me_score']}:{r['opp_score']}",
                             f(r["share"]), r["me_down"], r["opp_down"], r["me_close"], r["opp_close"],
                             c.get(100), c.get(300), c.get(450), c.get(600)])
    lines.append(table(hdr, body) if body else "（无）")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("labels", nargs="+")
    ap.add_argument("--stage", default="screen")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    rows_by_label = {}
    for lb in a.labels:
        rows = load(lb, a.stage)
        if rows:
            rows_by_label[lb] = rows
        else:
            print(f"<!-- {lb}: 无数据，跳过 -->")
    parts = [f"# 对局数据分析（stage={a.stage}，版本：{', '.join(rows_by_label)}）", ""]
    parts.append("局数：" + "，".join(f"{lb} {len(v)}" for lb, v in rows_by_label.items()))
    parts.append("")
    for fn in (sec1, sec2, sec3, sec4, sec5, sec_loss_list):
        parts.append(fn(rows_by_label))
        parts.append("")
    text = "\n".join(parts)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
