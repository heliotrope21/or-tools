# 原生对称实验复现

使用含本次修改的 OR-Tools 工作树，父提交为 `fccdea327a`。每个目录的 `config.json` 都记录了实际源文件、构建指纹和逐项参数。普通 CP-SAT 构建不需要运行器，不链接 dejavu。实验构建使用 [bench.cmake](bench.cmake) 直接编译当前原生实现，只在构建目录里扩展输入转换器、运行器和首次根 LP 统计。未加载历史 G 的替换补丁。

## 运行原生功能

```textproto
symmetry_level: 2
adaptive_lex: ADAPTIVE_LEX_V2
structural_symmetry: AUTO_FIXING_V2
log_search_progress: true
log_symmetry_diagnostics: true
```

删掉任一策略行即可单独测另一个。两项实验策略以及诊断参数的默认值均为关闭。日志使用 `[SymDiag]` 标记首轮检测和原生固定候选，`[LexDiag]` 标记投影选择，`[AutoDiag]` 标记结构固定选择。候选固定量和实际固定量分别记录。无诊断记录的阶段可能根本没有被调用，统计中标为 `unobserved`。在组合模式中，Lex 提交后直接结束该轮，AUTO 没有第二次独立选择的机会。

## 编译

以下命令从仓库根目录执行。使用 Python 3.11 以上版本并保留断言。依赖源路径沿用本机配置，可在其他环境删除四个 FETCHCONTENT 覆盖。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/symmetry_v2"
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

本机复用 `build/forced-h` 重新配置、编译。[117 项测试](results/tests.log)使用 CMake 的编译链接参数、本地 GoogleTest 和匹配本地 protobuf 的 matcher 副本。Bazel 下测试目标如下。

```bash
bazel test //ortools/sat:cp_model_symmetries_test //ortools/sat:symmetry_util_test \
  //ortools/sat:coloring_cuts_test //ortools/sat:packing_assignment_test \
  //ortools/sat:warehouse_test
```

## 原始输入和对照

固定 CP-SAT2027 使用前轮 [准入清单](../native_bench.py)，直接读 100 个 FZN 与 98 个 MPS，沿用此前对两个密码分析输入的排除。原始数据集不做改动。额外两项来自 [holdout 清单](../holdout/manifest.json)，固定文件位于本地 `datasets/selected-cp-sat`。团队分配是本地 FZN，不能与 Issue 中的 OptVerse MPS 视为相同输入。所有批次核对输入 SHA、模型转换指纹、求解状态及有解时的回验标记。

```bash
run_symmetry_trial() {
  local suite="$1"
  shift
  python3 -B "$p/run_v2.py" --build "$b" --out "$out/$suite" "$@"
}
run_symmetry_trial diagnostic --list "$p/diagnostic.txt" --arms L --jobs 5
run_symmetry_trial screen --arms ABCDEF --jobs 7
run_symmetry_trial focus --list "$p/focus.txt" --arms ALF --dt 2 --seeds 1,2,3 --jobs 3
run_symmetry_trial narrow --list "$p/narrow.txt" --arms ABCF --dt 5 --seeds 1,2,3 --jobs 2
run_symmetry_trial extra --list "$p/extra.txt" --arms ADEF --dt 2 --seeds 1,2,3 --jobs 2
run_symmetry_trial graph --list "$p/graph.txt" --arms ADE --dt 10 --seeds 1,2,3
run_symmetry_trial proof --list "$p/proof.txt" --arms AC --dt 90 --seconds 120 \
  --seeds 4,5,6 --no-trace
run_symmetry_trial extended --list "$p/extended.txt" --arms AC --dt 20 \
  --seeds 4,5,6 --no-trace
python3 -B "$p/audit_v2.py" --out "$out/diagnostic" --build "$b"
python3 -B "$p/validate.py" --out "$out" --build "$b"
```

运行器使用同一二进制、单 worker、同一案例内轮换顺序，任务并发数由 `--jobs` 控制。默认种子为 1，上限为 0.5 dt 和 60 秒。主批次与重点批次存在并行，只用于固定预算对照。proof 和 extended 单独串行运行，关闭新增诊断和逐行跟踪，保留计数器与求解回验。启动开销、解析和转换计入端到端墙钟。SGM 使用平移量 1，仅在两组都证明了相同状态时给出时间比。没有共同证明时不推算倍数。

## 核查归档

```bash
python3 -B "$p/audit_v2.py" --out "$p/results/diagnostic" --historical
python3 -B "$p/validate.py" --historical
```

归档的初筛来自增加 V2 逻辑之前的诊断构建，只开启原版 Lex 与原版 AUTO。总核查将这 54 例的 CP 指纹和搜索统计与最终二进制的原版单项策略逐例比较。历史复核对其余批次要求源文件和二进制指纹在批次间一致，允许工作树版本变化。重跑时省略 `--historical` 可额外核验当前源文件。CSV 可以重建，JSONL 保持原样。后续预算优化使用[单独的对照命令](stabilizer.md)。
