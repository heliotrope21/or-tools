# CP-SAT 原生 Warehouse 与分配实验复现

父提交为 `5fe55dfb3822bb87a1f465be03baaa2870ec196b`。运行需要本轮的工作树。每个批次的 `config.json` 都有代码、运行器、参数、模型和动态库相关指纹。Python 使用 3.11 以上版本并保留断言。保留本地 CP-SAT2027 固定 FZN 文件，取原有 [screen 准入清单](../packing_expand/run_expand.py)，共 100 个 FZN、98 个 MPS。同前轮排除两项密码分析模型。原始 200 项清单未改变。

## 先检查本地信号

[check_fixed.py](check_fixed.py) 直接解析固定 FZN，检查整数元素表、索引、开仓费、容量与目标等式，在求解器之外重算每轮下界。能在不编译新代码的情况下判断是否值得接入。输入哈希由 [audit.py](audit.py) 验证。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/warehouse"
(
  cd "$p"
  python3 -B - <<'PY'
from check_fixed import pricing
from run_warehouse import ROOT, cases, path_for, digest
for e in cases("local"):
    path = path_for("local", e, ROOT / "build")
    assert digest(path) == e["sha256"]
    d = pricing(path)
    k = min(64, 2000000 // (d["n"] * d["m"]))
    print(e["name"], d["n"], d["rows"], d["m"], d["columns"],
          d["strong"], d["history"][k], d["history"][-1])
PY
)
```

输出依次为算例、任务数、不同配送费行数、仓库数、不同仓库列数、静态下界、逐行预算下界、压缩预算下界。最后两列使用相同的价格更新规则。

## 原生构建与测试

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

本机使用已有依赖源和 `build/forced-h`，改动协议或运行器后重新配置、编译。其他环境可以移除四个本地依赖路径。实验用 CMake 只扩展隔离运行器的参数及统计，不要求求解库链接 dejavu。本次 [测试记录](results/tests.log) 来自本机 GoogleTest，使用 CMake 的编译、链接参数与本地 protobuf-matchers 兼容副本。也可用对应 Bazel 目标运行。

```bash
bazel test //ortools/sat:warehouse_test //ortools/sat:packing_assignment_test \
  //ortools/sat:coloring_cuts_test //ortools/sat:cp_model_symmetries_test \
  //ortools/sat:symmetry_util_test
```

## 运行

```bash
python3 -B "$p/prepare.py"
python3 -B "$p/sym_inputs.py"
python3 -B "$p/verify_blind.py"
python3 -B "$p/run_warehouse.py" local --build "$b" --out "$out" --jobs 2
python3 -B "$p/run_warehouse.py" screen --build "$b" --out "$out" --jobs 5
python3 -B "$p/run_warehouse.py" blind --build "$b" --out "$out" --jobs 3
python3 -B "$p/run_warehouse.py" pairs --build "$b" --out "$out" --jobs 2
python3 -B "$p/audit.py" --out "$out"
python3 -B "$p/local_symmetry.py" --build "$b" --out "$out" --jobs 4
for suite in local blind pairs; do
  python3 -B "$p/timing_wh.py" "$suite" --build "$b" --out "$out"
done
```

新批次需要空输出目录。前两条命令只重建合成输入并验证冻结清单。独立最优值保存在 `build/wh-oracle.json`。本轮主矩阵有批次并行，单次求解均为单线程。计时复跑独占实验队列，轮转 Y、Z、S。保留各模型全部原始记录，包括未触发、未求解和慢例。

## 只核对归档

```bash
python3 -B "$p/prepare.py"
python3 -B "$p/sym_inputs.py"
python3 -B "$p/verify_blind.py"
python3 -B "$p/audit.py"
python3 -B "$p/local_symmetry.py" --check
for suite in local blind pairs; do
  python3 -B "$p/timing_wh.py" "$suite" --check
done
```

校验器会更新汇总 CSV，保持原始 JSONL 不变。固定集指标使用有效界，缺解或缺界分别标记。新小模型的费用、开仓集合、计数、通道变量、附加行及原始目标由 Python 独立复验，额外约束 `x0 != x1` 通过枚举第一任务取值并限制第二任务的可选项处理。
