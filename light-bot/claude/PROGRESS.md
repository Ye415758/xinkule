# 进度记录（claude 分支）

更新：2026-11-29。流程见 [PROCESS.md](PROCESS.md)，证据见 `lab/ledger.jsonl`、`lab/verdicts/`。

## 当前冠军

- **v15**（`claude/versions/v15.py`，`lab/champion.json`）：v12 行为的确定性（`CLAUDE_OPS_LIMIT`）版本。

## v17（screen 未通过）

- 对 v15，screen 96 局：胜率 **0.885 vs 0.698**（Δ胜率 +0.1875，[+0.109, +0.266]）；Δshare **+0.275**，95% 区间 [+0.195, +0.352]。
- 失败原因：分组 **arch** 退步，Δshare **−0.117**（门槛 −0.10）。
- 根因 = **死亡循环**：对 hunter / smallloop，双方同回合互相 cut，且每 13 回合重复出现锁步同归于尽；死亡约 18–20 次/局。
- 账本：`ledger.jsonl` 记 v17 screen ok=false（2026-11-29 22:39）。按纪律不在同一阶段调参重试，修复走新候选 v18。

## v18（进行中，`claude/versions/v18.py` 尚未入库）

针对死亡循环的修复：
1. attack 安全判定由 `<` 改为 `<=`（更保守，平局视为不安全）。
2. 两步 `_deep_safe`：向前看两步再判断安全。
3. 计划中加入锁步破除，避免每 13 回合的重复同归于尽。

预期受益：arch 组（hunter/smallloop）；需验证死亡/局显著下降且不丢 v17 的整体收益。

## 待办

- v18 过 screen → confirm → holdout 后，补做 **prod 耗时检查**（真实时钟，最长单回合 <170ms，无 >200ms）。
- 终局官子（endgame）处理。
- 对手建模。
- 晋升后更新 `lab/champion.json`，并按纪律把 holdout 对手并入 dev、补充新的未见对手。
