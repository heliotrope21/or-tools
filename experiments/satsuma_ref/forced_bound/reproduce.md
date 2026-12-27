# 复现候选 H 和隔离的 H+

在包含本轮改动的 OR-Tools 根目录运行。沿用 [CP-SAT2027 与独立对照的本地路径](../native_cuts/reproduce.md)。固定集无需重新生成。依赖为 Python 3.11+、CMake、C++20、patch 和仓库版本对应的原生依赖，不需要 dejavu。Python 核查请保持断言启用。

## 重建数据并核查存档

[清单](manifest.json)固定 22 个公开图的原始哈希、模型哈希、见证、团或奇圈证书。[inputs.py](inputs.py) 通过 [CMU COLOR](https://mat.tepper.cmu.edu/COLOR/instances.html) 下载缺失图并核对哈希。已有数据时可省略 `--download`。前一轮的 21 个原始文件仍需按[独立清单说明](../README.md)放在本地 `experiments/satsuma_ref/holdout/raw/`。另有本地路径 `../benchmark/assign1-5-8.mps` 和 `datasets/selected-cp-sat/`。

```bash
set -eu
exp=experiments/satsuma_ref
h="$exp/forced_bound"
python3 -B "$h/inputs.py" --raw build/forced-raw --models build/forced-models \
  --previous build/h-old-inputs --download
python3 -B "$h/validate.py"
python3 -B "$h/check_pilot.py"
```

两个核查程序会重新生成 CSV，保留 JSONL 不变。主实验锁定基准输入、参数、代码哈希和同批次的求解器指纹。历史版本的核查器有自己的源码指纹，复跑上一轮原生着色实验使用 `cfabf7efc8`。本轮的 config 记录了基准提交和实际工作树文件哈希，单独取出旧提交不包含 H。

## 构建与求解

为两个版本使用隔离的构建目录。下面复用本轮本地已准备的源树。若没有预先打补丁的依赖目录，可去掉四个 FETCHCONTENT 参数，允许 CMake 按项目版本取得依赖。

```bash
work="$(mktemp -d)"
b="$work/h"
out="$work/results"
build_color_experiment() {
  NATIVE_ONLY=1 JOBS=7 bash "$exp/build.sh" "$1" \
    -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$h/$2.cmake" \
    -DFETCHCONTENT_SOURCE_DIR_ABSL="$PWD/build/forced-deps/absl" \
    -DFETCHCONTENT_SOURCE_DIR_PROTOBUF="$PWD/build/forced-deps/protobuf" \
    -DFETCHCONTENT_SOURCE_DIR_RE2="$PWD/build/forced-deps/re2" \
    -DFETCHCONTENT_SOURCE_DIR_EIGEN3="$PWD/build/_deps/eigen3-src"
  cmake --build "$1" --target holdout_runner -j 7
}
build_color_experiment "$b" h
measure_color_suite() {
  python3 -B "$h/experiment.py" "$1" --jobs "$2" --build "$b" --out "$out" \
    --previous build/h-old-inputs --models build/forced-models
}
measure_color_suite fresh 3
measure_color_suite screen 4
measure_color_suite focus 1
measure_color_suite holdout 4
measure_color_suite extended 3
measure_color_suite proof 1
python3 -B "$h/long_graphs.py" --build "$b" --models build/forced-models --out "$out" --jobs 3
python3 -B "$h/validate.py" --out "$out"
build_color_experiment "$work/primal" primal
python3 -B "$h/test_pilot.py" --build "$work/primal"
python3 -B "$h/pilot.py" --build "$work/primal" --models build/forced-models \
  --previous build/h-old-inputs --out "$out" --jobs 4
python3 -B "$h/check_pilot.py" --out "$out"
```

存档主实验在 macOS arm64 Release 上执行。Abseil 20260817.0 和 Protobuf v35.1 的 GitHub 源码归档 SHA-256 分别为 `f7e05179df39c45434cad433f5783840bb3788ef322976f9138bc6b72b3a107d` 和 `22775f9376938295efa2d59a59bde4cd075a42df5a9b4d27aa9b99fa6a413bd2`，另有 RE2 2025-11-05、Eigen 3.4.0。各自使用仓库对应补丁。H+ 首次使用同一编译和链接参数仅替换原生着色对象，随后通过 [primal.cmake](primal.cmake) 生成相同的着色源码，重新构建并独立重放。[136 次复验](results/pilot/replay.json)的求解统计及见证一致。

## 参数和边界

普通原生 H 可使用以下 textproto。仅需要着色增强时省略 `adaptive_lex`。其余着色开关默认关闭。H+ 只在额外的实验构建下可用。

```textproto
add_coloring_forced_bound: true
adaptive_lex: ADAPTIVE_LEX_AFTER_ORBIT
structural_symmetry: STRUCTURAL_SYMMETRY_OFF
```

`--color=8` 是 [h.cmake](h.cmake) 隔离运行器的命令行位。CP-SAT 的原生参数使用上面的字段。GL 的 G 额外重试由先前冻结的构建补丁提供，只在相应 Auto 组启用。每个组一个 worker、每次单独启动进程。部分批次并发，proof 单独串行。主实验同一模型的运行按种子和序号轮换组顺序，H+ 是事后单独测量的批次。墙钟包括读取及结果回验，不同批次的墙钟和峰值内存只作参考。求解器的确定性时间可能在不可中断的单步工作中越过限额。

[初始 22 图](results/fresh/config.json)、[原固定集](results/screen/config.json)、[旧独立集](results/holdout/config.json)、[诊断长预算](results/extended/config.json)、[重点复测](results/focus/config.json)、[证明计时](results/proof/config.json)、[新图长预算](results/long_graphs/config.json)、[提示试验](results/pilot/config.json)各自存储配置和 JSONL。逐例比较前组相对后组。目标和界分别按方向评估，gained 或 lost 表示新增或失去有效值，missing 表示双方都缺失。H+ 的 primal 列只表示通过检查并加载提示。达到预算时未返回的已加载提示不计入求解成功次数。

对应仓库的单测目标为 `//ortools/sat:coloring_cuts_test`、`//ortools/sat:cp_model_symmetries_test`、`//ortools/sat:symmetry_util_test`。本轮通过本地 CMake 生成的动态库和 GoogleTest 链接运行。
