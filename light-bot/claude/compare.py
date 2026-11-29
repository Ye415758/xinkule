"""对比两份基准结果（JSONL）。

用法：
  python3 claude/compare.py claude/bench/v12.jsonl                 # 单版本汇总
  python3 claude/compare.py claude/bench/v12.jsonl claude/bench/v15.jsonl   # 成对比较

输出：
- 胜率及 Wilson 95% 置信区间；
- 净分差的均值、标准误、中位数；
- 成对比较（相同键的局）：逐局分差之差的均值、标准误、t 统计量（正态近似）、
  符号检验双侧 p 值（精确二项分布）、以及两个版本胜负不一致的局数。
"""
import json
import math
import statistics
import sys
from pathlib import Path


def load(path):
    rows = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            rows[r["key"]] = r
    return rows


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def sign_test_p(wins, losses):
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def summarize(rows, title):
    vals = list(rows.values())
    n = len(vals)
    k = sum(r["win"] for r in vals)
    lo, hi = wilson(k, n)
    margins = [r["margin"] for r in vals]
    mean = statistics.mean(margins) if margins else 0.0
    se = statistics.stdev(margins) / math.sqrt(n) if n > 1 else 0.0
    print(f"== {title}: {n} 局")
    print(f"   胜率 {k}/{n} = {k / n:.2f}  (Wilson 95%: {lo:.2f} – {hi:.2f})" if n else "   无数据")
    print(f"   净分差 均值 {mean:+.0f} ± {se:.0f} (标准误)  中位数 {statistics.median(margins) if margins else 0:+.0f}")
    maxes = [r["max_ms"] for r in vals]
    if maxes:
        print(f"   单回合最长耗时 {max(maxes):.1f} ms")


def paired(a, b, la, lb):
    keys = sorted(set(a) & set(b))
    if not keys:
        print("没有可成对比较的局")
        return
    d = [b[k]["margin"] - a[k]["margin"] for k in keys]
    n = len(d)
    mean = statistics.mean(d)
    se = statistics.stdev(d) / math.sqrt(n) if n > 1 else 0.0
    t = mean / se if se > 0 else 0.0
    pos = sum(1 for x in d if x > 0)
    neg = sum(1 for x in d if x < 0)
    p = sign_test_p(pos, neg)
    flips_b_only = sum(1 for k in keys if b[k]["win"] and not a[k]["win"])
    flips_a_only = sum(1 for k in keys if a[k]["win"] and not b[k]["win"])
    print(f"== 成对比较 {lb} − {la}：{n} 局")
    print(f"   逐局净分差之差 均值 {mean:+.0f} ± {se:.0f}   t≈{t:+.2f}（正态近似）")
    print(f"   符号检验：{lb} 更好 {pos} 局，{la} 更好 {neg} 局，双侧 p≈{p:.3f}")
    print(f"   胜负翻转：仅 {lb} 赢 {flips_b_only} 局，仅 {la} 赢 {flips_a_only} 局")


def main(argv):
    if not argv:
        print(__doc__)
        return
    files = [load(p) for p in argv]
    labels = [Path(p).stem for p in argv]
    for rows, lab in zip(files, labels):
        summarize(rows, lab)
    if len(files) >= 2:
        paired(files[0], files[1], labels[0], labels[1])


if __name__ == "__main__":
    main(sys.argv[1:])
