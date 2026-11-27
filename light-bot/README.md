# 光点 Bot 本地接续

先阅读赛题规则、补充材料和 output/bot_league/评测规则.md。现役源码位于 output/bot_league/versions/，榜单和使用的随机尺寸位于 output/bot_league/standings.json。41×41 榜单独立归档。

评测需要 Python 3 和支持 C++17 的编译器。Linux、WSL 和原生 Windows 均可运行联赛。默认编译器为 `g++`。在 Windows PowerShell 中，可用 `$env:CXX = "C:/path/to/zig.exe"` 指定 Zig 0.15.2。使用 LLVM-MinGW 时，将其 `bin` 目录加入当前终端的 `PATH`，再执行 `$env:CXX = "clang++.exe"`。本评测使用根据赛题片段重建的参考引擎。

完整的复盘、候选对照与六强发布步骤见 [Bot 优化流程](Bot%20优化流程.md)。正式联赛默认在 21–41 内抽样。地图生成器支持 21–100，历史 C++ 版本的尺寸限制见 [六强评测规则](output/bot_league/评测规则.md)。

这份包保存源码和评测状态，浏览器聊天记录请在原对话中保留。

用固定地图和形态不同的陪练配对比较时，可运行以下命令。默认基线为冻结的 Python-leading，也可通过 `--incumbent` 指定其他版本。结果逐局保存在指定的 JSONL 文件中。

```sh
python work/s60/fixed_benchmark.py --candidate output/strategy_macro.py --maps 32 48 64 --opponents boxer pressure-rival forcing-rival --out output/experiments/macro-rerun.jsonl
```
