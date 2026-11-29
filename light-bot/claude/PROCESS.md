# 评测与迭代流程（claude/lab）

目标：在**不知道对手策略**的前提下，把"这个改动是不是真的更强"的判断做得可靠、可复现、不被噪声欺骗。

## 为什么重做

旧流程（bench.py/compare.py + 联赛）的问题：
1. 18 局固定基准、单一对手（榜首），逐局净分标准差约 800，只能检出 ±400 的差异；多次实验"独立对照正收益、联赛不复现"。
2. 对手池同源（几乎全是同一祖先的参数变体），对未知对手的代表性差。
3. 对手用墙钟预算，机器一忙就变弱 → 同一对局结果不可复现，无法并行、无法缓存。
4. 没有"从未参与迭代的对手/地图"，反复调参必然过拟合；也没有多重比较的防护。
5. 确定性评测与正式（墙钟 + HTTP 200ms）表现脱节，且无晋升前的强制耗时检查。

## 新流程

```
smoke → screen(88 局) → confirm(132 局，全新种子) → holdout(84 局，未见对手+全新种子) → prod(真实时钟耗时)
```

| 阶段 | 对手 | 地图 | 通过条件（相对冠军，成对比较） |
|---|---|---|---|
| screen | dev 池 11 个（同族5/大圈2/独立参考4）+ 原型 | 每对手 2 native + 2 压力图，双座位 | Δshare ≥ +0.01；任一分组(n≥8)退步 < −0.10；无异常 |
| confirm | 同 dev 池 | 每对手 3+3，**与 screen 不重叠** | Δshare 的 95% 聚类自助下界 > 0；分组退步 < −0.08 |
| holdout | **从未参与迭代**的对手（旧版本、greedy、raider/giantloop 原型） | 全新种子 | Δshare 下界 ≥ −0.02（非劣）且 Δ胜率 ≥ −0.05 |
| prod | 真实时钟、单进程 | 难图 + native | 最长单回合 < 170ms，且无 >200ms 回合 |

要点：
- **主指标 share = (我−敌)/(我+敌)**，有界，比原始净分灵敏得多；胜率为第二指标（官方按胜局排名）。
- **成对 + 聚类自助**：同一对手×同一地图的两个座位为一簇；对手等权（macro），避免局多的对手主导。
- **确定性**：对手的 perf_counter 换成按调用次数计时的虚拟时钟（`lab/vclock.py`，tick 由 `lab/calibrate.py` 在真实时钟下校准到 `lab/clock.json`）；候选用 `CLAUDE_OPS_LIMIT` 限定评估次数并关闭墙钟守卫。同一输入必得同一结果，可并行、可缓存。
- **缓存按源码哈希失效**：候选或对手任一文件变化，相关局自动重跑；`lab/runs/<label>.jsonl`。
- **选择偏差防护**：screen 只是廉价筛选；晋升证据只来自 confirm/holdout 的全新种子。`lab/ledger.jsonl` 记录每次门槛尝试；holdout 不得用来调参（失败的候选不在 holdout 上"再调"）。
- 冠军记录在 `lab/champion.json`；晋升后更新并提交。

## 命令

```
python claude/lab/cli.py gate    --cand claude/versions/vNN.py --label vNN     # screen→confirm→holdout，失败即停
python claude/lab/cli.py run     --cand ... --label ... --stage screen         # 只跑一个阶段
python claude/lab/cli.py compare --a v12 --b v17 --stage screen                # 已缓存结果的成对报告
python claude/lab/cli.py prod    --cand ... --label ...                        # 真实时钟耗时检查
python claude/lab/calibrate.py                                                 # 重新校准虚拟时钟
```

候选策略必须读取 `CLAUDE_OPS_LIMIT` 并提供 `GUARD_BUDGET` 模块常量（见 `claude/strategy.py`）。

## 迭代纪律

1. 一个候选只改一个假设；写明预期受益的对手类型与触发计数（零触发直接丢弃）。
2. 先 screen；通过才付 confirm 的算力。失败的候选写入 `claude/experiments.md`（含数字），不再调参重试同一阶段。
3. 每晋升一次冠军，holdout 池里的对手并入 dev，并新增未见对手（防止 holdout 被"用旧"）。
4. 耗时：lab 内并行跑时的 p95/max 仅供参考；**只有 prod 阶段的数据算数**。
