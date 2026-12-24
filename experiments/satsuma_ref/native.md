# CP-SAT 原生 Adaptive Lex 与五组对照

**建议在生产构建中去掉 dejavu 依赖，保留可选的原生轨道优先模式。** 在本轮触发的两个模型上，原生实现复现了外部检测版的无解证明加速。它们属于同一族，且参与过原型设计。其余 196 个模型的单线程短预算搜索统计与基线完全相同。没有依据把该策略默认开启，也不能据此断言两个检测器在任意模型上等价。

基于 OR-Tools [v10.0-rc.1](https://github.com/google/or-tools/tree/ffea732ce3b6f928e117914521b1f4be67ebcad9) 的工作区改动，源码与二进制指纹保存在[本轮配置](results/native/screen/config.json)。原始案例分析见[上一轮报告](adaptive.md)。本轮复用同一组固定 MPS 和 FZN 文件。

[五组汇总](results/native/metrics.csv) · [逐例配对](results/native/pairs.csv) · [全量原始响应](results/native/screen/results.jsonl) · [定向消融](results/native/focus/results.jsonl) · [长预算证明](results/native/proof/results.jsonl) · [多线程复测](results/native/portfolio/results.jsonl) · [无外部检测器复核](results/native/standalone/verified.jsonl)

## 使用方式

在从本仓库重新编译的 CP-SAT 上设置 [SatParameters.adaptive_lex](../../ortools/sat/sat_parameters.proto#L1696)。无需更改输入模型，普通 OR-Tools 构建无需实验目录或 dejavu。以下两行是文本格式参数。

```textproto
symmetry_level: 2
adaptive_lex: ADAPTIVE_LEX_AFTER_ORBIT
```

| 实验名 | 实际行为 |
|---|---|
| Baseline | `symmetry_level=2`，`ADAPTIVE_LEX_OFF`，默认参数 |
| Level4 | `symmetry_level=4`，关闭新规则，使用原生激进破除 |
| NativeLex | 默认 level 2，`ADAPTIVE_LEX_FIRST`，首先尝试短 lex，未命中则按原有方法处理 |
| Adaptive | 上一轮的 dejavu 旁路，原始 CP 模型进入 presolve 前检测、重组并编码，仍使用默认 level 2，内部 lex 关闭 |
| Hybrid | 默认 level 2，`ADAPTIVE_LEX_AFTER_ORBIT`，先计算原生轨道传播和 AMO 交集能固定的变量，候选为空才尝试短 lex |

原生两组都复用原有 `FindCpModelSymmetries` 和列可互换矩阵（orbitope），没有第二次建图。外部组和内部组的**检测时机和可见模型不同**，所以这一实验回答的是能否替换整条路径，无法单独归因于图检测器速度。

## 为什么可以补回第 9 列

[原生矩阵提取](../../ortools/sat/symmetry_util.cc#L33)按生成元顺序贪心增长且依赖二循环的排列。两个 no-ip 在第一轮都只得到 8 列。[扩列逻辑](../../ortools/sat/cp_model_symmetries.cc#L1150)对已有矩阵重试未利用的整列交换。一个候选必须恰好由每行一个互不相交的二循环组成，所有旧端点必须覆盖同一整列，另一侧全部是矩阵外的新变量。按配对关系恢复每一行。这样的置换与已有列交换生成扩展后所有列的排列，单纯同轨或域相同不足以扩列。

[结构选择和编码](../../ortools/sat/cp_model_symmetries.cc#L1191)只在首次原生对称处理中尝试。至多 32 个生成元、40 万个变量，要求至少四列、覆盖至少一半变量、至少三个非布尔行，布尔行数不低于非布尔行数。跳过固定行和不安全的整数键。按行内最小变量下标选择前三个整数行，按变量下标元组确定列顺序，并要求相邻列键值按字典序降序。每次比较增加两个辅助布尔和五条线性约束。按同一组键排序的列排列总存在，平局允许继续，严格胜出后可以停止。

[64999](results/native/standalone/no-ip-64999.log) 的矩阵从 248×8 扩至 248×9，[65059](results/native/standalone/no-ip-65059.log) 从 253×8 扩至 253×9。两例都只需 8 个相邻比较、16 个辅助量、40 条约束。第二个模型的原生矩阵行数已经反映预处理后结构。关闭内置对称的单例复测没有触发两种原生 lex。

**与原生固定互斥。** 一旦追加 lex，本轮直接返回，后续重新检测剩余对称。Hybrid 在有轨道固定候选时让原生规则继续执行，避免将两次独立选择的代表强行叠加。[输入保护](../../ortools/sat/cp_model_solver_helpers.cc#L2106)在模型复制前跳过整数和浮点目标、假设、hint、已有 symmetry、保留全部解、枚举、收紧域回传、保留对称、直接求解和相关证明选项。关闭 presolve 或设 `symmetry_level=0` 时原生入口不运行。该规则保留可满足性，可能改变可枚举解的数量，不输出额外的形式化证明。

## 同预算的无解证明

| 模型 | 模式 | 已证无解 | 墙钟 SGM (s) | dt SGM | 冲突总数 | 墙钟加速 |
|---|---|---:|---:|---:|---:|---:|
| no-ip-64999 | Baseline | 3/3 | 6.3432 | 15.0878 | 267645 | — |
| no-ip-64999 | Level4 | 1/3 | 110.4259 | 170.7386 | 278955 | — |
| no-ip-64999 | NativeLex | 3/3 | 0.3007 | 0.2077 | 1375 | 21.10× |
| no-ip-64999 | Adaptive (dejavu) | 3/3 | 0.3146 | 0.2077 | 1370 | 20.16× |
| no-ip-64999 | Hybrid | 3/3 | 0.2971 | 0.2077 | 1375 | **21.35×** |
| no-ip-65059 | Baseline | 3/3 | 26.1031 | 71.1729 | 1161284 | — |
| no-ip-65059 | Level4 | 3/3 | 66.2415 | 97.9007 | 226648 | 0.39× |
| no-ip-65059 | NativeLex | 3/3 | 0.3687 | 0.2540 | 2229 | 70.80× |
| no-ip-65059 | Adaptive (dejavu) | 3/3 | 0.3549 | 0.2438 | 2088 | 73.54× |
| no-ip-65059 | Hybrid | 3/3 | 0.3558 | 0.2540 | 2229 | **73.37×** |

Level4 在 64999 上的第 1 个种子触达 180 dt，第 3 个种子触达 120 秒，两个 UNKNOWN 只计入预算消耗。65059 上，Level4 虽然冲突少，实际墙钟却是基线的 2.54 倍。NativeLex 和 Hybrid 在两个模型上的搜索指标完全一致，毫秒级的墙钟差异不足以给它们排序。与同轮 dejavu 版相比，Hybrid 在 64999 上约省 5.6% 墙钟，在 65059 上约多 0.3%。只有三个种子，不能据此声称检测器具有普遍性能优势。

确定性时间（dt）按 CP-SAT 响应计数，进程墙钟包括解析、转换、校验、旁路和求解。使用平移 1 的几何平均 `exp(mean(log(1+x)))−1`。只有三次均完成同一证明的配置才列加速比。长预算统一为 180 dt 和 120 秒保护，单 worker、种子 1/2/3，按模型和种子轮换模式顺序，串行执行。短预算数据不用于计算长证明加速倍数。

### 2 dt 的定向验证

| 模型 | 基线和 Level4 各自证无解 | NativeLex | dejavu | Hybrid |
|---|---:|---:|---:|---:|
| no-ip-64999 | 0/3 | 3/3，0.20772 dt | 3/3，0.20766 dt | 3/3，0.20772 dt |
| no-ip-65059 | 0/3 | 3/3，0.25405 dt | 3/3，0.24377 dt | 3/3，0.25405 dt |

原生版相对 dejavu 的确定性时间分别约高 0.03% 和 4.2%。在本轮 2 dt 复测中，NativeLex 的原生检测每次平均约 9.40 / 9.23 ms，额外选行、扩列与编码约 0.046 / 0.037 ms。外部组的原生检测约 4.44 / 4.61 ms，还需 8.15 / 9.13 ms 的旁路。原生额外耗时计入求解墙钟，没有另加确定性计费。外部组的旁路时间从墙钟上限扣除，未计入求解器 dt。各段覆盖范围不同。

## 优化目标与界

`cod105` 的五组在 2 dt 都三次返回 UNKNOWN，界均为 −13。8 worker、1.5 秒下，五组共 15 次全部回验目标 −12 并证明最优，下界也均为 −12。原生两个模式在此例没有新增约束，保留原生轨道处理。参阅种子 1 的 [Baseline](results/native/standalone/cod105.Baseline.log)、[NativeLex](results/native/standalone/cod105.NativeLex.log) 和 [Hybrid](results/native/standalone/cod105.Hybrid.log) 轨迹。保护来自对优化问题的主动跳过。还没有验证在优化问题上主动添加 lex 能稳定保界。

Level4 单线程短预算有 5 例至少一项退化，其中 3 例解值退化，3 例界退化，两者有重叠。全部为最小化。数值为基线 → Level4，空白项表示双方均无可行解。

| 模型 | 可行目标 | 下界 |
|---|---:|---:|
| gbac UD6 | 221 → 298 | 26 → 25 |
| gbac csplib12 | 2 → 8 | 0 → 0 |
| gbac reduced UD1 | | 737 → 596 |
| gbac reduced UD9 | | 553 → 529 |
| neos-4738912-atrato | 772116474.76 → 1017961288.46 | 136997598.99 → 138596266.63 |

Level4 也有 6 例至少一项改善，其中 atrato 同时出现解值变差和下界改善。此处比较的是截止时的搜索结果，不能推断数学最优值改变。

## 固定集上的共同预算

只读使用固定的 98 个 MPS 与 100 个 FZN。清单先排除两项密码分析任务，未打开或求解它们。按 manifest 核对大小、SHA-256 和转换后原模型指纹。每个模型都运行五组，共 990 次。每次独立进程、单线程、种子 1、0.5 dt，求解墙钟保护 60 秒。至多五个不同输入并发，其中 40 MB 以上输入最多同时一个。表中“未决”包含预算结束仍为 UNKNOWN 的运行。确定性时间按阶段性检查，可能略超限。

| 模式 | 最优 / 无解 / 可行 / 未决 | 墙钟 SGM (s) | dt SGM | 冲突总计 | 内置检测合计 (s) | 新增处理合计 (s) | 峰值 RSS (MiB) |
|---|---|---:|---:|---:|---:|---:|---:|
| Baseline | 27 / 2 / 40 / 129 | 1.2785 | 0.50972 | 206402 | 7.607 | 0 | 4459 |
| Level4 | 27 / 2 / 40 / 129 | 1.2975 | 0.51002 | 190886 | 7.625 | 0 | 4467 |
| NativeLex | 27 / 4 / 40 / 127 | 1.2992 | 0.50665 | 200643 | 7.874 | 0.00036 | 2952 |
| Adaptive (dejavu) | 27 / 4 / 40 / 127 | 1.3007 | 0.50667 | 200715 | 8.004 | 0.28637 | 4427 |
| Hybrid | 27 / 4 / 40 / 127 | 1.2744 | 0.50665 | 200643 | 7.778 | 0.00032 | 4466 |

三种自适应模式各只启用 2 次。每组与基线有 196 对在状态、可行目标、有效界、原始界字段、冲突、分支、LP 迭代、确定性时间上完全相同。将本轮 Baseline 和 Adaptive 与上一轮相同配置的 396 条记录逐条比对，模型指纹、状态、目标、界和确定性搜索指标均相同。另 2 对为 UNKNOWN → INFEASIBLE。所有 183 个优化模型原样回退，其中 65 对有可行目标、160 对有可比较的界，均无变差或丢失。另 23 对双方都无有效界。若严格要求同状态、非 UNKNOWN 且解和界无退化，各自有 69 对满足。短预算墙钟和单次最大 RSS 受并发、分页和系统负载影响，无法据此主张全套普遍加速或节省内存。

## 构建、测试与复核

- 五组使用同一个实验二进制，只有 Adaptive 分支会进入包含 dejavu 的旧旁路。主线没有新增第三方依赖。额外构建的 `native_runner` 通过编译条件排除原型分支，链接行不含 `ref_strategy`。本机用 `nm -C` 检查，对照程序有 270 个含 dejavu 的符号，独立程序、`libortools` 与 `libortools_core` 都为 0。
- 关闭外部构建目标后，在同一隔离目录以 `NATIVE_ONLY=1` 重配并构建。此时 `DEJAVU_DIR` 为空，构建图不再包含 `ref_runner` 和 `ref_strategy`，编译数据库不含 dejavu。两份 OR-Tools 动态库的 SHA-256 不变。独立程序按相同短预算重跑 198 例，逐例核对原始模型指纹、规模、方向、状态、解、界、搜索计数、确定性时间、回验与 lex 数等 [14 个字段](results/native/standalone/config.json)，**198/198 完全一致**。另外三次 2 dt 诊断确认 `cod105` 基线和两种原生模式都保留 614 个轨道固定，下界均为 −13。
- [原生测试](../../ortools/sat/cp_model_symmetries_test.cc#L1089)共 [40 个通过](results/native/native-gtest.log)。其中 4 个新增测试覆盖默认关闭和迭代控制、投影语义、轨道优先、复制前保护。两种模式各穷举四块模型的 256 组键与每组 64 种辅助赋值。另用互斥行验证 NativeLex 加入 3 个比较、Hybrid 优先固定 3 个布尔变量。已在本机复用既有 GoogleTest，匹配器源码在隔离构建目录将旧版裸指针接口改为 `std::make_unique` 以匹配 Protobuf 35，仓库依赖源码未改动。Release 编译仍有告警。
- 五组共 **1080 次**，包括 990 次全量对照、45 次定向验证、15 次多线程复测和 30 次长预算证明。350 个返回解经过 CP 可行性与目标复算，MPS 另回验原模型。没有解析失败或已证结论冲突。受连续变量转换精度影响，CP 状态不构成原始连续模型的独立证书。未决不能判为数学等价。

### 复现命令

在源码根目录运行。常规构建 CP-SAT 直接使用原有构建方式。以下使用实验转换器和独立目录，需要 Python 3.11+。初次构建如需提供已准备好的依赖目录，按[构建说明](protocol.md)在 `build.sh` 后追加 CMake 参数。

```bash
exp=experiments/satsuma_ref
work="$(mktemp -d)"
build="$work/build"
out="$work/results"
bash "$exp/build.sh" "$build"
python3 -B "$exp/native_bench.py" screen "$out/screen" --build "$build" --jobs 5
for suite in focus portfolio proof
do
  python3 -B "$exp/native_bench.py" "$suite" "$out/$suite" --build "$build"
done
python3 -B "$exp/native_report.py" "$out"
NATIVE_ONLY=1 bash "$exp/build.sh" "$build"
python3 -B "$exp/native_replay.py" --root "$out" --build "$build" --jobs 4
python3 -B "$exp/native_report.py" "$out"
```

只需要无 dejavu 的原生程序时，可从空目录直接运行 `NATIVE_ONLY=1 bash experiments/satsuma_ref/build.sh /tmp/ortools-native-lex`。只复核已保存的数据及改动前的历史基线时，运行 `python3 -B experiments/satsuma_ref/native_report.py --historical --prior experiments/satsuma_ref/results/adaptive/screen/results.jsonl`。这里的 `--historical` 要求各批次源码指纹一致，允许当前工作树继续开发。汇总会检查配对清单、参数、原模型指纹、实际模式、构建签名、跨预算最优值与界相容性，按优化方向分别计算改善、退化、丢失和双方均缺失。五组结果目录必须是新目录。CSV 中 `lex` 和 `aux` 指旧旁路，`native_lex` 是内部日志记录的比较数，`native_aux` 由每个比较两个辅助量推算。`matched_proofs` 与 `*_proof_speedup` 只统计两侧都已证明、结论相同的配对。
