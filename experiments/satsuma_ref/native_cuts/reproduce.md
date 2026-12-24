# 原生着色不等式的构建和复核

从 OR-Tools 仓库根目录执行。使用 Python 3.11+，保留 Python 断言。构建需要 CMake、C++20、patch 和本仓库的依赖。当前工作树基于 `v10.0-rc.1`，保留前轮原生 Adaptive Lex 和稳定子逻辑。就地检查已有数据可执行下面的命令。

```bash
python3 -B experiments/satsuma_ref/native_cuts/audit.py
```

[核查程序](audit.py)检查每个组的构建和源码指纹、运行集合、输入与转换后模型哈希、参数和事件、状态、候选解与对偶界一致性。它从 [holdout/raw](../holdout/raw) 在临时目录重建 36 个独立模型，整数重放不同的稀疏解，并对 10 个原生输入核对文件哈希。运行器在每次求解后都校验返回解。固定集使用原始 FZN 和 MPS，按 [roster](../native_bench.py) 的过滤后清单访问 198 个输入。独立集的 `assign1-5-8.mps` 在仓库同级的 `benchmark` 目录中。

## 复跑

```bash
set -eu
exp=experiments/satsuma_ref
c="$exp/native_cuts"
work="$(mktemp -d)"
b="$work/build"
out="$work/results"
models="$work/models"
NATIVE_ONLY=1 bash "$exp/build.sh" "$b" \
  -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$c/with_check.cmake"
cmake --build "$b" --target holdout_runner validate_rows -j 7
python3 -B "$c/prepare.py" --build "$b" --models "$models" --out "$out"
python3 -B "$c/measure.py" screen --build "$b" --models "$models" --out "$out/screen" --jobs 5
python3 -B "$c/measure.py" holdout --build "$b" --models "$models" --out "$out/holdout" --jobs 3
python3 -B "$c/measure.py" focus --build "$b" --models "$models" --out "$out/focus" --jobs 1
python3 -B "$c/measure.py" extended --build "$b" --models "$models" --out "$out/extended" --jobs 3
python3 -B "$c/proof.py" --build "$b" --out "$out"
python3 -B "$c/audit.py" --out "$out"
```

可按[本地依赖说明](../protocol.md)给 build.sh 追加依赖路径。每次使用新的输出目录。上面的运行顺序便于复现，存档运行有部分批次并发，单例证明批次独立串行。每个模型每个组都在独立进程中启动，CP-SAT 使用一个 worker，种子间轮换组顺序，60 秒墙钟上限。screen 对 40 MB 及以上文件另用单并发队列。不同机器和并发度下的墙钟与驻留内存有波动，比较以同预算搜索结果为准。确定性时间是求解器的核算量，单个操作可能跨过设定上限。

[with_check.cmake](with_check.cmake) 在 [cuts.cmake](cuts.cmake) 的实验构建中增加独立的逐行核对程序。存档运行使用同一源码的 cuts.cmake 和额外单独链接的 validate_rows。[prepare.py](prepare.py) 只重建独立 BIP 文件并读取独立原生对照，不重新编译 CP-SAT2027。每个 BIP 都保留旧的行集合用于检查。求解一律传入原模型。校验程序用布尔变量自然界截断冗余域端点，按变量编号规范化、按行多重集合比较，分别复核原始行与新增行。

## 参数与单测

普通 CP-SAT 的 `SatParameters` 可分别设置以下参数。下例只打开全局界。

```textproto
add_coloring_clique_cuts: false
add_coloring_odd_cycle_cuts: false
add_coloring_lower_bound: true
structural_symmetry: STRUCTURAL_SYMMETRY_OFF
```

把 `structural_symmetry` 改为 `STABILIZER_FIXING` 可以单独测试稳定子固定。原生着色推导也可在 `symmetry_level: 0` 下使用。G 的额外重试逻辑沿用[上轮冻结补丁](../fallback.patch)，只在隔离构建中由 `SAT_HOLDOUT_G=1` 和 Auto 组合启用。普通构建的 Auto 仍然对应 F。实验命令行的 `--color` 按位选择团 1、奇圈 2、全局 4。它只存在于实验运行器中。

仓库的 Bazel 测试目标如下。存档单测通过本地 CMake 构建的动态库与 GoogleTest 链接执行。

```bash
bazel test //ortools/sat:coloring_cuts_test \
  //ortools/sat:cp_model_symmetries_test //ortools/sat:symmetry_util_test
```

## 存档口径

- [筛查](results/screen/config.json)、[独立验证](results/holdout/config.json)、[重点复测](results/focus/config.json)、[长预算](results/extended/config.json)、[证明计时](results/proof/config.json)都有各自的 config.json 和 results.jsonl。配置含实跑求解器、代码及二进制指纹。旧版校验器绑定了当时的原生源码哈希，本次请使用本目录的 audit.py。
- [运行表](results/runs.csv)给出各次规模、解析、转换、求解、搜索、对称处理、强制固定、推导耗时与内存。JSONL 额外保留事件和 BIP 稀疏见证。[逐对结果](results/pairs.csv)和[退化明细](results/regressions.csv)按输入、预算、种子匹配，前组相对后组。汇总中的 gained 和 lost 包括新增或失去有效指标，missing 表示双方均缺失，na 表示不适用。
- [历史对照](results/historical.csv)对照先前模型层同标签的图着色实验。历史组在求解前添加行。本次推导在 presolve 内产生，模型指纹应与历史 A 组匹配。即使行集合等价，插入时机、行顺序和确定性时间记账也会影响搜索。
- [汇总表](results/metrics.csv)按组给出全部样本和双方均证完样本的 SGM。后者只覆盖相同证明状态的配对。SGM 使用平移 1。all_forced 是推导下界等于列数的事后分层，slack 是其他图。triangle_free 和 clique 依据已核对的图证据分层。多个种子不增加独立模型数量。
