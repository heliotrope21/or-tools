# 复现和核查

从 OR-Tools 仓库根目录运行。Python 3.11+。模型重建和校验不需要另装 Python 版 OR-Tools。不要用 `python -O`，检查器需要断言。

## 仅核查已存档结果

```bash
h=experiments/satsuma_ref/holdout
python3 -B -m unittest -v "$h/test_models.py"
python3 -B "$h/report.py"
```

报告程序从 [raw](raw) 和已保存的价格证书在临时目录重新生成模型，重放可行解，复核价格、输入哈希、实验开关、先前模型交集、匹配次数、已证状态和最优界，再生成四份 CSV。原始 JSONL 保持不变。对任意用户工作树的修改，验证器要求当前实验源码与归档指纹匹配。10 个原生文件位置见 [manifest.json](manifest.json)，其中 `../benchmark/assign1-5-8.mps` 依赖仓库同级的本地 MIPLIB 目录。原始 CP-SAT2027 只用到历史结果指纹，不重新转换原文件。

## 重新构建和运行

[all.cmake](all.cmake) 在隔离构建树生成插桩副本，恢复和验证[上轮 G](../fallback.patch)后才允许启用对照开关。脚本要求 CMake、C++20 工具链、patch、Python 3 和仓库常规依赖。准备好的本地依赖路径可按[依赖说明](../protocol.md)追加给 build.sh。首次全新构建需要取得相应依赖。实验使用 macOS arm64 Release、无 dejavu、单线程 CP。GLOP 两次独立求解各设 30 秒上限。

```bash
set -eu
exp=experiments/satsuma_ref
h="$exp/holdout"
work="$(mktemp -d)"
b="$work/build"
out="$work/results"
models="$work/models"
NATIVE_ONLY=1 bash "$exp/build.sh" "$b" \
  -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$h/all.cmake"
cmake --build "$b" --target holdout_runner holdout_lp holdout_price -j 7
python3 -B "$h/models.py" "$models"
python3 -B "$h/bench.py" --build "$b" --models "$models" --out "$out" --jobs 5
python3 -B "$h/density.py" --build "$b" --models "$models" --out "$out/density"
python3 -B "$h/density_long.py" --build "$b" --models "$models" --out "$out/density"
python3 -B "$h/pricing.py" --build "$b" --models "$models" --out "$out/pricing"
python3 -B "$h/global_only.py" --build "$b" --models "$models" --out "$out/global"
python3 -B "$h/report.py" --out "$out"
```

每次指定全新的输出目录。实验运行器使用独立进程，自动为 macOS 子进程配置库目录。基础和加强模型读同一个 BIP 文件。后缀 B 表示保留单条全局不等式，后缀 L 表示加入整套行。P 只由定价证书产生行。F 与 G 共享 `Auto` 参数，只有 G 的子进程设置 `SAT_HOLDOUT_G`。G 的实际命中以 `[StabilizerFallback]` 记录确认。只有隔离构建包含环境开关。

## 结果文件

- [runs.csv](results/runs.csv) 有所有 CP 运行、实际触发、变量数、目标、界、确定性时间、首解、冲突和驻留内存峰值。精简的预处理日志和整数解保留在对应 JSONL。
- [pairs.csv](results/pairs.csv) 和 [metrics.csv](results/metrics.csv) 中 G-F 等比较均为前组相对后组。`fallback` 仅统计前组使用新增分支的次数。`main` 与 `density` 分开统计，合并 16 个图的表只合并这两个阶段的 2 dt 结果。单条界的 16 图比较在 `global` 阶段。配对按同一输入和种子对齐。
- [lp.csv](results/lp.csv) 使用最小化方向，GAP 数据的利润需取反。`gain` 为加入行后的连续界减原界，`rounded_gain` 先按 1e-6 容差对整数目标向上取整再比较。数值证据和可行解回验不能替代精确最优性证明。
- [试验配置](results/config.json)、[密度](results/density/config.json)、[定价](results/pricing/config.json)、[全局下界](results/global/config.json)保存输入、版本或构建指纹。主要脚本均使用固定的训练外清单。记录的 `wall_s` 会受到并发任务和文件缓存影响。每份 pricing 证书只生成一次，`price_wall_s` 计入起进程和 Python 重验，`cert.seconds` 只计定价器内部。它们均未计入 CP 的确定性时间。
