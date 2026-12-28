# 复现与校验

从当前工作树根目录运行，Python 3.11 以上，保持断言开启。运行时父提交为 `7de393259eff17c3f97d2811c3cc795d9835ac4c`。各 config 文件记录了实际参与构建和评测的文件哈希。实验无需 dejavu。

## 输入与离线核验

旧控制数据与本地依赖沿用 [H+++ 复现说明](../coloring_retry/reproduce.md)。需要原来的 5 批模型、上轮归档和 CP-SAT2027 准入集。固定 FZN 直接复用。新图脚本只读取本地坐标和固定生成参数，默认核对冻结清单。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/coloring_chain"
python3 -B "$p/prepare.py"
python3 -B "$p/prepare_check.py"
python3 -B "$p/audit_chain.py"
python3 -B "$p/audit_second.py"
```

前两条 Python 命令会在 `build/chain-inputs` 和 `build/chain-check-inputs` 重建 BIP。后两条会在结果目录重建汇总 CSV。首次校验仅在临时目录内用 [frozen.patch](frozen.patch) 恢复首次源码来校对哈希。旧控制中对 M 的核验包含原模型指纹、解向量、目标、界、冲突、分支、LP 迭代、确定性耗时和重试结果。

## 只跑当前版本

下列构建示例使用本工作树中已准备好的依赖。对干净环境可以去掉本地 FETCHCONTENT 覆盖项，由仓库的 CMake 配置获取依赖。每轮都使用新输出目录。

```bash
work="$(mktemp -d)"
build_chain_runner() {
  NATIVE_ONLY=1 JOBS=6 bash "$exp/build.sh" "$1" \
    -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$p/bench.cmake" \
    -DCMAKE_CXX_FLAGS=-w \
    -DFETCHCONTENT_SOURCE_DIR_ABSL="$PWD/build/forced-deps/absl" \
    -DFETCHCONTENT_SOURCE_DIR_PROTOBUF="$PWD/build/forced-deps/protobuf" \
    -DFETCHCONTENT_SOURCE_DIR_RE2="$PWD/build/forced-deps/re2" \
    -DFETCHCONTENT_SOURCE_DIR_EIGEN3="$PWD/build/_deps/eigen3-src"
  cmake --build "$1" --target holdout_runner -j 6
}
b="$work/current"
out="$work/direct"
build_chain_runner "$b"
python3 -B "$p/run_chain.py" blind --jobs 5 --build "$b" --out "$out/revised"
python3 -B "$p/second.py" check --jobs 3 --build "$b" --out "$out"
python3 -B "$p/time_chain.py" --build "$b" --out "$out/revised"
python3 -B "$p/time_chain.py" --build "$b" --out "$out/revised" --suite check
python3 -B "$p/limits.py" --build "$b"
```

串行计时只重跑五组共同证完的完整配对，外加其余 M 和 X 都证完的配对。求解均使用单 worker。轮换组别顺序，主实验先核对确定性统计，再做独立的串行计时。低预算测试另含双 worker 检查。原生测试对应 `//ortools/sat:coloring_cuts_test`、`//ortools/sat:cp_model_symmetries_test` 和 `//ortools/sat:symmetry_util_test`，本地使用 Release 动态库及 GoogleTest、protobuf-matchers。

## 完整重跑两阶段

请在包含全部本地修改的**单独工作树副本**中执行，没有必要在主工作区切换源码版本。保持上述 shell 变量和构建函数，保证旧输入和本地依赖路径可用。[首次协议](protocol.json)在第一次求解前冻结，[修正规则](revision.json)在第二批求解前冻结。

```bash
out="$work/replay"
b="$work/first"
patch -p1 < "$p/frozen.patch"
build_chain_runner "$b"
run_chain_suite() {
  python3 -B "$p/run_chain.py" "$1" --jobs "$2" --build "$b" --out "$out"
}
(
  run_chain_suite blind 6
  run_chain_suite retry 6
  run_chain_suite slack 6
  run_chain_suite prior 6
) &
first_pid=$!
run_chain_suite screen 4
run_chain_suite holdout 5
run_chain_suite fresh 5
wait "$first_pid"
run_chain_suite focus 1
run_chain_suite proof 1
python3 -B "$p/time_chain.py" --build "$b" --out "$out"
python3 -B "$p/trace_bound.py" --build "$b" --out "$out"
patch -R -p1 < "$p/frozen.patch"
python3 -B "$p/audit_chain.py" --out "$out"
b="$work/revised"
build_chain_runner "$b"
python3 -B "$p/run_chain.py" blind --jobs 5 --build "$b" --out "$out/revised" &
blind_pid=$!
python3 -B "$p/second.py" controls --jobs 4 --build "$b" --out "$out" &
controls_pid=$!
python3 -B "$p/second.py" check --jobs 3 --build "$b" --out "$out"
wait "$blind_pid"
wait "$controls_pid"
python3 -B "$p/time_chain.py" --build "$b" --out "$out/revised"
python3 -B "$p/time_chain.py" --build "$b" --out "$out/revised" --suite check
python3 -B "$p/audit_second.py" --out "$out"
```

首次运行器的图搜索和对称性统计都输出过 `nodes`。首次归档保留原始结果，不能将其中的 `nodes` 解释成着色图搜索量。[跟踪脚本](trace_bound.py)以相同二进制按模型重放全部 123 个图探测，直接提取原生日志并核对图的种子大小、下界、是否找到着色及图搜索确定性耗时。各批的 `graph_trace.jsonl` 保存这项核验。修正版直接使用独立字段 `bound_nodes`。诊断重跑和低预算压力测试不计入主实验。

[第二阶段](second.py)完整运行两个新批次，在旧控制集上依据第一阶段是否真的进入下界搜索选择 B 和 X，未用优劣结果筛选。它从第一次运行保留其他组和未触发路径的记录。验证器会逐一比较修正前后的图证据、节点数以及更改约束之前的决策。归档中的 `revised/metrics.csv` 汇总了这些配对，混合批次墙钟不用于串行速度结论。实验检查状态、有效界及可行目标的缺失和退化。UNKNOWN 且未发生分支的默认零界视为缺失，两边都缺失不构成同等质量的证明。
