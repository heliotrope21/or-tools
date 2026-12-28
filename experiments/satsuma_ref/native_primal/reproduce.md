# 原生 H+ 复现

所有命令从 OR-Tools 根目录运行，使用 Python 3.11 以上版本，保留断言。基准提交 `31e8ba12e5` 加上本轮原生修改对应 [配置文件](results/blind/config.json) 中的源文件哈希。旧实验按各自归档版本重放。

## 输入

[清单](manifest.json)记录源文件相对路径、版本、源文件和模型的 SHA-256、图规模、团证书及离线可行着色。SCIP 数据来自本地 checkout `0c80fdd8e91d7d9f23c0c7a55b68884209d5f27c` 下的 `applications/Scheduler/data`、`applications/Coloring/data` 和 `check/instances/MIP`。公交数据取自仓库 [bus_driver_scheduling_sat.py](../../../examples/python/bus_driver_scheduling_sat.py) 中的 `SAMPLE_SHIFTS_LARGE`。重建时不运行求解器。见证只在校验阶段使用。每个 BIP 的第三个字段均为 0，求解器只接收原始变量、目标和约束。

```bash
set -eu
exp=experiments/satsuma_ref
p="$exp/native_primal"
python3 -B "$p/prepare.py" --scip "$HOME/Desktop/HybirdSolver/third_party/scip"
```

对照集沿用[前轮本地输入](../forced_bound/reproduce.md)。沿用 `build/forced-raw`、`build/forced-models` 和 `build/h-old-inputs`。如需重建前两轮的模型，请使用 `forced_bound/inputs.py`。CP-SAT2027 直接通过现有的准入清单读取 198 项，固定 FZN 文件不重编译。

## 构建

原生参数位于 `sat_parameters.proto`。普通构建就支持该参数。[实验 CMake 文件](bench.cmake)只给现有隔离运行器增加命令行位和计时输出。以下命令沿用本机准备好的依赖源树，未引入 dejavu。已有 `build/forced-h` 的本轮完整构建可直接使用 `b="$PWD/build/forced-h"`。

```bash
work="$(mktemp -d)"
b="$work/native"
out="$work/results"
NATIVE_ONLY=1 JOBS=7 bash "$exp/build.sh" "$b" \
  -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$p/bench.cmake" \
  -DCMAKE_CXX_FLAGS=-w \
  -DFETCHCONTENT_SOURCE_DIR_ABSL="$PWD/build/forced-deps/absl" \
  -DFETCHCONTENT_SOURCE_DIR_PROTOBUF="$PWD/build/forced-deps/protobuf" \
  -DFETCHCONTENT_SOURCE_DIR_RE2="$PWD/build/forced-deps/re2" \
  -DFETCHCONTENT_SOURCE_DIR_EIGEN3="$PWD/build/_deps/eigen3-src"
cmake --build "$b" --target holdout_runner -j 7
```

[测试记录](results/tests.log)使用本地 CMake 动态库、GoogleTest 和 protobuf-matchers 链接得到。仓库中对应的测试目标为 `//ortools/sat:coloring_cuts_test`、`//ortools/sat:cp_model_symmetries_test` 和 `//ortools/sat:symmetry_util_test`。测试中显式指定单 worker 或两个交错 worker，覆盖缩放目标、回调、提示、假设、禁用预处理、缺失边、额外约束、无解及全部解枚举。

## 运行和检查

```bash
run_native_suite() {
  python3 -B "$p/run_trial.py" "$1" --jobs "$2" --build "$b" --out "$out"
}
run_native_suite blind 6
run_native_suite fresh 6
run_native_suite screen 3
run_native_suite holdout 4
run_native_suite focus 1
run_native_suite proof 1
python3 -B "$p/audit.py" --out "$out"
python3 -B "$p/diagnose.py" --build "$b" --out "$out"
python3 -B "$p/serial.py" --build "$b" --out "$out"
python3 -B "$p/slack_probe.py" --out "$out"
```

每个任务独立启动单 worker 进程，60 秒墙钟上限。每个模型内部按序号和种子轮转组别。原始采集时若干组的不同模型并发执行，控制负载的复测另放到 `serial.csv`，`focus` 和 `proof` 单独串行。为避免覆盖已有记录，求解脚本要求目标子目录尚不存在。已有数据可直接执行 `python3 -B "$p/audit.py"` 重放证书、逐行验证盲测解、生成主结果表。额外两项诊断使用当前构建的二进制哈希，只能在生成本批结果的同一构建上执行。

## 判读

- [冻结方案](protocol.json)将 P 对 A 和 P 对 H 设为主要比较，另报 U 隔离启发式。在 CLI 上 A、H、U、P 分别是 `Baseline --color=0`、`Hybrid --color=8`、`Baseline --color=16`、`Hybrid --color=24`。Hybrid 对有目标模型自动关闭 Adaptive Lex。
- [逐次配对](results/pairs.csv)按同一模型、种子、预算比较，前一个字母是实验组。求解器返回解时，运行器先在原始 CP 模型上复查变量、约束和目标。审计另验所有组的原模型指纹、最优证明和有效界。缺解与缺界各自记账。`UNKNOWN`、无搜索分支且原始界为零时，该界标为缺失。额外运行的诊断不覆盖盲测结果。
- [汇总](results/metrics.csv)的 SGM 为 `exp(mean(log(1+x))) - 1`。全体 SGM 包括限时样本。只有均证完的配对用于证明耗时比较。`solve_s` 为求解器时间，`wall_s` 包含进程启动、解析、转换和结果回验。`dt` 为确定性时间单位。`rss_mib` 是单个子进程的峰值常驻内存。
- [盲测决策](results/decisions.csv)独立重放选团和着色顺序。`no_seed` 表示没有找到足够大的团，`no_color` 表示本次贪心扩展失败，`side_rejected` 表示候选违反附加约束，三者均不说明无解。`verified` 逐变量比对了原生提交与独立重放。
- [预算诊断](results/diagnosis.csv)只检查出现过退化的模型。额外 Full 组使用 `Hybrid --color=20`，同预算启用完整投影下界和本轮启发式。改变预算和事后选择模型的结果均不作为新的盲测证据。
- [离线重放](results/offline.csv)仅对多一列的模型尝试大小 m−1 的团及着色，并将成功的稀疏解和团证书一并存档。脚本不调用求解器。
