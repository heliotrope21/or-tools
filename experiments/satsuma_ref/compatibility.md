# CP-SAT 对称性旁路的适用条件

以下源码位置固定在 OR-Tools [v10.0-rc.1，ffea732ce3](https://github.com/google/or-tools/tree/ffea732ce3b6f928e117914521b1f4be67ebcad9/ortools/sat)。本文给出正确性条件和审查要点。实际启用的模型范围、编码规模及实测覆盖以实验程序和结果表为准。

**静态破对称可以保留可行性和最优值，但会删除解。** 必须使用在完整约束、变量域和目标上都成立的置换。即便满足这一条件，也无法保证在同一时间预算内得到同样好的解或界。

## 当前版本已经做了什么

| 位置 | 实现与实验含义 |
|---|---|
| [参数定义](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/sat_parameters.proto#L1688-L1718) | `symmetry_level` 默认 2。1 在预处理阶段利用对称性，2 还允许为搜索准备对称信息，3 放宽大图限制，4 增加更激进的列排序。每次检测的确定性时间限额默认 1.0。`keep_symmetry_in_presolve` 和 `use_symmetry_in_lp` 默认关闭。 |
| [建图与检测](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L862-L957) | CP-SAT 在有向着色图上调用 `GraphSymmetryFinder`，仅保留作用在变量编号上的非空循环。忽略孤立变量，无法直接返回 `x ↔ ¬y` 这种带取反的置换。[接口说明](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.h#L31-L53) |
| [预处理主循环](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_presolve.cc#L8155-L8217) | 传播、展开后，级别大于 0 时先做重复列、重复约束检测和规范化，再选择保留群或利用对称性。常规利用路径要求不保留全部可行解。设为 0 也会跳过这段额外的去重调用，因此 Baseline 与 NoSym 的差值不能完全归因于破对称子句。 |
| [对称性利用](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L1148-L1341) | 同步目标和变量域，临时补充仿射关系。通过轨道传播、与至多一个和恰好一个约束求交尝试固定。还有 [目标行排序](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L1361-L1406)、[列置换矩阵的三角固定和排序](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L1702-L1831)。与旁路存在功能重叠，原模型和展开后的生成元可能不同。 |
| [预处理后再次检测](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_solver.cc#L3324-L3348) | 级别大于 1、未要求预处理后停止且还有时间时，检测剩余对称性或复用保留下来的群。关闭 `cp_model_presolve` 不能替代 `symmetry_level=0`。旁路若直接调用检测函数，必须用独立开关控制，函数内部不会因级别为 0 自动返回。 |
| [搜索加载条件](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_solver_helpers.cc#L1174-L1186) | 只有级别大于 1、非 core 优化、不枚举且 `linearization_level=0` 才加载 SAT 对称传播器。[加载器](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_loader.cc#L320-L375) 丢弃支持集含非布尔变量的整个生成元。单 worker 默认线性化级别为 1，不能把检测到的生成元数当成动态传播数。 |
| [多 worker 的配置](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_search.cc#L954-L982) | 剩余对称性会影响 `max_lp_sym` 的候选顺序。[LP 折叠](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_solver_helpers.cc#L269-L305) 还依赖线性化级别、参数和变量映射。预先破坏列对称可能削弱 LP 或引起组合搜索策略变化，单线程收益不能直接外推。 |

## 在原始 CpModelProto 上加约束的边界

1. **目标必须逐项不变。** [变量着色](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L203-L224) 使用完整区间列表及整数目标系数。重复变量按最后一次写入着色，原始目标须先按带符号引用合并并检查溢出，或跳过重复项。仅凭可行域对称会出错。例如二元变量满足 `x+y=1`，最小化 `2x+y`。若强加 `x≥y`，最优值会从 1 变成 2。
2. **MPS 的整数变量也可能带浮点目标。** [MPS 转换](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/lp_utils.cc#L3933-L4007) 写入 `floating_point_objective`，常规路径[稍后才整数化](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_presolve.cc#L8016-L8047)。原始图着色未读取该字段。可以在仅供检测的副本中按精确系数分色，或对每个生成元的整个支持集核对原系数，缺项视为 0，不能按容差合并。无法确认时跳过。求解应保留原目标、方向、偏移、缩放和目标域。含连续变量或非精确缩放时，转换模型的证明不能直接作为原始 MIP 的证明。
3. **原始模型未必符合预处理后建图的前提。** 先验证输入。无激活文字的 `bool_and` 可能触发 [CHECK](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L511-L525)，线性零系数可能触发 [DCHECK](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L452-L463)。先保真规范化检测副本或直接跳过。遇到 [element、table、automaton、inverse、dummy](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L760-L788) 建图会中止。不能删去这些约束后把所得置换直接用于原模型。跳过、预算耗尽和完整搜索未发现生成元应分开记录。
4. **整数、区间和条件约束要一起验证。** 置换须保留域中的孔洞、线性项的符号和系数、常量、约束上下界、激活文字及其极性。区间是约束索引，须同时维护开始、长度、结束、可选性以及 [NoOverlap、二维配对、Cumulative 需求与容量](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L539-L643)。只在布尔投影上比较时，仍要先验证完整置换。不能从混合置换删去整数循环后就假设剩下的是独立对称。对未验证的类型，保守跳过整个候选。
5. **多解、假设与提示。** 枚举、保留全部可行解、依赖解的个数或身份、提取假设冲突核、要求原模型全域收紧时，默认绕过旁路。[假设与枚举会触发保解设置](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_solver_helpers.cc#L2111-L2145)。普通 hint 可能被切掉，并因新增辅助变量变为不完整。若 [固定 hint](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_solver.cc#L3157-L3178)，它已是硬限制。除非能保持这些固定值，否则须跳过。搜索注解会影响分支顺序和性能，即使数学可行域未变。
6. **不得复用失效的群或证明。** 加约束后只对新模型重检剩余对称性，不把旧生成元写回内部 `symmetry` 字段，也不跨预处理映射、LNS 子问题或 worker 复用局部变量编号。[LRAT 参数约束](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/parameters_validation.cc#L202-L224) 本身不证明旁路新增的限制。要求原模型可检查证明时，须另证每一步破对称和辅助变量扩展，未提供证明链就旁路禁用。

## 为什么前缀安全，什么时候能固定

设 `G` 由验证通过的置换生成，所有置换保持可行性与同一目标值。统一选定布尔坐标的全局顺序，记投影为 `B(x)`。每个可行解轨道有限，取其中使 `B(x)` 字典序最大的一个解。对任意 `g∈G` 都有 `B(x) ≥lex B(gx)`，相同长度的左右前缀也成立。由此可只用一部分生成元，或限制前缀长度。采用最小代表时全部比较方向相反。**只能保证每个轨道至少留下一个解，通常无法保证唯一。**

比较时可以省略被该置换逐点固定的坐标。所有生成元必须共享同一顺序和方向，不能独立重排每个循环、忽略前面的非平凡差异或将字典序替换成逐位大小。对前缀相等的布尔标志 `e_i`，标准编码取 `e_0=true`，施加 `e_i ⇒ (a_i≥b_i)`，再令 `e_{i+1} ⇔ e_i ∧ (a_i=b_i)`。投影回原变量时去除所有辅助量。

固定需要额外依据。若全局第一个比较坐标是 `p`，最大代表满足同轨任意 `x_j ⇒ x_p`。若无条件至多一个约束包含正文字 `x_p,x_j`，则可固定 `x_j=0`，只有排除全零后才可固定 `x_p=1`。任意下一步都应在保持先前坐标的稳定子群中推导，或证明它与同一代表相容。一个反例是两个二元组都恰选一个，且 `a₁=b₂, a₂=b₁`。同时交换两组的列是对称，但独立要求两组都选第一列会使原本可行的问题不可行。

## 如何解读验收指标

- 在相同预算和参数下，分别比较旁路与 Baseline、旁路叠加 NoSym 与 NoSym。若旁路根本没有加约束，该行只能衡量检测或跳过成本。总成本须包括旁路，不能只计求解器响应的时间。
- [图检测计时](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_symmetries.cc#L884-L947) 从建图后开始，使用局部时钟。[合并上限](https://github.com/google/or-tools/blob/ffea732ce3/ortools/util/time_limit.h#L583-L589) 不会把耗时写回外层。日志中的检测时间不能代表完整建图、固定和编码开销，也不能由 Baseline 减 NoSym 得出。并行时响应的冲突数通常只覆盖首个子求解器，见 [响应定义](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model.proto#L815-L846)。
- 对每个解在未加约束的原始 CP 模型复核可行性并重算目标。[SolutionIsFeasible](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model_checker.cc#L2054-L2082) 只检查目标是否落在允许域内，未比较返回值。最小化要求当前解不升、下界不降，最大化相反。没有可行解时不可把 `objective_value` 当作当前解，缺失界也不能当成有效的零。
- [状态语义](https://github.com/google/or-tools/blob/ffea732ce3/ortools/sat/cp_model.proto#L700-L756) 区分可行性已证、最优已证、仅找到解和未决。纯可行性问题的 `OPTIMAL` 表示成功找到解。优化问题还须检查 gap 阈值和缩放。限时状态不同、解或界变差都应标为未通过严格验收。已证结果彼此矛盾、界越过对方可行解或复核失败须优先排查正确性。`UNKNOWN` 与 `UNKNOWN` 无法验证等价性。
