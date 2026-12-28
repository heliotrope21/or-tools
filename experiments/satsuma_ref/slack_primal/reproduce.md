# H++ 复现说明

从包含 H++ 改动的工作树根目录执行。上一轮 H+ 为 `e0c0ba4b7b`。H++ 的[首次盲测](results/blind/config.json)与[规范化复验](results/normalized/config.json)分别锁定源代码和构建哈希。Python 请用 3.11 以上版本并保持断言开启。

## 输入

新图从 SCIP 本地源码 `0c80fdd8e91d7d9f23c0c7a55b68884209d5f27c` 的 `applications/Scheduler/data/c10j4m*.cmin`、本仓库 [C1_10_2](../../../ortools/routing/parsers/testdata/C1_10_2.TXT) 和 [ar9152](../../../ortools/routing/parsers/testdata/tsplib_ar9152.tsp) 投影，另外使用种子固定的合成图。原始文件哈希、分块索引、合成参数、图和 BIP 哈希、证书都在[清单](manifest.json)中。仅给求解器传入基础 BIP，证书没有成为提示。控制组依赖[上一轮原始输入](../native_primal/reproduce.md)，直接复用 `build/native-primal-inputs`、`build/forced-models`、`build/h-old-inputs`、仓库内控制模型及 CP-SAT2027 准入清单。固定 FZN 不重新生成。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/slack_primal"
python3 -B "$p/prepare.py" --scip "$HOME/Desktop/HybirdSolver/third_party/scip"
python3 -B "$p/verify.py"
```

最后一条命令校验现有归档并重新生成汇总 CSV。验证器在临时目录用 [frozen.patch](frozen.patch) 还原首次盲测的两份源文件，核对两个版本的指纹，在原始 BIP 上逐行重放着色解、团证书和贪心次序。补丁方向为当前规范化版本到首次盲测版本。该步骤不改求解器源码。

## 构建当前版本

普通 OR-Tools 构建即可使用参数。实验的 [bench.cmake](bench.cmake) 在隔离运行器增加开关位和识别计数。以下命令复用已打好补丁的本地依赖，无需 dejavu。

```bash
work="$(mktemp -d)"
b="$work/current"
build_coloring_runner() {
  NATIVE_ONLY=1 JOBS=6 bash "$exp/build.sh" "$1" \
    -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$p/bench.cmake" \
    -DCMAKE_CXX_FLAGS=-w \
    -DFETCHCONTENT_SOURCE_DIR_ABSL="$PWD/build/forced-deps/absl" \
    -DFETCHCONTENT_SOURCE_DIR_PROTOBUF="$PWD/build/forced-deps/protobuf" \
    -DFETCHCONTENT_SOURCE_DIR_RE2="$PWD/build/forced-deps/re2" \
    -DFETCHCONTENT_SOURCE_DIR_EIGEN3="$PWD/build/_deps/eigen3-src"
  cmake --build "$1" --target holdout_runner -j 6
}
build_coloring_runner "$b"
python3 -B "$p/trial.py" blind --jobs 6 --build "$b" --out "$work/direct"
python3 -B "$p/serial.py" --build "$b" --out "$work/direct"
```

直接运行上述命令可在当前版本比较 A、P、S 和 Q。每组共 309 次。CLI 组合分别为 `Baseline --color=0`、`Hybrid --color=24`、`Baseline --color=32`、`Hybrid --color=40`。Hybrid 只对纯可行性问题启用 Adaptive Lex。计数标签 `[ColoringGraph]` 每次调用图识别器输出一次。`[ColoringPrimal]` 计入识别、选团、构造和验证。`[ColoringCuts]` 只计算该阶段新发生的工作。

## 完整两阶段复现

如需复现归档的先后顺序，在包含本轮所有修改和脚本的**单独工作树副本**内运行下列命令，复制或链接相同的本地输入和依赖。沿用上面的变量和构建函数。输出目录必须全新，避免与现有批次混合。

```bash
out="$work/replay"
patch -p1 < "$p/frozen.patch"
build_coloring_runner "$work/frozen"
run_coloring_suite() {
  python3 -B "$p/trial.py" "$1" --jobs "$2" --build "$work/frozen" --out "$out"
}
run_coloring_suite blind 6
run_coloring_suite prior 6
run_coloring_suite fresh 6
run_coloring_suite screen 3
run_coloring_suite holdout 3
run_coloring_suite focus 1
run_coloring_suite proof 1
python3 -B "$p/serial.py" --build "$work/frozen" --out "$out"
patch -R -p1 < "$p/frozen.patch"
build_coloring_runner "$b"
python3 -B "$p/recheck.py" --build "$b" --jobs 6 --out "$out"
python3 -B "$p/serial.py" --normalized --build "$b" --out "$out"
python3 -B "$p/verify.py" --out "$out"
```

首次批次的 blind、prior、fresh 与 screen、holdout 两条队列并行，focus、proof 和共同证完的计时均独立串行。不同环境下墙钟波动，主比较以返回结果和确定性统计为准。第二阶段对所有 S、Q 重新求解，使用原有 A、P 作为比较基准，另对四组所有共同证完的配对重新串行计时。两批串行复验在写入记录前核对状态、目标、界、确定性时间、分支、冲突、LP 迭代和见证。

测试使用本地 Release 动态库、GoogleTest 和 protobuf-matchers，对应 `//ortools/sat:coloring_cuts_test`、`//ortools/sat:cp_model_symmetries_test`、`//ortools/sat:symmetry_util_test`。详见[首次 82 项](results/tests.log)和[修正后 83 项](results/normalized/tests.log)。
