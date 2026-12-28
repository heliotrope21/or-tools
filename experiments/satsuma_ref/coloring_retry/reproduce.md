# 重试实验复现

从本轮工作树根目录运行，使用 Python 3.11 以上版本并开启断言。构建与依赖沿用[上一轮](../slack_primal/reproduce.md)。下列步骤适用于已有本地依赖和旧控制模型的工作树。实验脚本只读先前的输入和归档，固定 FZN 文件无需重新生成。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/coloring_retry"
work="$(mktemp -d)"
b="$work/build"
out="$work/results"
python3 -B "$p/prepare.py"
NATIVE_ONLY=1 JOBS=6 bash "$exp/build.sh" "$b" \
  -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$p/bench.cmake" \
  -DCMAKE_CXX_FLAGS=-w \
  -DFETCHCONTENT_SOURCE_DIR_ABSL="$PWD/build/forced-deps/absl" \
  -DFETCHCONTENT_SOURCE_DIR_PROTOBUF="$PWD/build/forced-deps/protobuf" \
  -DFETCHCONTENT_SOURCE_DIR_RE2="$PWD/build/forced-deps/re2" \
  -DFETCHCONTENT_SOURCE_DIR_EIGEN3="$PWD/build/_deps/eigen3-src"
cmake --build "$b" --target holdout_runner -j 6
python3 -B "$p/check_limits.py" --build "$b"
```

[输入生成脚本](prepare.py)只从本地[时间窗数据](../../../ortools/routing/parsers/testdata/pdptw_LRC2_10_6.txt)和固定种子生成新图。默认将 BIP 写入 `build/retry-inputs` 并逐项核对[清单](manifest.json)。生成时与旧图比较顶点数，不使用本轮任何着色结果筛选。验证文件哈希和约束行，求解只读取基础 BIP。旧控制组需要 `build/slack-inputs`、`build/native-primal-inputs`、`build/forced-models`、`build/h-old-inputs`、仓库中的旧模型、固定 CP-SAT2027 输入和[上轮归档](../slack_primal/results)。生成旧输入可参考[H++ 输入步骤](../slack_primal/reproduce.md)和[H+ 输入步骤](../native_primal/reproduce.md)。

```bash
run_retry_suite() {
  python3 -B "$p/run_retry.py" "$1" --jobs "$2" --build "$b" --out "$out"
}
(
  run_retry_suite blind 6
  run_retry_suite slack 6
  run_retry_suite prior 6
) &
cohort_pid=$!
run_retry_suite screen 3
run_retry_suite holdout 4
run_retry_suite fresh 4
wait "$cohort_pid"
run_retry_suite focus 1
run_retry_suite proof 1
python3 -B "$p/retime.py" --build "$b" --out "$out"
python3 -B "$p/verify_retry.py" --out "$out"
```

每次运行应指定新目录。资源有限时可依次执行并降低并发数，单次求解均为一个 worker。并发轮的墙钟受机器负载影响。串行轮按模型和种子轮换顺序，对五组均已证完的配对复跑五组，对其余 Q、M 都已证完的配对仅复跑 Q 和 M。报告分别列出这两种口径，并验证重跑的状态、目标、界、确定性时间、搜索计数、重试计数及解向量。

只验证当前工作树中的归档可运行 `python3 -B experiments/satsuma_ref/coloring_retry/verify_retry.py`。该命令在结果目录重建 CSV，要求原始模型文件和冻结的求解器源码仍然一致。各批 `config.json` 的 commit 是运行时基线，所有未提交的原生改动均按文件内容哈希校验。规范化 H++ 归档与本次 A、Q 的对比单列，便于发现默认路径的意外改变。

[压力测试](check_limits.py)用 1、4、5、20 个附着三角形验证修补耗尽、下一起点成功和中途停止，每次重新生成临时 BIP。主实验不含这些构造用例。原生测试使用本地 Release 动态库、GoogleTest 和 protobuf-matchers，对应 `//ortools/sat:coloring_cuts_test`、`//ortools/sat:cp_model_symmetries_test`、`//ortools/sat:symmetry_util_test`。详见[测试日志](results/tests.log)。
