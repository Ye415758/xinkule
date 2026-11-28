# 2026-11-28 光点 Bot 实验记录

每个对照使用相同地图、陪练、回合数和座位。表中的胜场是基线与候选分别对同一陪练所得，净分变化是各配对的终局分差变化之和。

| 改动 | 对照与地图边长 | 胜场变化 | 配对净分变化 |
| --- | --- | --- | ---: |
| 重占近期失地时降低路线估值 | Python-leading，boxer，21、32、48 | 5/6 → 4/6 | −2407 |
| 按地图尺寸采样长矩形 | Python-leading，boxer，21、32、48、64 | 7/8 → 7/8 | +2733 |
| 按地图尺寸采样长矩形 | Python-leading，pressure-rival，32、48、64 | 3/6 → 2/6 | −914 |
| 按地图尺寸采样长矩形 | Python-leading，forcing-rival，32、48、64 | 2/6 → 3/6 | +264 |
| 跳过互不干涉的重复战术推演 | Python-leading，boxer，63、64、65、100 | 4/8 → 3/8 | −8 |
| 用位图推进对手可达范围 | Python-leading，boxer，48、65、100 | 0/6 → 2/6 | +1014 |
| 用位图推进对手可达范围 | Python-Fast，pressure-rival，65、100 | 0/4 → 1/4 | +1900 |
| 对手逼近描线时优先安全闭圈 | Python-Fast，pressure-rival 与 forcing-rival，32、48 | 3/8 → 4/8 | +409 |
| 对手逼近描线时优先安全闭圈 | Python-Fast，相同陪练，留出地图 39、64 | 4/8 → 5/8 | +597 |

安全闭圈在开发集令死亡次数从 6 降至 3，在留出集总死亡次数相同。留出集多赢的一局来自 64×64 的 forcing-rival 对局。

位图版本与逐格搜索的 1,400 次可达范围比较完全一致。100×100 对 boxer 的两个座位中，位图版本的单回合决策 P95 是 60.4 和 61.2 毫秒，基线是 89.0 和 96.1 毫秒。两局都在第 50 回合领先 87 分，第 100 回合落后 83 分，最终分别落后 107 和 281 分。两局都零死亡，25 回合后仍保有全部可采样占领格。这组地图的下一项实验应针对第 50 至 200 回合的扩张速度，比较能否提前匹配或干扰对手的早期大圈。

六强资格方面，Python-Fast 在第一轮拿到 23 胜 13 负，超过该轮末位的 1 胜。Python-Wave 在第二轮拿到 20 胜 16 负，超过该轮末位的 8 胜。第二轮的 Python-leading、Python-Fast 和 Python-Wave 的总胜负及净分相同。两轮各完成了 126 局，使用相同的 25×25、31×31、37×37 随机地图，源码和逐局记录见 [联赛目录](../bot_league)。

Python-Escape 用新随机种子 `20261128` 完成第三轮 126 局，地图边长为 27、32、37。它以 22 胜 14 负排名第一，原榜内三个 Python 版本各 18 胜 18 负。Python-Escape 分别以 4 比 2 赢得与这三个版本的直接对抗。它在本轮参加的 36 局中没有单次决策超过 200 毫秒。

这些数据来自本地参考引擎。Python 规划受实际时钟预算约束，机器负载会影响搜索范围和逐局比分。耗时栏记录策略调用时间，正式比赛还要计入 HTTP 往返。

## 开局试探与中局推进对照

基线为六强榜中冻结的 `Python-Escape`。每个候选分别与基线对阵同一陪练，使用同地图、同回合上限、同座位。陪练包括大框扩张的 `boxer`、两种追击型策略 `pressure-rival` 和 `forcing-rival`，以及偏向频繁收圈的 `greedy`。筛选在 21×21 和 32×32 的存档地图上各交换座位，策略按 600 回合规划，统一在第 160 回合截取。表中前四行是截取时按本地引擎判定的胜局数。每个候选有 16 场配对，四个候选共用 16 场基线对局。

| 候选 | 基线 → 候选胜局 | 配对累计净分变化 | 观察与决定 |
| --- | ---: | ---: | --- |
| 开局自适应 | 11 → 10 | −309 | 近处追击信号和反侧偏好改变 32 次候选路线选择。第 50 回合净分差 −3，第 100 回合 −135。此次选线规则不启用。 |
| 诱攻与对撞 | 11 → 12 | +93 | 10 次选中带短圈退路的试探，没有强制对撞触发。进入留出对照。 |
| 中线短圈 | 11 → 8 | −476 | 加权改变 21 次候选路线选择。第 100 回合净分差 +117，随后回落。此次短圈奖励不启用。 |
| 主动坠落反打 | 11 → 11 | 0 | 两次达到搜索门槛，都未证明主动坠落后可以在对手闭圈前完成断线。策略在这批实战中没有选择主动坠落。 |
| 诱攻与对撞，600 回合留出测试 | 11 → 10 | −227 | 29×29 和 41×41 的新种子，16 场配对。第 450 回合累计净分差 +607，终局反转。三次选中试探路线，没有强制对撞触发。此次诱攻规则不启用。 |

各候选在上述对局中均无单回合本地决策超过 200 毫秒。记录包含首圈闭合时点、从对方出生点量出的领地前沿、阶段比分、断线和坠落次数，以及新占格 25 和 50 回合后的保有统计。路线触发计数记录候选选线阶段的改选，接下来仍可被即时战术覆盖。实验用前 70 回合作为开局观察窗口，按方向和距离近似识别逼线。常规选线按整回合保守估算风险，对撞和主动坠落则调用参考引擎逐步结算。主动坠落搜索有深度和耗时上限。用例验证了重启踩线及对手能先闭圈时的否决，但这批对局没有验证实战收益。

保留四个候选作为可复现实验。此次没有候选达到晋级条件，因此保留当前推荐与六强榜。逐局数据见 [筛选记录](matchup-screen.jsonl) 和 [留出记录](matchup-bait-holdout.jsonl)。

在 `light-bot/` 下运行：

```sh
python work/s60/verify_matchup.py
python work/s60/matchup_benchmark.py --turns 160 --jobs 2 --out /tmp/matchup-screen.jsonl
python work/s60/matchup_benchmark.py --cases holdout --variants bait --jobs 2 --out /tmp/matchup-bait-holdout.jsonl
python work/s60/matchup_benchmark.py --variants bait --export /tmp/strategy_bait.py
```

## 首圈诱攻、双闭圈、描线时序与守领先

沿用冻结的 `Python-Escape` 基线，与 `boxer`、`pressure-rival` 和 `forcing-rival` 在同地图、同座位比较。四项各自启用。首批在 21×21 和 32×32 地图完成 60 局。随后在未参与调参的 35×35 和 41×41 新地图上，复测三个首批增加胜局的候选，共 48 局。所有主对照均打满 600 回合。每一组候选有 12 场配对。

四项实现和验证用例如下：

- **首圈诱攻**只允许改变一次首圈起手。长路线必须比原计划至少多 5 净分，且同方向有较短的安全退路。下一回合重新评估长路线，首圈闭合或坠落后回到基线逻辑。试探与对撞分开，本轮不启用强制对撞。
- **双闭圈估值**只给最高分的几条安全路线多看一圈。按第一圈实际落点和朝向、预计领地、对手可达区，搜索最多 8 回合的短圈，将其收益作为有限的加分。第二圈使用投影棋盘。
- **描线时序**只重新检查少量高收益路线。沿合法方向推进对手可移动的位置，按风场两步分别比对描线生成、清除及碰撞。仍对相邻和互换位置采取保守判断。推演未包含对手途中主动坠落后重启及未来闭圈导致的领地变化。
- **守领先**在最后 200 回合中，针对已暴露且潜在净分足够的对手长线，比较当前及下一回合的双向回应。用参考引擎结算，只在可保住生存且最差分差能明显改善时改走。此实现关注最迟下一回合兑现的威胁。

复跑命令，在 `light-bot/` 下运行：

```sh
python work/s60/verify_continuation.py
python work/s60/matchup_benchmark.py --variants first-circle two-circles trail-timing protect-lead --opponents boxer pressure-rival forcing-rival --jobs 2 --out /tmp/continuation-full.jsonl
python work/s60/matchup_benchmark.py --cases fresh --variants two-circles trail-timing protect-lead --opponents boxer pressure-rival forcing-rival --jobs 2 --out /tmp/continuation-holdout.jsonl
python work/s60/continuation_replay.py fork --out /tmp/continuation-probe-forks.jsonl
python work/s60/continuation_replay.py fork --probe-extra-slack 1.5 --out /tmp/continuation-probe-relaxed.jsonl
python work/s60/continuation_replay.py reversal --out /tmp/continuation-reversal-replay.jsonl
python work/s60/continuation_replay.py defense --out /tmp/continuation-defense-forks.jsonl
```

### 对照结果

| 候选 | 21×21／32×32 胜局与净分变化 | 35×35／41×41 留出胜局与净分变化 |
| --- | --- | --- |
| 首圈诱攻 | 7 → 7，0；0 次触发 | 按局面分叉检查，见下 |
| 双闭圈估值 | 7 → 9，−345；99 次路线重选 | 11 → 6，−3241；81 次路线重选 |
| 描线时序 | 7 → 8，+148；13 次路线重选 | 11 → 9，−426；4 次路线重选 |
| 守领先 | 7 → 8，−317；20 次动作覆盖 | 11 → 7，−916；120 次进入评估，0 次动作覆盖 |

胜局列为相同配置下基线与候选各自的胜局，净分为所有配对终局分差变化之和。路线重选发生在候选评分阶段，后续即时战术仍可覆盖。主对照中四个候选均未出现单回合本地决策超过 200 毫秒。守领先的最高单回合耗时约 115.5 毫秒。

严格首圈条件在四张地图与三个陪练的 24 个开局检查中未找到可分叉的起手。保持短圈安全门槛与长圈最低收益，放宽短圈与基线估值的容许差额后，得到 3 个同状态分叉，均从第 1 回合开始。其中对 `boxer` 的一局首圈由第 12 回合积累 21 分变成第 14 回合积累 27 分，终局胜差却从 +424 降到 +380。其余两局首圈和终局比分相同。此门槛仍作为诊断保留。

两场历史翻盘的逐回合复跑定位到了大闭圈。对 `pressure-rival` 的第 479 回合，领先从 +249 降到 +79，随后第 513 回合由 +68 变为 −12。对 `forcing-rival` 的第 600 回合，对手闭圈使领先从 +196 变成 −23。从第 401 回合分叉接入守领先时，这两局都未触发动作覆盖。分叉中的终局差别不能归因于守势动作，现有策略按实际时间截断搜索，运行时长可改变搜索结果。

四项均留在实验代码。双闭圈与守领先的本版不启用，时序版暂不晋级，首圈严格版条件过窄。现役推荐和六强榜保持原版本。

逐局记录见 [首批](continuation-full.jsonl)、[留出](continuation-holdout.jsonl)、[首圈严格分叉](continuation-probe-forks.jsonl)、[放宽分叉](continuation-probe-relaxed.jsonl)、[翻盘复跑](continuation-reversal-replay.jsonl) 和 [守势分叉](continuation-defense-forks.jsonl)。

时序版另在两张留出地图上单独对 `pressure-rival` 交换座位，双方禁用墙钟截断、保留搜索展开上限。基线 3 胜，时序版 2 胜，累计净分差 −248，触发 1 次路线重选。这个诊断仅覆盖 4 场配对，不计入主对照。见 [固定搜索量诊断](continuation-timing-fixed-search.jsonl)。

```sh
python work/s60/matchup_benchmark.py --cases fresh --variants trail-timing --opponents pressure-rival --fixed-search --jobs 2 --out /tmp/continuation-timing-fixed-search.jsonl
```

## 六强更新

使用随机套件 `2026112809` 的 25×25、28×28、40×40 地图。先发布诱攻版的完整挑战，`Python-Bait` 以 22 胜 14 负取代 `S60-original`。补打 `Python-Bait` 与 `Python-Frontier` 的 6 局，诱攻版以 4 比 2 胜出。再按更新后的六强结算中线短圈版挑战，`Python-Frontier` 以 20 胜 16 负取代 `Python-Escape`。两轮均按原联赛程序校验 126 局并计算排名。

逐局结果见 [诱攻版挑战](../bot_league/Python-Bait.jsonl) 和 [中线短圈版挑战](../bot_league/Python-Frontier.jsonl)。

## 折线闭圈、诱攻配合短圈与提前断线

三个候选以冻结的诱攻策略为起点：

- `Python-Bait-Bends` 保留原有路线搜索，另按首个方向保留少量短折线路径，最多搜索 9 回合。候选沿用原来的闭圈净分和风险评估。
- `Python-Bait-Frontier` 在前 70 回合沿用诱攻规则，随后启用中线短圈的估值。两个规则以相同的即时战术作为兜底。
- `Python-Bait-Defense` 在领先且对手已画长线时，寻找最早还有 4–8 回合可完成的大闭圈。模拟若干候选返程，仅在现有敌方描线上有一段能安全提前踩到时改走。预测使用静态领地，移动考虑朝向与风场。返程下界故意允许对手忽略自身描线，因此可能过滤一部分实际可防的局面。

先在此前的 25×25、40×40 地图上对 `S53` 双向复跑，并保存每步指令及闭合和坠落事件。四局里原版 1 胜，折线版 2 胜，诱攻加短圈版 4 胜，提前断线版 2 胜。提前断线版在这批复跑中识别到两次大闭圈威胁，均未改走。因此它多赢的一局无法归因于提前断线，仍使用墙钟预算的搜索也可造成轨迹分歧。

新种子 `2026112917` 的随机联赛对照供入榜判断。每个候选与六个冻结现役分别交手 36 局。现役间的 90 局在同一套地图上打一次，由各轮共用。

```sh
python work/s60/verify_route_strategy.py
python work/s60/route_replay.py --out /tmp/route-s53-replay.jsonl
python work/s60/challenge_candidates.py --route-tests --seed 2026112917 --out /tmp/route-six-challenges.jsonl
```

逐局数据见 [S53 复跑](route-s53-replay.jsonl) 和 [六强挑战](route-six-challenges.jsonl)。

| 候选 | 对原六强 | 对 S53 | 按最新阵容结算 |
| --- | --- | --- | --- |
| 折线闭圈 | 25 胜 11 负 | 4–2 | 首轮第 1，取代 S53 |
| 诱攻加中线短圈 | 20 胜 16 负 | 4–2 | 补赛后 19 胜 17 负，第 3，取代原诱攻版 |
| 提前断线 | 14 胜 20 负 2 平 | 4–2 | 补赛后 13 胜 23 负，第 7 |

最终榜首为 `Python-Bait-Bends`，最新一轮 24 胜 12 负，对 `Python-Bait-Frontier` 战成 3–3。两份正式挑战日志各含 126 局。提前断线在初轮报出 65 次威胁，未找到符合安全条件的断线路线。四局历史复跑与初轮都没有实际覆盖行动，不能把胜负差异归因于提前断线。三种候选在初轮均未超过单回合 200 毫秒本地决策时间。

## 折线续接与中线短圈

在冻结的 `Python-Bait-Bends` 上分别测试安全路线续接、加入原中线短圈估值，以及两者同时启用。续接仅在当前回合实际选择了已评分且通过风险检查的新路线时生效。新旧路线首步相同且后续动作不同时，保存新路线的后半段。

30×30 纵向风场历史复跑记录每步指令。普通墙钟预算下，各次对局的搜索截止可能不同。再关闭双方的墙钟截断、保留搜索展开上限后，原版和续接版两席均为 −874、−1038 分，折线加短圈版和双改动版均为 −318、+578 分。这次复跑没有触发安全续接替换。固定搜索量仅用于归因，晋级对局继续使用正常时间预算。

独立对照使用 26×26 与 39×39 新地图，对冻结的 `Python-Frontier` 和不同打法的 `forcing-rival` 换边测试。与基线胜局相同且净分提高，或直接增加胜局，视为独立对照有正向结果。正式挑战使用独立种子 `2026113019`，每个候选对现役六强打 36 局，另共用现役之间的 90 局。晋级需同时通过独立对照与正式挑战。补赛若需要，也沿用正式挑战的地图和座位配置。

```sh
python work/s60/verify_route_commitment.py
python work/s60/bends_diagnostics.py replay --out /tmp/bends-next-replay.jsonl
python work/s60/bends_diagnostics.py replay --fixed-search --out /tmp/bends-next-fixed-replay.jsonl
python work/s60/bends_diagnostics.py screen --out /tmp/bends-next-screen.jsonl
python work/s60/challenge_candidates.py --bends-tests --seed 2026113019 --out /tmp/bends-next-challenges.jsonl
```

| 候选 | 独立对照胜局（基线 → 候选） | 正式挑战 | 决定 |
| --- | ---: | ---: | --- |
| 安全路线续接 | 3 → 4 | 18 胜 18 负，第 5 | 36 局中零次续接替换，成绩差异无法归因于新功能 |
| 折线加中线短圈 | 3 → 5 | 11 胜 25 负，第 7 | 独立对照收益未在正式挑战复现 |
| 双改动 | 3 → 6 | 12 胜 24 负，第 7 | 同样零次续接替换，且未进前六 |

正式随机用例为 25×25 纵向风场 600 回合、32×32 原生风场 800 回合、35×35 原生风场 600 回合。各候选均无单回合本地决策超过 200 毫秒。现役六强保留。新路线续接通过构造用例，本轮对局没有验证其实战收益。

结果见 [历史复跑](bends-next-replay.jsonl)、[固定搜索量复跑](bends-next-fixed-replay.jsonl)、[独立对照](bends-next-screen.jsonl) 和 [正式挑战](bends-next-challenges.jsonl)。

## 缺口、风场结算和领地保有

对照为冻结的 `Python-Bait-Bends`。先复跑 25×25 扩张落后和 35×35 领先逆转的两场历史局，再在 29×29、39×39 新图上对 `Python-Frontier` 与 `forcing-rival` 换座。前八项分别测试。34×34、41×41 的留出组复测保有评分、局部描线时序和关闭诱攻。所有这些对局均为 600 回合。记录出现的候选、实际选线，以及沿计划执行期间完成的闭合。

| 改动 | 新图筛选胜场（基线 → 候选） | 配对累计净分变化 | 触发和留出结果 |
| --- | ---: | ---: | --- |
| 单格缺口引导 | 3 → 2 | +165 | 发现 144 条额外路线，零次入选 |
| 风场闭合安全复算 | 3 → 1 | −34 | 验证 9 次，零次否决或改走 |
| 领地保有评分 | 3 → 5 | +1623 | 57 次选线、30 次沿计划闭合；留出 1 → 1，+1375 |
| 局部风场描线时序 | 3 → 4 | +930 | 1 次选线；留出 1 → 1，+97，2 次选线、1 次闭合 |
| 同一步同步闭合 | 3 → 1 | −193 | 零次实战改走 |
| 先夺对手返程点 | 3 → 1 | −173 | 零次实战改走 |
| 安全路线续接 | 3 → 3 | +195 | 零次实际替换 |
| 关闭开局诱攻 | 3 → 4 | +437 | 留出 1 → 4，+4897 |

保有评分用对手近期可达、且未被己方领地夹护的新增格估计风险。本轮实现不展开完整的对手反抢计划。新图上的 25 回合保有比率提高，留出图上保有格总量提高，但保有比率略降。两批净分收益不能单独证明减少了反抢。缺口版仅验证单格封口。风场闭合版用参考引擎检查短路线闭合与生存，未为每个预期得分变化重新估值。同步闭合和夺返程点先通过构造局面，再进对照。固定搜索量复跑中，风场安全复算、同步闭合、先夺返程点和续接四种策略均与基线同比分，未产生动作覆盖。普通墙钟对局中，零覆盖版本的比分差异不能归因于策略规则。

```sh
python work/s60/verify_rule_strategy.py
python work/s60/rule_benchmark.py history --out /tmp/rules-history.jsonl
python work/s60/rule_benchmark.py fresh --out /tmp/rules-fresh.jsonl
python work/s60/rule_benchmark.py holdout --variants retention wind-timing no-bait --out /tmp/rules-holdout.jsonl
python work/s60/rule_benchmark.py history --fixed-search --variants sync-close steal-landing wind-close continuity --out /tmp/rules-fixed-history.jsonl
python work/s60/challenge_candidates.py --rule-tests --seed 20261127367 --out /tmp/rules-six.jsonl
```

六强挑战用种子 `20261127367`，共 162 局（90 局现役互打，两项各 36 局挑战）。关闭诱攻版 24 胜 12 负，独立挑战第 1，对榜首 4–2。领地保有版 20 胜 16 负，独立挑战第 2，对榜首 2–4，266 次实际选线，146 次沿计划闭合。两个候选没有互打，正式榜单未发布。两者都没有单回合本地决策超过 200 毫秒。

各组见 [普通复盘](rules-history.jsonl)、[首轮新图](rules-fresh.jsonl)、[独立留出图](rules-holdout.jsonl)、[固定搜索量复盘](rules-fixed-history.jsonl)、[具体路线与已执行动作](rules-route-trace.jsonl) 和 [六强挑战](rules-six.jsonl)。

补打两候选的 6 局后，关闭诱攻版与领地保有版战成 3–3。关闭诱攻版先以 24 胜 12 负入榜，取代 `Python-Fast`；领地保有版随后以 19 胜 17 负入榜，取代 `Python-Wave`。最终关闭诱攻版与原榜首同为 23 胜 13 负，累计净分 +5049 对 +4890，关闭诱攻版排名第 1。补赛见 [直接交手](rules-promotion.jsonl)，完整赛果和校验凭据见联赛目录。

## 单核、1 GiB 地址空间下的 Python 与 C++ 对照

Linux 上将整个跑分进程树绑定一个逻辑 CPU，限制每个进程地址空间为 1 GiB。两方共享该核心，比赛串行。进程内 Python 调用与 C++ 驱动管道往返都从本地 Bot 调用入口计时，未经过 HTTP。测试模型也没有施加整个容器共享的 1 GiB 内存上限。

冻结的 `Python-Bends-NoBait` 与只把对手可达搜索换成 C++ 的混合版，450 组可达掩码和各格最早距离完全相同。在 21、33、41 三张图上关闭墙钟截断后，两版的 450 步实战走法也一致。队列搜索模块的 P95 提速约 5.6–15.5 倍。正常预算下，共进行 30 局，三张图各换座。

| 对局 | 首方战绩 |
| --- | --- |
| Python 对 S53 | 3 胜 3 负 |
| 混合版对 S53 | 3 胜 3 负 |
| Python 对 S60-original | 2 胜 4 负 |
| 混合版对 S60-original | 2 胜 4 负 |
| Python 对混合版 | 3 胜 3 负 |

逐局延迟分位数取中位。Python 的 P95/P99 为 9.11/11.73 ms，混合版为 7.30/9.89 ms。两者的最大本地调用耗时分别为 58.58/27.15 ms。S53 的 P95/P99 为 0.84/1.16 ms，S60-original 为 0.98/1.38 ms。这两个 C++ 版本是不同策略。全程无超过 200 ms 的调用。C++ 子进程峰值驻留内存约 2.8 MiB；Python 跑分进程峰值约 116 MiB，包含参考引擎、双方 Python 策略和缓存，不能作为 Python Bot 的单独内存。

另以 450 组可达掩码与最快返程距离核对 `Python-Wave` 的位图搜索。依次在 21、33、41、65、100 棋盘测得 C++ 混合接口 P95 为 64、152、201、409、746 微秒，Python 位图为 112、136、160、206、428 微秒。该对照的输出是当前策略所需的累计可达掩码与最快返程距离。它没有改变现役 Bot，也未进行整局对战。

本轮保留 Python 榜首。C++ 整体延迟较低的观测来自历史策略，单独替换可达搜索降低了榜首的调用延迟，尚未增加胜局。可达搜索值得优先测试 Python 位图替换，整套策略移植仍需单独评估。见 [单核实战数据](hardware-1core.jsonl) 和 [位图搜索对照](hardware-wave-kernel.jsonl)。

```sh
cpu=$(awk '/^Cpus_allowed_list:/ {print $2}' /proc/self/status | cut -d, -f1 | cut -d- -f1)
taskset -c "$cpu" prlimit --as=1073741824:1073741824 -- python work/s60/hardware_benchmark.py --out /tmp/hardware-1core.jsonl
taskset -c "$cpu" prlimit --as=1073741824:1073741824 -- python work/s60/hardware_benchmark.py --wave-kernel-only --out /tmp/hardware-wave-kernel.jsonl
```

## 无诱攻折线版的中残局与搜索优化

以冻结的 `Python-Bends-NoBait` 为对照。保有候选沿用 `Retain` 的估值，关闭诱攻。闭圈竞速候选在第 70 回合以后、对手已有至少 8 格描线时，搜索有限数量的短期闭圈，比较我方安全候选和对手可能闭圈后的净分。评分考虑先后及可能的反抢位置。同回合闭圈按同时闭合近似估计，正式对局仍由参考引擎按移动步结算。位图候选仅替换对手可达搜索，固定搜索量下核对累计可达范围、可影响截击的最早返程时间与实际指令。

比赛规格组使用每局 600 回合、41×41、原生风场。每种方案分别对 `Python-Bait-Frontier`、`boxer` 和 `forcing-rival` 换座，对照四种诱攻和保有组合，同时测试闭圈竞速及位图候选。开发组两张图，独立组另三张图。单核测试使用两个独立组种子，双方共享一个逻辑核，每进程地址空间上限 1 GiB，统计本地策略调用和包含局面准备的入口耗时。

```sh
python work/s60/next_benchmark.py verify --out /tmp/next-wave-equivalence.jsonl
python work/s60/next_benchmark.py development --out /tmp/next-development.jsonl
python work/s60/next_benchmark.py holdout --out /tmp/next-holdout.jsonl
python work/s60/next_forks.py --out /tmp/next-forks.jsonl
(ulimit -v 1048576 && taskset -c 0 python work/s60/next_benchmark.py single-core --jobs 1 --out /tmp/next-single-core.jsonl)
python work/s60/next_league.py Python-NoBait-Retain Python-NoBait-CloseRace Python-NoBait-Wave
```

联赛挑战沿用现役榜单套件，核验已有对局的日志、冻结源码哈希和赛程，再补打每个候选对六强的 36 局。每个候选的 126 局独立归档，可走原发布入口校验。若更换阵容，下一位候选与新入榜版本的直接对局必须补齐。

| 版本 | 开发组胜场 / 12 | 开发组累计净分 | 独立组胜场 / 18 | 独立组累计净分 |
| --- | ---: | ---: | ---: | ---: |
| Python-Bends-NoBait | 11 | +4906 | 14 | +6490 |
| Python-Bait-Bends | 11 | +4906 | 15 | +6314 |
| Python-Bends-Retain | 9 | +2301 | 14 | +5244 |
| Python-NoBait-Retain | 9 | +2301 | 16 | +5568 |
| Python-NoBait-CloseRace | 10 | +5095 | 15 | +8862 |
| Python-NoBait-Wave | 11 | +4906 | 14 | +6490 |

关闭诱攻的保有版在独立组较榜首多赢两局，累计净分少 922。它在独立组实际选中保有路线 70 次，其中 49 次沿计划闭合。闭圈竞速版在三张独立地图的净分均有提升，共改走 43 次，较榜首多赢一局。位图版通过 450 组可达范围与最早返程的比对、450 回合固定搜索指令比对，两组整局测试的 30 局终局比分均与对照相同。

见 [开发组逐局结果](next-development.jsonl)、[独立组逐局结果](next-holdout.jsonl) 和 [位图等价检查](next-wave-equivalence.jsonl)。

### 固定搜索量分叉

从冻结策略重跑三场历史对局，三场终局均与存档一致。用这些重跑指令恢复棋盘和双方原策略记忆，在四个时间点换入闭圈竞速策略，让对手重新规划。

| 历史日志行号 | 开始分叉的回合 | 榜首终局净分 | 闭圈竞速版终局净分 |
| --- | ---: | ---: | ---: |
| 101 | 275 | −114 | +68 |
| 107 | 515 | −137 | −13 |
| 107 | 550 | −137 | −232 |
| 108 | 425 | +281 | −222 |

第 107 行提早介入缩小了亏损，较晚介入扩大了亏损。第 108 行原先获胜，竞速版四次改走后落败。后者保留为回防机会成本的反例。见 [分叉结果](next-forks.jsonl)。

### 六强发布

| 候选 | 对原六强战绩 | 累计净分 | 决定 |
| --- | ---: | ---: | --- |
| Python-NoBait-Retain | 24 胜 12 负 | +3425 | 先入榜，替代 Python-leading |
| Python-NoBait-CloseRace | 23 胜 13 负 | +4212 | 补赛后入榜，替代 Python-Bait-Frontier |
| Python-NoBait-Wave | 22 胜 14 负 | +3859 | 留作性能候选 |

无诱攻保有版先以 24 胜入榜，与闭圈竞速版补打三张同套件地图的双座位比赛，以 4 比 2 胜出。最终榜单中，保有版 22 胜排名第一，竞速版 20 胜排名第三。竞速版累计净分 +3047，同为 20 胜的 `Python-Bait-Bends` 按现役优先规则排名第二。位图版与榜首原版对五个共同对手的 30 局逐局比分、胜负和检查点一致，性能结果单独归档。正式对局均无本地决策超过 200 ms。

见 [保有版首轮联赛](../bot_league/Python-NoBait-Retain.jsonl)、[竞速版首轮联赛](../bot_league/Python-NoBait-CloseRace-vs-old-six.jsonl)、[位图版首轮联赛](../bot_league/Python-NoBait-Wave.jsonl)、[补赛后联赛](../bot_league/Python-NoBait-CloseRace.jsonl) 和 [最终六强榜](../bot_league/standings.json)。

### 单核性能

两张 41×41 地图共 20 局。两版各对 `boxer` 取得 4 胜，对 `forcing-rival` 各取得 2 胜 2 负，与同一陪练对局的终局比分逐局相同。两版直接交手 2 比 2，累计净分相同。

| 版本 | 逐局 P95 的中位数 | 逐局 P99 的中位数 | 最大本地调用耗时 | 超过 200 ms |
| --- | ---: | ---: | ---: | ---: |
| Python-Bends-NoBait | 9.58 ms | 13.63 ms | 24.61 ms | 0 |
| Python-NoBait-Wave | 7.50 ms | 11.25 ms | 25.65 ms | 0 |

位图版 P95 降低约 22%，P99 降低约 17%。该测试包含策略入口的局面准备，采用进程内调用和每进程地址空间限制。比赛平台的 HTTP 往返及容器内存上限需另行测量。见 [单核逐局结果](next-single-core.jsonl)。

## Match-214 大圈陪练与独立策略对照

对手 `Python-Match214-Proxy` 从库内 `output/strategy.py` 导出，沿用参考规则和精确圈地计分。搜索视野扩大至 42 回合，优先生成较长的直线段，闭合估值偏向约 34 回合的高收益路线。模型由历史摘要启发。没有人为等待到第 60 回合、设置速度档或填充耗时。风场速度由地图规则决定。历史 `run-659.1.json`、`run-660.1.json` 未随仓库提供，测试使用十进制种子 225037 生成 41×41 原生风场图，以及另外两张 41×41 图。原图是否与生成地图相同无法核对。S53、S54 和 S60-original 是仓库冻结的历史陪练，独立于 team097 的身份推定。

| 独立候选 | 相对 `Python-Bends-NoBait` 的改动 |
| --- | --- |
| Defense | 只打开原有 `long-defense`，保留其领先、剩余回合和抢断窗口要求 |
| Zone | 对手至少有 3 格描线时，把外接矩形向四边扩 1 格，按未来路径穿过的格数扣分，单条路线最多扣 2.0 |
| Gradient | 第 200–500 回合且落后超过 60 分时，把谨慎系数改成 0.10 |
| Expansion | 第 200–500 回合且本象限已占至少 68% 可用格时，重估留在原地的缓存路线，给进入其他象限且尚未占领的格子加分 |

区域估值对缓存路线和新路线使用同一套逻辑，计入风场第二步所经过的格。二次扩张仍走原有战术安全筛选，换区需要搜索能给出可用路线。实验保留候选真实触发计数、终局净分和本地决策耗时。参考引擎 `close.gain` 是新获得格子面值之和，独立对照另记录按回合实得格数，后者来自双方当回合所有结算后的归属变化。

```sh
python work/s60/match214_benchmark.py profile --out /tmp/match214-large-loop.jsonl
python work/s60/match214_benchmark.py screen --out /tmp/match214-screen.jsonl
python work/s60/match214_benchmark.py holdout --out /tmp/match214-holdout.jsonl
python work/s60/match214_benchmark.py formal --candidates Python-Match214-Proxy
```

陪练画像组为三张 41×41 地图对现役六强换座。单项筛选使用 32×32、39×39 对三个冻结 C++ 版本换座，并和大圈陪练在同两张图及生成的 225037 地图上换座。留出组再用四张独立的 41×41 地图。每局均为 600 回合。

### 陪练画像

| 现役对手 | 大圈陪练战绩 |
| --- | ---: |
| Python-NoBait-Retain | 3 胜 3 负 |
| Python-Bait-Bends | 4 胜 2 负 |
| Python-NoBait-CloseRace | 3 胜 3 负 |
| Python-Bends-NoBait | 4 胜 2 负 |
| Python-Frontier | 1 胜 5 负 |
| Python-Bends-Retain | 5 胜 1 负 |
| 合计 | 20 胜 16 负 |

逐图为 3–9、9–3、8–4。平均每局闭合 19.8 次，相邻闭合平均相隔 30.5 回合。首圈中位数为第 24 回合。闭合事件加权收益均值为 76.3，达到 150 的有 63 次，达到 450 的有 6 次，最大 730。逐局本地决策中位数再取中位为 8.69 ms，逐局 P95 再取中位为 14.84 ms。这些统计表明陪练产生了大圈压力，同时首圈节奏明显早于历史摘要。见 [36 局画像](match214-large-loop.jsonl)。

留出组另用 20 局陪练轨迹重放指令，校验终局比分并抽取速度与领地归属。速度切换中位数为 6 次。陪练闭合回合新增归属至少 150 格的记录有 16 条，单回合最大 622 格。计数取回合结束后的净新增归属，同回合双方闭合时可能含结算先后的影响。

### 独立策略结果

| 候选 | 筛选胜场 / 18 | 筛选累计净分 | 留出胜场 / 8 | 留出累计净分 |
| --- | ---: | ---: | ---: | ---: |
| Python-Bends-NoBait | 11 | +327 | 4 | −77 |
| Defense | 11 | −974 | 2 | −2985 |
| Zone | 11 | +163 | 5 | +307 |
| Gradient | 9 | −494 | 3 | −981 |
| Expansion | 6 | −1307 | 2 | −63 |

`long-defense` 两组共识别 40 次危险闭合，实际抢断为零。筛选中有一次本地决策耗时超过 200 ms。Zone 在留出组多赢一局，新增胜场来自历史 C++ 陪练。对大圈陪练的筛选和留出胜场与对照相同，累计净分变化分别为 −897 和 +78。Gradient 和 Expansion 未增加留出胜场。单项没有出现两款可组合的正向候选，组合全量对战未启动。

用种子 225037 生成的对照在第 407 和 500 回合附近未出现历史摘要所述的两次大收割，原局的抢断或撤离效果无法从这些对局判断。见 [90 局筛选](match214-screen.jsonl) 和 [40 局独立留出](match214-holdout.jsonl)。

### 正式挑战与六强

| 候选与阵容 | 战绩 | 结论 |
| --- | ---: | --- |
| 大圈陪练对原六强 | 13 胜 23 负 | 第 7 |
| Zone 对原六强 | 18 胜 18 负 | 第 5，替换 Python-Frontier |
| 大圈陪练对新六强 | 15 胜 21 负 | 第 7，同为 15 胜时现役优先 |

Zone 对原版 `Python-Bends-NoBait` 3 比 3，对 `Python-Frontier` 5 比 1。新阵容补打 Zone 与大圈陪练的 6 局，双方 3 比 3。按现行发布规则，陪练没有入榜，公布榜单采用 Zone 晋级时完整评估的比分。每轮均通过 126 局赛程与冻结源码、日志哈希校验。见 [陪练对原六强](../bot_league/Python-Match214-Proxy-vs-old-six.jsonl)、[Zone 挑战](../bot_league/Python-Match214-Zone.jsonl)、[陪练对新六强](../bot_league/Python-Match214-Proxy.jsonl) 和 [最终榜单](../bot_league/standings.json)。


## 统一测试尺寸

新比赛与算法对照统一使用 41×41。固定对照默认读 [六张独立地图](../test_maps/)，可按地图 ID 选择子集。初版 41×41 正式套件使用三张原生风场图，双座位，每局 600 回合。历史实验记录原来的地图和回合数。原局复跑依照对应历史日志或复盘脚本。

## 大圈、中央争夺和逐方向比较

本轮冻结 `Python-Bends-Retain` 为对照，单独测试三种改动。延续同一执行逻辑的追击等即时战术，记录候选最后是否实际改变首步。两张固定地图用于开发组，另外四张用于留出组。各图均为 41×41 原生风场、每局 600 回合。两组共 192 局。每种候选和同一冻结基线都对四种陪练在每张图上交换座位。

| 策略 | 实现 |
| --- | --- |
| Python-Diverse-Routes | 按首方向分别给至少 15 回合的长圈留候选名额。优先比较风险折价后的大闭合。对通过原有安全筛选的长圈加有限估值奖励 |
| Python-Precise-Risk | 复用风场子步时序检查。在保守可达掩码命中时，复核少量高收益圈在实际描线写入至闭合期间是否遭遇可能扫线。保留原有时序筛选与回防门槛 |
| Python-Directional-Reply | 每四回合评估短名单。在同一最多 22 回合的窗口，对高收益闭圈、最早闭圈和能找到的切旧线回应执行参考引擎分叉。可比较安全的领地内换位。预算耗尽时沿用原路线 |

大圈陪练复用冻结的 Match-214 代理。新增的中央陪练根据我方是否远离中线调整中央、反涂估值。内场锚点陪练奖励朝中线的闭合和连接已有领地的描线。两者沿用同一长圈搜索器。主动切线陪练沿用 `forcing-rival`。

日志记录第 100、150、200、450、600 回合净分、坠落、超过 50 回合的旧地被夺、对手单回合闭合造成的最大净分下跌及实际选中路线计数。闭合和丢地统计用本次对局录到的指令重算，并校验终局比分。长圈候选计数可以包含同回合的多条路线。配对胜局和净分变化均以同图同对手同座位为比较单位。

```sh
python work/s60/directional_benchmark.py --export-dir /tmp/directional-bots
python work/s60/directional_benchmark.py --suite development --out /tmp/directional-development.jsonl
python work/s60/directional_benchmark.py --suite holdout --out /tmp/directional-holdout.jsonl
python work/s60/directional_forks.py --out /tmp/directional-forks.jsonl
```

### 开发与留出结果

| 策略 | 开发胜场 / 16 | 留出胜场 / 32 | 留出 t200 累计净分变化 | 留出终局累计净分变化 | 留出首步改变 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Python-Bends-Retain | 8 | 16 | 0 | 0 | 0 |
| Python-Diverse-Routes | 14 | 31 | +5575 | +31365 | 523 |
| Python-Precise-Risk | 10 | 18 | +822 | +1814 | 2 |
| Python-Directional-Reply | 14 | 27 | +4331 | +23953 | 81 |

长圈版在留出组将己方闭圈从 889 次降至 613 次，闭圈事件的平均新占面值从 70.6 增至 131.4。这个收益口径允许同一格重复易手，终局净分另算。该版对大圈、中央压制、内场锚点和主动切线陪练分别 7/8、8/8、8/8、8/8。精确风险版在留出组选线阶段重选 24 次，其中抢断、即时闭合与同首步计划会影响最终执行，记录的实际首步变化有 2 次。两项胜率差不能独立证明细步复核的收益。

组合进入另一批独立对照的条件是两个组都比基线多赢，留出累计净分为正，留出实际改变首步至少 10 次，且至少对两种陪练的累计净分改善。符合条件的长圈版和逐方向版各自及组合在两张独立 41×41 地图对不同陪练双座位复测。见 [开发组](directional-development.jsonl) 和 [留出组](directional-holdout.jsonl)。

### 同前缀分叉

两边共享同一段指令和对应的策略缓存。分叉后双方分别重新决策，并固定搜索量。下表为分叉窗口末的我方净分，属于短窗口诊断。

| 复盘位置 | 窗口 | 原版 | 长圈候选 | 精确风险 | 逐方向 |
| --- | --- | ---: | ---: | ---: | ---: |
| 大圈陪练画像第 25 行 | 89–160 | +56 | +77 | +56 | +43 |
| 六强重测第 28 行，原败方 | 505–540 | −90 | −74 | −90 | −74 |
| 六强重测第 27 行，原胜方 | 505–540 | +90 | −428 | +90 | +188 |

长圈版在原胜方分叉上出现明显反例。大圈陪练的历史记录只保存了分数等摘要，本次重建的终局与旧记录不同。该分叉比较从本次重建前缀出发。另两个复跑的终局与各自原存档一致。详见 [三组分叉](directional-forks.jsonl)。

```sh
python work/s60/directional_benchmark.py --suite confirmation \
  --variants Python-Diverse-Routes Python-Directional-Reply combined \
  --combine Python-Diverse-Routes Python-Directional-Reply \
  --out /tmp/directional-confirmation.jsonl
```

### 组合与独立陪练复测

两张新图共 64 局。陪练为 `boxer`、`pressure-rival`、`greedy` 和冻结的 `Python-NoBait-CloseRace`。四个版本在每张图和每个对手上双座位对照。

| 策略 | 胜场 / 16 | 累计终局净分变化 | 逐局 P95 中位数 | 最大单回合耗时 |
| --- | ---: | ---: | ---: | ---: |
| Python-Bends-Retain | 14 | 0 | 10.66 ms | 31.64 ms |
| Python-Diverse-Routes | 16 | +6260 | 12.11 ms | 40.26 ms |
| Python-Directional-Reply | 15 | +3444 | 66.37 ms | 81.80 ms |
| Python-Directional-Combined | 15 | +5807 | 55.00 ms | 83.38 ms |

长圈单项在三组均增胜，适合作为优先参测候选。分叉反例和独立组的逐局最大反打幅度表明它仍会受到大圈反击。逐方向单项在独立组多赢一局，计算成本明显提高。两项叠加少赢一局且耗时高于长圈单项。精确风险保留为诊断候选，实际首步改变次数有限。全量 256 局采用本地参考引擎，实验没有更新正式榜单。这批测试没有使用外战原始回放。见 [组合和独立陪练逐局数据](directional-confirmation.jsonl)。

### 正式六强

两轮使用现行三张 41×41 原生风场地图，每局 600 回合，每对换座。每轮复用 90 局同套件且源码和日志哈希已核验的现役对战，补打候选对现役 36 局，按完整 126 局结算。

- 长圈候选版首轮 31 胜 5 负，替换 `Python-Bait-Bends`。对原榜首 `Python-Bends-Retain` 6 比 0，对 `Python-NoBait-CloseRace` 1 比 5。
- 逐方向预判版对更新后的六强 28 胜 8 负，替换 `Python-Bends-NoBait`。逐方向版与长圈版直接交手 2 比 4。最终逐方向版以 28 胜排名第一，长圈版以 27 胜排名第二。两轮本地决策超 200 ms 计数均为零。

见 [长圈版挑战](../bot_league/Python-Diverse-Routes.jsonl)、[逐方向版挑战](../bot_league/Python-Directional-Reply.jsonl) 和 [六强榜](../bot_league/standings.json)。

## 死胡同、双向切线、围地兑现与中央落脚

在 `Python-Directional-Reply` 和 `Python-Directional-Combined` 上分别独立打开四个改动。开发组和留出组各使用两张不同的 41×41 固定原生风场地图，每组两种陪练，每张地图换座。所有对局 600 回合。

| 改动 | 实现与边界 |
| --- | --- |
| Escape | 按朝向和实际描线检查静态返程。搜索证明分支耗尽，并且另有已证实的静态返程路线时才剔除该方向。超时、达到步数或展开上限记为未知 |
| Intercept | 在双方接近且已有描线时，枚举连续两回合的有限交互。强制击坠需要覆盖对手的合法立即回应，并保证进攻方在对手重启前具有静态退路。防守按同一模型判断下一回合是否一定会坠落 |
| Enclosure | 洪泛识别已被己方领地切断的敌方普通地块，为至少六格待兑现领地额外寻找最多三回合的短闭合。用参考引擎核对对手回应、存活及实际夺地。永久工坊继续保留 |
| Frontier | 中盘按争夺区内新增归属和返程落脚点重排相近评分的安全路线，定期重看缓存路线。允许当下收益较低但落脚更好的闭合 |

开发组的陪练为主动追击和长圈版，留出组为另一追击型陪练和 `Python-NoBait-CloseRace`。记录实际动作触发、胜负、终局净比分、旧地被夺、切线、坠落和超时。静态退路只证明朝向、地图和现有描线条件下可走，未来归属变化与敌方干扰仍需逐回合重算。规则用例在构造地图中覆盖风场两步死路、可证实的断线与可逃局面、存在缺口的围地、远端闭合兑现 16 格且保留永久工坊，以及安全中央备选。

```sh
python work/s60/verify_closure.py
python work/s60/closure_benchmark.py development --out /tmp/closure-development.jsonl
python work/s60/closure_benchmark.py holdout --out /tmp/closure-holdout.jsonl
```

### 配对结果与正式六强

开发与留出各 80 局。下表每格为候选胜场和同条件原版胜场，各打 8 局。净分变化取同局面配置下候选比分差减基线比分差。

| 基线 | 改动 | 开发胜场 | 留出胜场 | 留出累计净分变化 |
| --- | --- | ---: | ---: | ---: |
| Directional-Reply | Escape | 4 / 4 | 8 / 7 | +21 |
| Directional-Reply | Intercept | 5 / 4 | 8 / 7 | +1234 |
| Directional-Reply | Enclosure | 4 / 4 | 8 / 7 | +1241 |
| Directional-Reply | Frontier | 6 / 4 | 4 / 7 | −3809 |
| Directional-Combined | Escape | 3 / 3 | 8 / 8 | −1722 |
| Directional-Combined | Intercept | 5 / 3 | 7 / 8 | −2503 |
| Directional-Combined | Enclosure | 4 / 3 | 7 / 8 | −1576 |
| Directional-Combined | Frontier | 7 / 3 | 6 / 8 | −5988 |

逐方向 Escape 在两组共 24 次排除死路，留出多赢一局，累计净分只多 21，坠落次数相同。两款 Intercept 在配对中均无主动抢断或避切改走。围地兑现只在组合基线的留出组主动选中 2 次。中央落脚改动实际改变首步，但两个基线都在留出少赢。筛选优先考虑有对应触发、留出胜场持平或提高、累计净分提高且无本地超时的候选，最终只有逐方向 Escape 进入正式挑战。

`Python-Directional-Reply-Escape` 在正式挑战 **21 胜 15 负**，按同胜场现役优先排第 4，替换 `Python-Match214-Zone`。对榜首 2 比 4，对组合版和长圈版均为 3 比 3。正式轮复用 90 局同套件已校验的现役对战并补打 36 局，126 局无本地决策超过 200 ms。

详见 [开发组](closure-development.jsonl)、[留出组](closure-holdout.jsonl)、[正式挑战](../bot_league/Python-Directional-Reply-Escape.jsonl) 和 [六强榜](../bot_league/standings.json)。

## 极端地图与规划审计

正式套件升级为 `41x41-extreme-v1`。三张地图维持比赛规则规定的旋转对称地形、开放工坊区、可通行格连通性和等距风场标记。种子决定地图方向及题眼分布。下表的陷阱数按进入方向统计，指从加速格起步第一步可走、第二步撞障碍或出界。旧套件的种子和日志可用于复盘。

| 地图 | 种子 | 损坏格 | 加速格 | 第二步陷阱 |
| --- | ---: | ---: | ---: | ---: |
| 齿状风场 `wind-teeth` | 604137313 | 62 | 90 | 29 |
| 交错窄门 `broken-gates` | 1490843597 | 70 | 85 | 6 |
| 嵌套围室 `nested-chambers` | 2429264768 | 74 | 162 | 45 |

逐图构造规则用例，验证风场第二步撞障碍、第二步扫旧线和没有旧线时的结果。实战审计另录制双座位 Bot 对局，抽样穷举当回合双方合法指令，对照即时战术评分。圈地掩码与参考引擎洪泛对照。长圈候选在对手退场且不重启的静态条件下执行，核对实际闭合时间和夺地格。切线搜索生成的路径用同一局面的录制回应验证，兑现在这一条回应上成立。重排不修改现役源码。

本次另修正了旧闭环配对摘要的 `cuts_delta` 归属。裁判的 `cut.s` 是扫线方座位，旧摘要读取了另一方。修正从已存逐局数据重新汇总，战绩和净分未变化。

```sh
python work/s60/verify_extreme.py --seed 2026112842 --rules-only --out /tmp/extreme-rules.jsonl
python work/s60/verify_extreme.py --seed 2026112842 --out /tmp/extreme-audit.jsonl
python work/s60/league.py --rebaseline --suite-seed 2026112842 --jobs 2
```

### 结果

18 局审计对局共抽样 1,185 个即时战术评分和 1,185 个圈地掩码，均与参考引擎一致。2,293 条静态闭合候选也全部按预测闭合并夺得所估算的格子，其中 944 条预计至少夺 80 格。

给 522 条大圈候选代入对手录制的实际回应后，479 条完成闭合且未坠落，其中 462 条夺地掩码仍完全一致。另有 13 条出现坠落。13 条静态切线建议在录制回应下实际切中 5 条，表明可达旧线只适合作为初筛信号。录制回应未根据新路线实时重算，以上为固定回应诊断。

六强完成 90 局重排。组合版以 18 胜 12 负排名第一。死胡同规避版和长圈版各 17 胜，累计净分分别为 +5484 和 −133，排名第二和第三。原榜首逐方向版 16 胜，排名第四。未记录到本地决策超过 200 ms。

见 [规则用例](extreme-rules.jsonl)、[18 局审计及指令串](extreme-audit.jsonl)、[90 局联赛](../bot_league/random-2026112842.jsonl) 和 [更新榜单](../bot_league/standings.json)。
