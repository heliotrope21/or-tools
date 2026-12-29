# 扩展装箱与分配实验复现

从包含本轮改动的 OR-Tools 根目录运行。父提交是 `a48658be41ab7a736f1d5c7ac5b141e31d0ded68`，单独取出该提交不含本轮实现。每批的 `config.json` 记录了实际代码、参数、运行器和动态库指纹。核查脚本要求 Python 3.11 以上且开启断言。实验用同一个原生 CP-SAT 构建，无需 dejavu。

## 输入与离线复查

沿用本地固定的 `datasets/CP-SAT2027` 准入清单，共 98 个 MPS 和 100 个 FZN，直接读已固定的 FZN。新模型使用 [本地 OR-Library 文件](../holdout/raw/) 和独立的固定种子。上轮的 48 个盲测模型在本轮充当回归集。保留[上轮归档](../packing_assignment/results/)以核对相同构建参数下的历史结果。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/packing_expand"
python3 -B "$exp/packing_assignment/prepare.py"
python3 -B "$p/prepare.py"
python3 -B "$p/side_inputs.py"
python3 -B "$p/evaluate.py" --serial
python3 -B "$p/audit_revision.py"
```

前三步重建旧控制集、首批新模型和补充禁配模型并核对清单。最后两步重建汇总 CSV，不修改原始 JSONL。核查原始输入哈希、CP proto 指纹、配置、上下界与可行解的一致性。对 BIP 逐个复算返回向量的目标、变量域和行约束，再由独立代码复核列分组和整数界。构造器生成的可行解未传入求解器。初版校验在临时目录通过 [blind.patch](blind.patch) 还原首次冻结的两份源文件并核对哈希。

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

## 评测与版本区分

每批使用新的输出目录。主实验可并行跑不同模型，每个进程只用一个 CP-SAT worker。完成主实验和附加诊断后，再单独运行串行计时。下列顺序将各批隔离，实际归档中的并行主实验有部分时间重叠。

直接按上文构建会得到当前修正版。以下第一段命令也适用于当前版本的完整重跑。若要逐阶段重现归档，在独立的本轮工作树副本中先用 `patch -p1 -i "$p/blind.patch"` 还原首版，再编译并运行第一段。完成后在该副本用 `patch -R -p1 -i "$p/blind.patch"` 恢复修正版，重新编译 `holdout_runner` 后运行第二段。两段共用同一个 `out`，第二段只在其下新建 `revised`。

```bash
python3 -B "$p/small.py" --build "$b"
python3 -B "$p/run_expand.py" screen --jobs 5 --build "$b" --out "$out"
python3 -B "$p/run_expand.py" blind --jobs 7 --build "$b" --out "$out"
python3 -B "$p/run_expand.py" prior --jobs 7 --build "$b" --out "$out"
python3 -B "$p/focus.py" --build "$b" --out "$out"
python3 -B "$p/timing.py" --build "$b" --out "$out"
python3 -B "$p/evaluate.py" --out "$out" --serial
```

第二段复跑所有 Y 组，补测 24 个独立禁配模型的 A、X、E、Y 四组。最后一次串行重放使用修正版二进制同时重跑 X 和 Y，核对搜索统计和解向量。

```bash
cmake --build "$b" --target holdout_runner -j 7
python3 -B "$p/check_edges.py" --build "$b"
python3 -B "$p/revision.py" screen --jobs 5 --build "$b" --out "$out/revised"
python3 -B "$p/revision.py" blind --jobs 6 --build "$b" --out "$out/revised"
python3 -B "$p/revision.py" prior --jobs 6 --build "$b" --out "$out/revised"
python3 -B "$p/revision.py" side --jobs 3 --build "$b" --out "$out/revised"
python3 -B "$p/audit_revision.py" --out "$out" --replay-build "$b"
```

[small.py](small.py) 对打乱变量及约束顺序的小模型作精确枚举对照。[focus.py](focus.py) 是固定集出现两次命中后增加的诊断，分别以三个种子和 2 个确定性时间单位复测两个模型，不纳入主实验。[timing.py](timing.py) 串行重测 A、X、Y 共同证优的配对，并补跑 X 与 Y 共同证优的其余配对，核对统计、证书和解向量。[evaluate.py](evaluate.py) 调用 [check_bip.py](check_bip.py) 和 [check_mps.py](check_mps.py) 检查原始行和整数证书。所有主实验的脚本、输入及二进制指纹均在各组 config 中。历史对照来自相同输入和预算的归档。
