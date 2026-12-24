# CP-SAT 原生稳定子固定与行列对称实验

**推荐保留可选的轨道优先 Lex，继续把结构固定放在实验开关后。** 198 个固定输入中，短预算多证出的两个不可行模型都来自原生 Lex。Auto 在另外六个模型上实际使用稳定子，只有一个模型的短时界改善，基线在 2 dt 时追平。双轴固定只在小模型上命中。直接用结构固定代替原生规则会让部分优化问题损失解或界。另一个隔离候选 G 在一个图模型上把下界从 −37 提到 −21，值得用新样本复查。

[六组指标](results/structural/metrics.csv) · [逐例配对](results/structural/pairs.csv) · [运行明细](results/structural/runs.csv) · [筛查配置与清单](results/structural/screen/config.json) · [长预算](results/structural/long/metrics.csv) · [并行重复](results/structural/noise/pairs.csv) · [单元测试](results/structural/tests.log)

基于 OR-Tools v10.0-rc.1 工作区。沿用 [Satsuma 技术对齐](upstream.md) 和 [原生 Lex](native.md) 的检测与安全边界。复用 CP-SAT 生成元，不引入 dejavu，不导出 CNF，不重编译 FZN。沿用原清单中的 98 个 MPS 和 100 个 FZN，按清单排除两项密码分析模型。原始模型和转换后 CP 模型均记录 SHA-256。

## 配置与实现

用以下文本参数启用完整 Auto。两个实验参数在常规求解中均默认关闭。单独设置 `structural_symmetry: AUTO_FIXING` 不会自动打开 Lex。

```textproto
symmetry_level: 2
adaptive_lex: ADAPTIVE_LEX_AFTER_ORBIT
structural_symmetry: AUTO_FIXING
```

| 组 | Lex | structural_symmetry | 行为 |
|---|---|---|---|
| A Baseline | 关 | STRUCTURAL_SYMMETRY_OFF | 保留 CP-SAT 默认对称处理 |
| B Hybrid | 轨道优先 | STRUCTURAL_SYMMETRY_OFF | 无目标且原生轨道候选为空时尝试短 Lex |
| C Stabilizer | 关 | STABILIZER_FIXING | 最多 8 轮稳定子固定 |
| D RowColumn | 关 | ROW_COLUMN_FIXING | 双轴匹配固定或单轴三角固定 |
| E Combined | 关 | COMBINED_FIXING | 先矩阵固定，再在保留这些决定的子群上做稳定子固定 |
| F Auto | 轨道优先 | AUTO_FIXING | 有二元传播固定候选时保留原生策略。其余情况要求新增计划固定数超过原生一般轨道候选数、至少固定 4 个变量，且已证双轴或至少两轮稳定子 |

所有组沿用内置 level 2。C、D、E 仍运行原生检测，成功提交后结束本轮，否则退回原逻辑。F 中 Lex 一旦提交也结束当前对称处理。候选计数不包含原生后续三角固定或目标行排序的潜在收益。没有基于算例名称选择策略。

- [点稳定子](../../ortools/sat/symmetry_util.cc#L242)在生成元支撑集上构造轨道和代表置换。若 `t[x]` 把主元映到 x，则 `t[g(x)]⁻¹ g t[x]` 固定主元。像数预算 262144，新生成元上限 64，超限时只保留已知安全的子群，可能漏掉可用的置换。
- [稳定子固定](../../ortools/sat/cp_model_symmetries.cc#L1480)只接受无条件、同极性、无重复且尚未固定的布尔行。对 AMO 与一个轨道的交集，若轨道中有满足该极性的点，就可搬到代表位，其余交集位置由互斥性排除。仅当未满足的 OR 或 ExactlyOne 剩余文字均在该轨道中时才能强制代表位。每轮都重新计算轨道，并检查保留的置换不会改变已定的 0、1 和未定位置集合。
- [行列结构](../../ortools/sat/cp_model_symmetries.cc#L1364)先验证整列置换。单轴时，按顺序观察打包行，每行最多引入一个此前未用过的列，可以把上三角置零。双轴还要求独立的整行交换和两个方向的互斥证据，所选子块中的真值构成部分匹配，可搬到对角线上，不能强制对角为真。只允许同步换行换列的矩阵不满足这项条件。
- [安全条件](../../ortools/sat/cp_model_solver_helpers.cc#L2106)包括保留全部解、枚举、回传收紧域、保留对称、假设、提示、已有对称、直接求解与相关 LRAT 选项。遇到这些情况禁用新规则。关闭预处理或内置对称时也不进入新规则。只有首轮尝试。整数目标依赖原生目标着色，浮点目标仅接受映射模型中逐项匹配、单位正负尺度、可精确表达的系数。Lex 仍跳过全部优化目标。此处不生成独立证明，也不保留所有对称解。
- [实现上限](../../ortools/sat/cp_model_symmetries.cc#L1546)为 20 万变量、20 万约束、2048 个生成元、30 万支撑项、30 万候选行文字。矩阵分析至多接受 128 个生成元。超限保留原生逻辑或跳过相关步骤。

## 六组结果

全量筛查用单线程、种子 1、0.5 dt、60 秒上限，5 个独立任务并发，同一输入的六组串行轮换。共 1188 次。端到端墙钟包含启动、解析、转换和解回验。SGM 采用 `exp(mean(log(1+x)))-1`。下表时间均为秒，RSS 是单进程观测峰值。存在大量限时未决，整批 SGM 只描述预算消耗。

| 组 | 实际触发 | 已证 | 有解回验 | 退化 / 改善 | 墙钟 SGM | dt SGM | 冲突合计 | 新结构处理合计 | 峰值 MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 0 | 29 | 67 | — | 1.2180 | 0.5097 | 206402 | 0 | 4532 |
| B | 2 | 31 | 67 | 0 / 2 | 1.2260 | 0.5067 | 200643 | 0 | 2944 |
| C | 34 | 29 | 67 | 4 / 2 | 1.2245 | 0.5110 | 218728 | 0.1889 | 3387 |
| D | 10 | 29 | 67 | 4 / 1 | 1.2215 | 0.5104 | 210414 | 0.0441 | 4528 |
| E | 34 | 29 | 67 | 6 / 2 | 1.2209 | 0.5105 | 217713 | 0.1481 | 4535 |
| F | 8 | 31 | 67 | 0 / 3 | 1.2173 | 0.5068 | 201038 | 0.0484 | 4540 |

改善和退化分别表示相对 A 的状态、可行目标、有效界中任一项改善或退化，按优化方向比较，包含获得和丢失，可以重叠。两次 UNKNOWN 不算已证一致。B、F 的新增证明都来自 no-ip。F 的 190 例搜索统计与 A 一致。A、B 共 396 条与上一轮的原始输入、CP 指纹及八个搜索字段逐项一致。

C 共固定 2508 个变量。D 固定 755 个，全部来自单轴，其中 666 个集中在一个模型上。E 的稳定子部分减少到 1151 个，说明先做矩阵固定会限制后续可用交换。F 共做 118 个稳定子固定，未提交矩阵固定。只靠检测到的对称数量无法预测性能。

F 的六个结构触发模型为 `neos-933966`、`gcc-benchmark--instance-l42_3`、两个 saeling 和两个 spot5。即使目标不变，`spot5--408` 的冲突从 315 降到 130，`spot5--505` 却从 400 增到 980，后者 dt 从 0.4201 增到 0.4591。

## 定向验证

[15 例三种子](results/structural/focus/config.json)使用单线程、2 dt、60 秒上限，三任务并发。覆盖全部 F 触发模型、历史对照和部分正负例，属于筛查后的诊断集。A、C、D、E 各证出 15/45，B 和 F 各 21/45。B 至 F 的退化配对依次为 0、11、6、11、0。

### 为什么 cod105 会退化

| 组 | 本轮结构固定 | 预处理后变量 / 约束 | 首次根 LP 值 | 2 dt 下界，三个种子 | 8 线程 1.5 s 证最优 |
|---|---|---:|---:|---:|---:|
| A、B、F | 保留原生轨道处理 | 409 / 850 | −410 | −13 | 3/3，最优值 −12 |
| C | 55 + 44 + 3 | 881 / 1022 | −881 | −18 | 0/3 |
| D、E | 256×2 子块，固定 1 个 | 762 / 1026 | −762 | −18 | 0/3 |

最小化时下界越大越好。[原生轨道传播日志](results/structural/focus/cod105-Auto.log)显示三轮分别固定 385、180 和 49 个变量，合计 614 个。C、D、E 接管本轮后，较弱的固定改变了剩余模型和下一轮可见的对称。相同预算内，种子 1 的 LP 迭代由 A 的 3304 次降到 C 的 1276 次、D/E 的 915 次。三个结果的冲突数均为 0。该差异在根节点就出现，不能解释成 Lex 改变了优化搜索顺序。F 检测到已有轨道传播候选就保留原路径。

`supportcase18` 也说明首解与界要分开看。A、F 在 2 dt 下各有一个种子找到 56，C 和 D 都没有首解，E 得到 58、60、55，五组最终下界均为 0。`gbac--UD6` 中 C 只做两项固定，三个种子的可行目标却从 116、151、155 变为 243、199、175，F 全部保留原结果。

### 两个仍需区分的优化模型

- `neos-933966` 的 F 做 8 轮固定，数量依次为 8、5、2、2、1、1、1、1。0.5 dt 下界从 293 提到 314，2 dt 已追平。10 dt 时 A、C、F 按种子分别得到 1465、1472、1463，界均为 314。这个收益只提前了界的出现。
- `graph20-20-1rand` 的单轴结构为 37×37。C 固定 260 个变量，D 固定 666 个，2 dt 下预处理后分别剩 395 和 483 个变量，A 和 F 仍有 1887 个。三种子可行目标均为 −9，A、C、D、E、F 的界依次为 −37、−21、−22、−22、−37。在 10 dt 下 A 和 F 的三个种子仍是 −37，C 仍是 −21，可行目标相同。[原生轨道策略](results/structural/focus/graph20-20-1rand-Auto.log)有 36 个 AMO 候选，最后选择对目标所在的矩阵行排序。[单独运行稳定子](results/structural/focus/graph20-20-1rand-Stabilizer.log)能连续固定 36 到 29 个变量。

### 长预算证明

单线程串行，三个种子，180 dt 和 120 秒双上限。每一格都有 3 次 INFEASIBLE，按相同证明结果计算墙钟 SGM 之比。两个模型来自同一族，均参与过规则设计。

| 模型 | A 墙钟 SGM | B 墙钟 SGM | F 墙钟 SGM | F 相对 A | A → F 冲突合计 |
|---|---:|---:|---:|---:|---:|
| no-ip-64999 | 6.0065 | 0.2974 | 0.2988 | 20.10× | 267645 → 1375 |
| no-ip-65059 | 26.1312 | 0.3581 | 0.3484 | 75.01× | 1161284 → 2229 |

B 和 F 每例各添加 8 个短 Lex 比较，两个模型的 dt SGM 分别为 0.2077 和 0.2540。两组每个种子的搜索统计都与[上一轮原生 Lex](results/native/proof/results.jsonl)一致。当前没有证据把这两例的收益归给新的稳定子或矩阵固定。

### 并行波动

8 线程、1.5 秒、4 例各 3 种子。A、B、F 各证最优 6 次，C、D、E 各 3 次。F 的 12 次都没有提交新规则，其中 `gbac--UD6` 种子 2 和 3 发生目标和下界退化，种子 1 改善。因此不能宣称各预算全面无退化。

为估计并行波动，另对同一固定 FZN 用种子 1 至 9 串行轮换两份基线 A1、A2 与 F，三组都没有提交新规则。A2 相对 A1 的目标绝对差中位数为 40、界绝对差为 1，F 相对 A1 分别为 35 和 1。A2 有 5 个配对发生至少一项退化，F 有 6 个。相同参数的两份基线之间也有明显差异，样本不足以把波动归因于破对称，也不足以证明并行模式没有风险。

## 独立候选 G，单轴耗尽交换时重试

这个分支在看过筛查和定向结果后设计。保留 A 至 F 的工作树实现和历史构建指纹，用[独立 CMake 入口](fallback.cmake)把 [C++ 补丁](fallback.patch)应用到构建目录内的源码副本。它复用 F 的两个参数，普通构建不包含 G。

当 F 的单轴计划本可比一般轨道固定更多变量，却没有剩余稳定子轮次时，F 会放弃整个计划。G 在写入任何域之前，再用原生成元单独规划稳定子。只有独立计划满足至少两轮、至少 4 个固定且超过原生候选数，才用该计划。两份计划不会叠加。该条件只用预处理信息。

| 模型 | 原生一般轨道候选 | 单轴计划 | 独立稳定子 | G 的处理 |
|---|---:|---:|---:|---|
| [graph20-20-1rand](results/structural/focus/graph20-20-1rand-Auto.log) | 36 | 666 | 260 | 选稳定子 |
| [supportcase18](results/structural/focus/supportcase18-Auto.log) | 89 | 45 | 56 | 保留原生 |
| [neos-1456979](results/structural/focus/neos-1456979-Auto.log) | 140 | 10 | 10 | 保留原生 |

[另跑的 255 次](results/structural/fallback/results.jsonl)覆盖 198 次筛查、45 次定向复测和 12 次长预算。[逐例配对](results/structural/fallback/pairs.csv)只比较单线程搜索指标。两次构建的并发、计时和跟踪日志不同，不比较墙钟。相对 F，只有 `graph20-20-1rand` 的 7 次改变，全部复现 C 的搜索统计。0.5、2、10 dt 的可行目标仍是 −9，界从 −37 改为 −21。其余 248 次与 F 一致，包括 `cod105` 和两个 no-ip。[同一批 56 个单测](results/structural/fallback/tests.log)在候选构建中也通过。

G 的收益只有一个设计样本。下一步应在未参与调参的图着色或分配类实例上验证，尤其检查目标行排序是否已有较强界。建议保留实验入口，暂不作为默认策略。

## 口径与局限

- 6 组主矩阵共 1530 次，612 个返回解经原 CP 模型检查，优化目标复算，MPS 再做原模型回验。另有长预算 36 次、并行重复 27 次，这三部分合计 1593 次，657 个解通过回验。计入独立候选 G 后共 1848 次，754 个解通过回验。诊断日志的重复运行不进入汇总。没有发生解析、转换、进程失败或已知可行解与已证结论冲突。离散化后的 CP 状态不提供原连续模型的独立最优证书。
- [实验构建](CMakeLists.txt)只在隔离构建目录的 LP 副本上增加日志。`first_lp_bound` 限单线程、有完整全局目标、根层第一次 LP 求解即最优。懒加载行和割可能尚未进入 LP。它区别于最终有效界，`root_lp_s` 是从求解开始计的时间戳，日志精度 0.01 秒。A 和 F 在筛查中各有 45 条可比首 LP，均相同。UNKNOWN、无分支且 `raw_bound=0` 的记录保守计为界缺失，A 和 F 各有 23 条，其中可能包含真实零界。
- `first_solution_s` 是首个新解回调时间。A 和 F 在筛查中各有 67 次，SGM 为 0.2829 和 0.2847 秒。`pdi_s` 从求解开始累计至实际结束，首次可行解前取 1，之后取相对原始对偶间隙，符号相反取 1，相等取 0。浮点模型使用内部缩放目标。A、F 的 90 对整数目标累计 106.99、106.29 秒，93 对缩放目标为 93.37、93.57 秒。内置 `gap_integral` 按确定性时间累计对数间隙，可能不包含最后一次事件至结束的尾段。指标的空值不作零处理。
- 结构分析耗时包含未提交的规划，另记内置检测和 Lex 时间。新循环有规模与轮数限制，未额外向确定性时间计费，真实成本体现在求解和端到端墙钟。并发、RSS 波动和短预算会掩盖小差异。A 和 F 的整批墙钟接近，不能推断通用加速。
- [56 个测试](results/structural/tests.log)覆盖两套对称单测，包括稳定子合成、预算回退、部分匹配可达到的所有目标值、负文字、条件行、同步交换反例和输入保护。3×4 小模型中本次只识别到一个 2×2 双轴子块。测试验证已识别部分的安全性，不保证找齐所有可交换行列。用隔离的 Release 库和本机已有的 GTest 编译运行，仅对构建目录中的 protobuf matcher 副本适配了当前 protobuf 的智能指针接口。

## 复现

在仓库根目录使用新目录。可以按[构建说明](protocol.md)向 build.sh 传入本地已准备好的依赖路径。整个实验只用 native_runner。

```bash
exp=experiments/satsuma_ref
work="$(mktemp -d)"
build="$work/build"
out="$work/results"
NATIVE_ONLY=1 bash "$exp/build.sh" "$build"
python3 -B "$exp/structural_bench.py" screen "$out/screen" --build "$build" --jobs 5
python3 -B "$exp/structural_bench.py" focus "$out/focus" --build "$build" --jobs 3 --extra \
  mps/neos-933966.mps \
  mps/graph20-20-1rand.mps \
  mps/neos-1456979.mps \
  fzn/gcc-benchmark--instance-l42_3.fzn \
  fzn/saeling--instance__j0010_m003_w01_g2x2_s018.fzn \
  fzn/saeling--instance__j0010_m008_w02_g2x2_s021.fzn \
  fzn/spot5--408.fzn \
  fzn/spot5--505.fzn \
  fzn/gbac--reduced_UD1-gbac.fzn
python3 -B "$exp/structural_bench.py" portfolio "$out/portfolio" --build "$build"
python3 -B "$exp/structural_report.py" "$out"
python3 -B "$exp/structural_long.py" --root "$out" --build "$build"
python3 -B "$exp/structural_noise.py" --root "$out" --build "$build"

# 可选的 G 组。使用独立构建目录，避免覆盖六组对照的求解器。
NATIVE_ONLY=1 bash "$exp/build.sh" "$work/g" \
  -DCMAKE_PROJECT_ortools_INCLUDE="$PWD/$exp/fallback.cmake"
python3 -B "$exp/structural_fallback.py" --root "$out" --build "$work/g"
```

只复核保存的结果和历史对照时，在本次工作树运行以下命令。

```bash
exp=experiments/satsuma_ref
python3 -B "$exp/structural_report.py" --prior "$exp/results/native/screen/results.jsonl"
python3 -B "$exp/structural_long.py" --prior "$exp/results/native/proof/results.jsonl"
python3 -B "$exp/structural_noise.py"
python3 -B "$exp/structural_fallback.py"
```
