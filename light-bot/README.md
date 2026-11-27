# 光点 Bot 本地接续

先阅读赛题规则、补充材料和 output/bot_league/评测规则.md。现役源码位于 output/bot_league/versions/，榜单位于 output/bot_league/standings.json。当前随机地图榜单覆盖边长 25、31、37，Python-leading 20 胜 10 负。41×41 榜单独立归档。

评测需要 Python 3 和支持 C++17 的编译器。Linux、WSL 和原生 Windows 均可运行联赛。默认编译器为 `g++`。在 Windows PowerShell 中，可用 `$env:CXX = "C:/path/to/zig.exe"` 指定 Zig 0.15.2。使用 LLVM-MinGW 时，将其 `bin` 目录加入当前终端的 `PATH`，再执行 `$env:CXX = "clang++.exe"`。本评测使用根据赛题片段重建的参考引擎。

每个候选必须同六强在同一批随机棋盘上交换座位完成对抗，胜率高于末位才替换。运行命令为 python3 work/s60/league.py 版本名 源码路径。已有榜单可通过 --rebaseline 用新随机棋盘复测，可通过 --suite-seed 指定种子重放。现役四个 C++ 版本目前只支持最大 41×41，随机测试默认在 21–41 内抽样。地图生成器支持 21–100，后续先验证跨 64 位边界的模拟，再扩充六强评测尺寸。

这份包保存源码和评测状态，浏览器聊天记录请在原对话中保留。

用固定地图和形态不同的陪练配对比较时，可运行以下命令。默认基线为冻结的 Python-leading，也可通过 `--incumbent` 指定其他版本。结果逐局保存在指定的 JSONL 文件中。

```sh
python work/s60/fixed_benchmark.py --candidate output/strategy_macro.py --maps 32 48 64 --opponents boxer pressure-rival forcing-rival --out output/experiments/macro-rerun.jsonl
```
