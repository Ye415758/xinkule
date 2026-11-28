# Bot 优化流程

从仓库的 `light-bot/` 目录执行命令。实验记录写在 `output/experiments/`，正式榜单、版本快照和联赛记录写在 `output/bot_league/`。

| 阶段 | 输入 | 产出 |
| --- | --- | --- |
| 1. 获取数据 | 榜单引用的联赛 JSONL | 按对手汇总的胜负与净分、待复盘行号 |
| 2. 重建与分析 | 对局行号、冻结源码、地图参数 | 逐回合指令与事件、关键回合前的局面 |
| 3. 候选对照 | 冻结基线、候选、配对地图和陪练 | 胜负差、净分差、触发记录、耗时 |
| 4. 正式挑战 | 候选单文件或 C++ 头文件、现役六强、随机种子 | 126 局、冻结源码、完整性凭据 |
| 5. 发布榜单 | 完成的挑战和当前六强 | 通过规则时原子替换 `standings.json` |

## 1. 从逐局日志挑选复盘案例

榜单的 `active` 记录现役顺序，`match_log` 指向本轮原始记录。优先从对手、地图、座位切片，再查看领先后失利、明显落后、双方较少坠落却出现分差扩大等不同类型的局。下面的入口按检查点上的最大领先回吐排序，附上终局分差和坠落次数。

```sh
python work/s60/review_matches.py inspect --opponent Python-Frontier --limit 6
python work/s60/review_matches.py inspect --log output/bot_league/Python-Bait-Frontier.jsonl --focus Python-Bait-Bends
```

`line` 是原 JSONL 的行号。比分和事件数组按 0、1 号座位存放，聚合时按 `participants` 定位关注的 Bot。最大回吐使用已有检查点，只用于找区间。两种策略如果在同图同座位产生相同轨迹，记录这个事实，解释收益时不要把相同表现当作多个独立信号。

## 2. 重建对局并提取关键局面

使用同一行的地图种子、风场、尺寸、回合数和座位，加载 `versions/` 中的源码。历史档案只有摘要时，下面的命令重新运行冻结策略，并同时保存原有和重新运行的终局比分。再以新保存的指令串驱动参考引擎，可以重放这次轨迹、验证终局，并提取指定回合行动前的局面。

```sh
python work/s60/review_matches.py replay --log output/bot_league/Python-Bait-Frontier.jsonl --line 69 --out /tmp/bot-loss-replay.json
python work/s60/review_matches.py verify-trace /tmp/bot-loss-replay.json --focus Python-Bait-Bends
python work/s60/review_matches.py verify-trace /tmp/bot-loss-replay.json --focus Python-Bait-Bends --before-turn 300 > /tmp/bot-position.json
```

复盘先定位最大的几次事件级分差变化，再向前找能改变结果的行动窗口。区分围地失分、断线坠落、路线连续性和刚占领就被反抢。同局面分叉使用一份指令前缀构造同一棋盘，并分别记录两条分支的动作、净分和后续领地保有。需要复现策略缓存时，保留完整前缀，并在分叉前恢复或重建双方的策略记忆。参考 [既有分叉脚本](work/s60/continuation_replay.py)。

策略重新决策受实际墙钟预算影响，比分与历史摘要可能不同。已有完整指令时优先回放指令。要排除搜索截止的影响，可对相关策略做固定搜索量诊断，然后用正常时间预算复核。固定搜索量结果用于定位策略行为，正式联赛使用正常耗时。

## 3. 验证新算法

1. 记录基线版本、假设、改变的决策、预期触发条件和测试种子，指出什么观测能支持假设。历史失利用于复现和调参，单独保留未用于调参的地图或种子。
2. 单独实现每个改动，先跑直接相关的规则用例。按改动选择风场第一／第二步、方向、闭圈、扫线、碰撞、重启或其他边界。涉及路线时记录**实际改变的行动或缓存**，并区分发现候选、选中路线与最终执行。
3. 候选和冻结基线分别打同一陪练。同图、同回合数、同座位，两边换位。先看胜负和累计净分，再按假设检查坠落、得分检查点、领先回吐、25／50 回合领地保有与实际触发。复核 P95、最大耗时和超过 200 ms 的本地决策次数。不同对局如果主要由时间预算差异造成，比较固定搜索量或重跑结果。
4. 再用独立地图复测，汇报收益是否复现。零次实际触发时，比赛结果无法验证改动收益。各单项有证据后再试组合，按同样方法对照。

Python 固定地图对照入口如下。C++ 使用 [混合评测入口](work/s60/head_to_head.py) 或正式联赛；各入口的 `--help` 列出参数。

```sh
python work/s60/fixed_benchmark.py --candidate output/strategy_macro.py --incumbent output/bot_league/versions/Python-Bait-Bends/Python-Bait-Bends.py --maps 41x41-104729 41x41-130363 --opponents boxer pressure-rival forcing-rival --out /tmp/bot-paired.jsonl
```

记录代码提交、候选和基线来源或哈希、回合上限、地图与座位、陪练、是否固定搜索量、触发和验证命令。把逐局原始数据与结论一起归档，例子见 [实验总表](output/experiments/README.md)。

## 4. 冻结版本并跑正式挑战

Python 传入可独立加载的策略文件，C++ 传入策略头文件，并把所需辅助头文件放在同一目录。版本名全局唯一；重新测试采用新名字。下面以仓库已有策略作为命令示例，执行实际实验时替换为要验证的源码和新随机套件种子。

```sh
python work/s60/league.py --evaluate-only --suite-seed 2077312301 --jobs 2 Python-Example output/strategy_macro.py
```

这会冻结候选，并与六个现役组成七版本单循环。从套件种子抽取三个不同地图种子，分别生成齿状风场、交错窄门和嵌套围室的 41×41 地图，每局 600 回合。同一用例双方各坐一次两个座位。每个版本 36 局，总计 126 局。公开规则见 [六强评测规则](output/bot_league/评测规则.md)。

完成后会留下 `Python-Example.jsonl` 及 `Python-Example.meta.json`，后者记录现役阵容、版本快照哈希、种子和日志哈希。评测失败或中断时保留原榜单和已写入的诊断数据，排查原因后用新版本名重跑。多个候选可以共用现役自循环做初步比较。第一位入榜后，重新对更新后的六强结算下一位候选。

## 5. 校验、更新与归档

```sh
python work/s60/league.py --publish-evaluation Python-Example
git diff --check
git status --short
```

发布入口在联赛锁内校验现役阵容、冻结源码和日志哈希，并从种子重新生成应有的赛程，检查是否有重复、缺失、异常或未结束的对局。按胜局降序排名，同胜局现役优先，再按累计净分排序。候选进入前六时才替换榜单。当前阵容变化后使用该阵容重测，已有日志保留供复盘。

发布后确认 `active`、榜单指向的 `match_log` 和冻结源码一致。实验说明写明改动、赛果、耗时、成绩归因及最终决定。提交时保留代码、实验说明、逐局结果和需要的榜单更新，按本次任务要求处理推送或合并。
