# Adaptive Lex 3.0 的选择条件和复现方法

本轮基于 [9ae3b3cce8](https://github.com/heliotrope21/or-tools/commit/9ae3b3cce809dfdedd72f6208ac64c4e3487bb20) 开发。只使用本地 OR-Tools 原生对称检测。固定输入沿用 [CP-SAT2027 准入清单](../native_bench.py)，直接复用编译好的 FZN。两例密码分析模型继续排除。团队分配是额外的本地 FZN 风险对照，只参加 focus 批次。

## 先按原始日志选模型

[诊断脚本](diagnose.py)按上次归档的 [F 组](../symmetry_v2/results/orbit_screen/results.jsonl)分类。首轮有生成元的 72 例中，8 例是可行性问题，64 例有目标。另有 106 例首轮明确没有生成元，其中一例后续检测到生成元。剩余 20 例缺首轮记录。所有 198 例的诊断及规模在 [coverage.csv](coverage.csv)。

无目标模型中，4 例已经由 V2 提交 Lex，其余 4 例均有原生固定候选。gcc 两例已在无分支情况下证明不可行，另一例没有可交换列矩阵，只有 106 个生成元支撑项，模型有 18156 个变量。ruvuma 有 729 行、7 列的纯布尔可交换矩阵，原生第一次传播可固定 36 个变量。此前因为优先保留原生传播，V2 在四例上均未尝试排序。

带目标的 64 例中，32 例有原生固定，2 例已提交 AUTO，1 例超限，3 例未通过目标检查。余下 26 例中有 6 例的可交换矩阵含整数行。comp07、awhea 和 filters 的 ar 有布尔行，gbac 的整数矩阵只覆盖 54/2956 个变量。两个 filters 的 dct 样本均有 28×2 全整数矩阵、5 个生成元、没有原生固定或 AUTO 计划。这些样本参与了策略设计。换种子和拉长预算只验证重复性。

## 两条新路径

普通 V3 和带目标版都保留 V2 的整数前缀。新策略遵守首轮、原生对称级别和 presolve 条件，沿用对提示、假设、已有对称、全解枚举、保留所有解、收紧域返回、直接求解以及相关 LRAT 选项的保护。两项新枚举均默认关闭。参数示例如下。

```textproto
symmetry_level: 2
adaptive_lex: ADAPTIVE_LEX_V3
structural_symmetry: AUTO_FIXING_V2
log_search_progress: true
log_symmetry_diagnostics: true
```

删掉结构参数即可单测 Lex。只有显式选择 `ADAPTIVE_LEX_V3_WITH_OBJECTIVE` 才允许新增优化路径。保留最优值并不保证相同的限时目标、界或搜索顺序，两个枚举都可能去掉等价解。

**布尔列。** [TryResidualBooleanLex](../../../ortools/sat/cp_model_symmetries.cc)只在原生一般轨道分支完成传播固定和必要的主元蕴含后运行，要求传播固定没有被更大的 AMO 候选替换。只考虑 4–16 列、覆盖至少一半变量、具有至少 8 个完全可用行的布尔矩阵，模型至多 20 万变量。用逐行固定值及主元位置对整列分组。原生矩阵认证完整的列交换，同一组内的列交换保留已定域和主元，也保留原生蕴含中其余未定轨道变量的集合。因此可以独立排序每个组，而不用撤销前面的固定。按各行最小变量编号升序选取前 8 行，使用 128、64、32、16、8、4、2、1 的权重比较相邻列，无新增变量。每一位大于其后所有权重之和，编码的是精确字典序。

**带目标的整数列。** [TryObjectiveLex](../../../ortools/sat/cp_model_symmetries.cc)在结构固定尝试完成且没有提交后运行。要求没有传播和 AMO 候选、没有 AMO 或 ExactlyOne 约束、生成元数至多 32、模型至多 20 万变量。只考虑覆盖至少一半变量的两列纯整数矩阵，至少 3 行。跳过浮点目标，要求当前目标表中只有一个变量，且不在交换支撑上。整列交换不会移动任何外部变量，因而两个方向的目标完全相同。对同一列对选取变量编号最小的三行，保持整个列对的方向不变，调用已有的短前缀编码。每个可行解的交换轨道至少有一个满足排序的代表，并有两个布尔辅助量的可行扩展。

对于 V3，日志中先出现的 `reason=native` 或 `reason=objective` 描述旧入口。后续的 `reason=commit kind=residual` 或 `kind=integer` 才表示新路径实际提交。统计以运行器实际收集到的 `native_lex` 为准。运行器的参数字段记录请求值。诊断开关独立于求解开关。关闭详细日志的批次只检查实际固定数和轮次，无法比较决策原因。metrics.csv 的 active 只计 Lex，arms.csv 的 active 包括结构固定。

## 试验矩阵

| 组 | adaptive_lex | structural_symmetry |
|---|---|---|
| A | 关闭 | 关闭 |
| C | V2 | 关闭 |
| E | 关闭 | AUTO 2.0 |
| F | V2 | AUTO 2.0 |
| G | V3 | 关闭 |
| H | V3 | AUTO 2.0 |
| I | V3_WITH_OBJECTIVE | 关闭 |
| K | V3_WITH_OBJECTIVE | AUTO 2.0 |

所有组继续运行内置 level 2。每次求解只使用一个 worker，组间轮换运行顺序。screen、focus 的独立模型之间存在并发，0.5 或 2 dt 的时间只描述在给定预算内的消耗。repeat、long 在三个新增触发样本上关闭详细诊断。proof 单独串行，固定使用原先有证明加速的 fhnw-binpack4-4。只对两组都完成相同证明的配对报告证明耗时比。SGM 平移量为 1。求解器时间、包含进程启动及转换的墙钟、确定性时间分别记录。

## 复现

在当前工作树按 [V2 的编译说明](../symmetry_v2/reproduce.md)准备依赖及原生运行器，将 CMake 注入入口改成此目录中的 [bench.cmake](bench.cmake)。已经有上一轮构建时，可以直接使用以下命令。并发数是独立进程数。为节省本地运行时间，本轮有多个批次并发。proof 在其他批次结束后单独运行。

```bash
set -eu
p=experiments/satsuma_ref/lex_v3
b=build/forced-h
out="$(mktemp -d)"
cmake -S . -B "$b" -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$p/bench.cmake"
cmake --build "$b" --target holdout_runner -j 7
python3 -B "$p/diagnose.py"
python3 -B "$p/bench_v3.py" screen --build "$b" --out "$out" --jobs 6
python3 -B "$p/bench_v3.py" focus --build "$b" --out "$out" --jobs 2
python3 -B "$p/bench_v3.py" repeat --build "$b" --out "$out" --jobs 3
python3 -B "$p/bench_v3.py" long --build "$b" --out "$out" --jobs 3
python3 -B "$p/bench_v3.py" proof --build "$b" --out "$out"
python3 -B "$p/validate_v3.py" --out "$out" --build "$b"
```

[原生单测](results/tests.log)采用与上次相同的本地 GoogleTest 和 CMake 链接配置。只核验当前归档可运行 `python3 -B experiments/satsuma_ref/lex_v3/validate_v3.py`。校验器重读原始输入 SHA-256 和各批原始结果，检查模型指纹、实际开关、返回解回验标志、可行解与界之间的矛盾、模式隔离、AUTO 决策、历史对照。不可行状态来自求解器，未生成外部证明。不同平台或编译器若有确定性统计漂移，应单独分析。
