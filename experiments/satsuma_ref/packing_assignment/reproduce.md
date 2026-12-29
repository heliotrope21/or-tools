# 装箱与分配实验复现

从包含本轮改动的 OR-Tools 根目录运行。父提交是 `f49d33304101208e249a26fbcac32633c1c9379f`，单独取出该提交不含本轮实现。每批的 `config.json` 记录了实际代码、参数、运行器和动态库指纹。核查脚本要求 Python 3.11 以上且开启断言。实验用同一个原生 CP-SAT 构建，无需 dejavu。

## 输入与离线复查

沿用本地固定的 `datasets/CP-SAT2027` 准入清单，共 98 个 MPS 和 100 个 FZN，直接读已固定的 FZN。沿用 [holdout 原始文件](../holdout/raw/) 和上一轮 `build/h-old-inputs` 中的 20 个装箱、负载和分配模型。若缺少旧模型，按[旧批次说明](../forced_bound/reproduce.md)重建。保留 [历史默认配置归档](../coloring_retry/results/) 以核对旧控制和固定集。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/packing_assignment"
python3 -B "$p/prepare.py"
python3 -B "$p/audit.py" --serial
```

第一步从已有来源和固定种子在 `build/packing-blind` 重建输入并验证清单。第二步重新生成汇总 CSV，不修改原始 JSONL。脚本检查所用文件哈希、相同模型的 CP proto 指纹、方案分组、输出数量、已验证解与上下界之间的一致性。对 BIP 逐个复算返回向量的目标、变量域和行约束，再由独立代码复核列分组和整数界。模型构造器生成的可行解只用于验证和选择列数，未传入求解器。

## 构建

原生功能不依赖实验 CMake 文件。该文件只给隔离运行器增加选项和日志解析。下面复用本机准备好的依赖源树和编译工具。干净环境可去掉四项 FETCHCONTENT 覆盖，改用仓库配置的依赖。

```bash
work="$(mktemp -d)"
b="$work/build"
out="$work/results"
NATIVE_ONLY=1 JOBS=6 bash "$exp/build.sh" "$b" \
  -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$p/bench.cmake" \
  -DCMAKE_CXX_FLAGS=-w \
  -DFETCHCONTENT_SOURCE_DIR_ABSL="$PWD/build/forced-deps/absl" \
  -DFETCHCONTENT_SOURCE_DIR_PROTOBUF="$PWD/build/forced-deps/protobuf" \
  -DFETCHCONTENT_SOURCE_DIR_RE2="$PWD/build/forced-deps/re2" \
  -DFETCHCONTENT_SOURCE_DIR_EIGEN3="$PWD/build/_deps/eigen3-src"
cmake --build "$b" --target holdout_runner -j 7
```

本次在已有的 `build/forced-h` 目录重新运行 CMake 配置并编译了上述目标。可以设置 `b="$PWD/build/forced-h"` 复用当前构建。原生测试记录见 [tests.log](results/tests.log)，本机用 CMake 的编译与链接选项，配合本地 GoogleTest 和 protobuf-matchers 运行四个测试文件。Bazel 环境下对应目标如下。

```bash
bazel test //ortools/sat:packing_assignment_test //ortools/sat:coloring_cuts_test \
  //ortools/sat:cp_model_symmetries_test //ortools/sat:symmetry_util_test
```

## 评测

每批使用新的输出目录。主实验可并行跑不同模型，每个进程只用一个 CP-SAT worker。完成主实验和附加诊断后，再单独运行串行计时。下列顺序将各批隔离，实际归档中的并行主实验有部分时间重叠。

```bash
python3 -B "$p/small_check.py" --build "$b"
python3 -B "$p/run_packing.py" blind --jobs 6 --build "$b" --out "$out"
python3 -B "$p/run_packing.py" holdout --jobs 6 --build "$b" --out "$out"
python3 -B "$p/run_packing.py" screen --jobs 5 --build "$b" --out "$out"
python3 -B "$p/limits.py" --build "$b"
python3 -B "$p/longer.py" --build "$b" --out "$out"
python3 -B "$p/time_packing.py" --build "$b" --out "$out"
python3 -B "$p/audit.py" --out "$out" --serial
```

[longer.py](longer.py) 在看到主结果后，对所有 X 相对 A 发生质量变化的盲测配对追加 10 个确定性时间单位的独立重跑，未将这批并入主实验。[limits.py](limits.py) 验证极小预算、中断和双 worker 情形。[small_check.py](small_check.py) 直接枚举带标签的赋值，独立检查最优性或不可行性。串行计时重放共同证优的模型和种子，要求搜索统计、证书和解向量与主实验一致。
