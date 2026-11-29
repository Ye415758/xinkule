"""评测实验室命令行。

  python claude/lab/cli.py run     --cand claude/strategy.py --label v17 --stage screen
  python claude/lab/cli.py compare --a v12 --b v17 --stage screen      # 读取已缓存结果的成对比较
  python claude/lab/cli.py gate    --cand claude/versions/v18.py --label v18 [--base champ]
  python claude/lab/cli.py prod    --cand claude/versions/v18.py --label v18   # 真实时钟 + 单进程耗时检查

流程见 claude/PROCESS.md。
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from lab import runner, stats  # noqa: E402

CHAMP = HERE / "champion.json"
LEDGER = HERE / "ledger.jsonl"
VERDICTS = HERE / "verdicts"


def fmt_ci(t, pct=False):
    e, lo, hi = t
    return f"{e:+.3f} [{lo:+.3f}, {hi:+.3f}]"


def print_summary(label, s):
    if not s.get("games"):
        print("无数据")
        return
    lo, hi = s["win_ci"]
    print(f"== {label}: {s['games']} 局  胜率 {s['win']:.3f} (Wilson {lo:.2f}–{hi:.2f})  "
          f"share {fmt_ci(s['share'])}  净分均值 {s['margin_mean']:+.0f}")
    print(f"   我方死亡/局 {s['deaths']:.2f}（对手 {s['opp_deaths']:.2f}）  最长单回合 {s['max_ms']}ms  "
          f"超200ms回合 {s['over200']}  异常局 {s['errors']}  最差对手胜率 {s['worst_opp_win']:.2f}")
    for title, key in (("分组", "by_group"), ("地图", "by_profile")):
        print("   " + title + "： " + "  ".join(f"{k} 胜率{v['win']:.2f}/share{v['share']:+.2f}(n={v['n']})"
                                              for k, v in s[key].items()))
    for k, v in s["by_opp"].items():
        print(f"     {k:30s} n={v['n']:2d} 胜率 {v['win']:.2f} share {v['share']:+.3f} 死亡 {v['deaths']:.2f}")


def print_paired(la, lb, c):
    print(f"== 成对比较 {lb} − {la}：{c['games']} 局")
    if not c.get("share"):
        return
    print(f"   Δshare {fmt_ci(c['share'])}   Δ胜率 {fmt_ci(c['win'])}   Δ净分 {fmt_ci(c['margin'])}")
    print(f"   Δ死亡/局 {fmt_ci(c['deaths'])}   更好 {c['better']} 局 / 更差 {c['worse']} 局   "
          f"胜负翻转：仅{lb}赢 {c['flips'][0]}，仅{la}赢 {c['flips'][1]}")
    print("   分组Δ： " + "  ".join(f"{k} Δ胜率{v['dwin']:+.2f}/Δshare{v['dshare']:+.3f}" for k, v in c["by_group"].items()))


def load_rows(label, stage):
    f = runner.RUNS / f"{label}.jsonl"
    rows = {}
    for line in f.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            if r["stage"] == stage:
                rows[r["key"]] = r
    return list(rows.values())


def champion():
    return json.loads(CHAMP.read_text(encoding="utf-8-sig"))


def ledger(entry):
    entry["time"] = datetime.datetime.now().isoformat(timespec="seconds")
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def cmd_run(a):
    rows = runner.run_stage(a.cand, a.label, a.stage, ops=a.ops, workers=a.workers)
    print_summary(a.label, stats.summarize(rows))


def cmd_compare(a):
    ra, rb = load_rows(a.a, a.stage), load_rows(a.b, a.stage)
    print_summary(a.a, stats.summarize(ra))
    print_summary(a.b, stats.summarize(rb))
    print_paired(a.a, a.b, stats.paired(rb, ra))


def cmd_gate(a):
    ch = champion()
    base_label = a.base or ch["label"]
    base_path = ch["path"] if base_label == ch["label"] else a.base_path
    VERDICTS.mkdir(exist_ok=True)
    stages = ["screen", "confirm", "holdout"] if not a.only else a.only
    result = {"cand": a.label, "base": base_label, "stages": {}}
    passed_all = True
    for stage in stages:
        brows = runner.run_stage(base_path, base_label, stage, ops=a.ops, workers=a.workers)
        crows = runner.run_stage(a.cand, a.label, stage, ops=a.ops, workers=a.workers)
        cs, bs = stats.summarize(crows), stats.summarize(brows)
        comp = stats.paired(crows, brows)
        print_summary(base_label, bs)
        print_summary(a.label, cs)
        print_paired(base_label, a.label, comp)
        ok, reasons = stats.verdict(stage, cs, comp)
        print(f"-- 阶段 {stage}: {'通过' if ok else '未通过'} " + "；".join(reasons), flush=True)
        result["stages"][stage] = {"ok": ok, "reasons": reasons, "dshare": comp["share"], "dwin": comp["win"],
                                   "cand_win": cs["win"], "base_win": bs["win"]}
        ledger({"cand": a.label, "base": base_label, "stage": stage, "ok": ok,
                "dshare": comp["share"][0], "lo": comp["share"][1]})
        if not ok:
            passed_all = False
            break
    result["passed_all_det_stages"] = passed_all
    (VERDICTS / f"{a.label}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print("== 结论：" + ("通过确定性三阶段；还需运行 prod（真实时钟耗时）后才能晋升" if passed_all
                         else "未通过，淘汰（保留日志，不再在同一阶段反复调参）"))


def cmd_prod(a):
    """真实时钟、单进程：候选不设 ops 上限，对两个难图座位各打 600 回合，检查耗时分布。"""
    import os
    import subprocess
    env = dict(os.environ)
    env.pop("CLAUDE_OPS_LIMIT", None)
    out = HERE / "runs" / f"{a.label}_prod.jsonl"
    cmd = [sys.executable, str(HERE.parent / "evaluate.py"), "--candidate", a.cand, "--label", a.label,
           "--opponents", "Python-Directional-Combined", "Python-Match214-Proxy",
           "--maps", "604137313:wind-teeth", "2429264768:nested-chambers", "42:native",
           "--out", str(out)]
    subprocess.run(cmd, env=env, check=True)
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines() if x.strip()]
    mx = max(r["act_timing"][r["me"]]["max_us"] for r in rows) / 1000
    p95 = max(r["act_timing"][r["me"]]["p95_us"] for r in rows) / 1000
    over = sum(r["act_timing"][r["me"]]["above_200ms"] for r in rows)
    wins = sum(r["winner"] == r["me"] for r in rows)
    print(f"== prod：{len(rows)} 局 赢 {wins}；最长单回合 {mx:.0f}ms，各局 p95 最大 {p95:.0f}ms，超200ms回合 {over}")
    print("   判定：" + ("通过" if mx < 170 and over == 0 else "未通过（需 max<170ms 且无超限）"))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("run", "gate", "prod"):
        p = sub.add_parser(name)
        p.add_argument("--cand", required=True)
        p.add_argument("--label", required=True)
        p.add_argument("--ops", type=int, default=3000)
        p.add_argument("--workers", type=int, default=10)
        if name == "run":
            p.add_argument("--stage", required=True)
        if name == "gate":
            p.add_argument("--base")
            p.add_argument("--base-path")
            p.add_argument("--only", nargs="*")
    p = sub.add_parser("compare")
    p.add_argument("--a", required=True)
    p.add_argument("--b", required=True)
    p.add_argument("--stage", required=True)
    a = ap.parse_args()
    {"run": cmd_run, "compare": cmd_compare, "gate": cmd_gate, "prod": cmd_prod}[a.cmd](a)


if __name__ == "__main__":
    main()

