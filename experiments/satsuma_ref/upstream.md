# Satsuma 与 CP-SAT 的兼容边界

对齐版本为 [markusa4/satsuma@bdfd13d](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/README.md) 和 [OR-Tools v10.0-rc.1](https://github.com/google/or-tools/blob/ffea732ce3b6f928e117914521b1f4be67ebcad9/ortools/sat/cp_model_symmetries.h#L31-L53)。本实验的 Satsuma-Ref 名称表示借鉴规则，不能把耗时解释为上游二进制或 dejavu 与 OR-Tools 图算法的性能差距。

## 从上游可借鉴什么

| 环节 | 上游行为 | CP-SAT 中的适用条件 |
|---|---|---|
| 检测 | [有色图](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/symmetries.h#L360-L500)表示正负文字、互补关系和子句。颜色细化只给候选轨道。[专门识别](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/satsuma.h#L133-L194)先处理二元 Johnson 作用、行列交换和行交换，再由 [dejavu](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/symmetries.h#L555-L577) 处理剩余图并校验图自同构。 | 必须确保置换保持完整模型。行大小相同或变量颜色相同不足以认定可交换。CP-SAT 的变量置换不直接支持把变量映到另一个变量的否定。 |
| `fix` | [命令入口](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/satsuma.cpp#L103-L112)启用单位传播、纯文字、重排、迭代及多类固定。矩阵规则检查[同极性只出现一次的子句](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/cnf.h#L391-L402)及[列顺序](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/symmetries.h#L1699-L1784)。[一般规则](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/symmetries.h#L3068-L3240)利用稳定子和子句证据。 | 若某无条件子句的文字在当前稳定子作用下同轨，可把其中一个真文字搬到代表位。若另有互斥证据，其余文字可置假。下一次固定必须保持之前的选择。仅凭同轨不能固定，纯文字消除也可能丢失最优解。 |
| `lex` | [编码](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/predicate.h#L409-L538)按全局顺序抽取置换移动的文字，首项加入 `¬l ∨ π(l)`。后续用辅助变量在前缀相等时继续比较，可按深度和预算截断。 | 同一全序、同一方向下，每个有限解轨道的字典序最小解同时满足所有 `x ≤lex π(x)` 及其前缀。删除恒等位置安全。反向统一比较则保留最大解。部分生成元和截断通常仍留下多个代表。 |

参见 [Anders、Brenner 和 Rattan 的 SAT 2024 论文](https://doi.org/10.4230/LIPIcs.SAT.2024.4)与 [Orbitopal Fixing in SAT](https://arxiv.org/abs/2601.16855)。

## 迁移时的风险与检查

- **目标值与界。** 需对每个接受的置换验证目标不变。例子为布尔变量满足 `x + y = 1` 且最小化 `y`。仅按约束发现交换后加 `x ≤ y` 会把最优值从 0 改成 1。[内置建图](https://github.com/google/or-tools/blob/ffea732ce3b6f928e117914521b1f4be67ebcad9/ortools/sat/cp_model_symmetries.cc#L203-L224)使用完整域和整数目标系数，在原始 proto 上不会自动合并重复目标项或处理浮点目标。原始输入要核实有效系数，无法核实时跳过。MPS 转换的精度问题要与破对称分开评估。保留最优值不保证限时 incumbent 或界不退化。
- **整数、区间与约束。** 同域只是必要条件。必须保持系数、符号、约束方向、激活文字及全局约束中的角色。区间由开始、长度、结束和可选条件定义，还被其他约束按索引引用。[排程图构造](https://github.com/google/or-tools/blob/ffea732ce3b6f928e117914521b1f4be67ebcad9/ortools/sat/cp_model_symmetries.cc#L539-L642)要求被引用区间先出现。不能只抽出布尔子式找交换，也不能把整数直接当文字。对不支持的类型宜跳过。
- **解集与假设。** 只保留每轨至少一个代表会改变解计数、最优解集合和具体返回解。全解枚举、保留全部可行解、假设求解与核、将提示作为硬固定的场景应禁用旁路或额外验证。普通提示也可能被新约束排除。对 `x + y = 1`，独立叠加 `x ≤ y` 和 `y ≤ x` 会误判无解。先添加约束，再让内置检测在修改后的模型上重算，不能复用旧的 symmetry 字段。
- **开关与计时。** [默认等级为 2](https://github.com/google/or-tools/blob/ffea732ce3b6f928e117914521b1f4be67ebcad9/ortools/sat/sat_parameters.proto#L1688-L1701)。等级 1 在预处理使用对称性，等级 2 还会[处理预处理后的模型](https://github.com/google/or-tools/blob/ffea732ce3b6f928e117914521b1f4be67ebcad9/ortools/sat/cp_model_solver.cc#L3324-L3347)，等级 3 放宽规模限制，等级 4 更积极地破除。LP 折叠另有开关且默认关闭。`symmetry_level=0` 还跳过[该分支内的去重和规范化调用](https://github.com/google/or-tools/blob/ffea732ce3b6f928e117914521b1f4be67ebcad9/ortools/sat/cp_model_presolve.cc#L8192-L8217)。NoSym 的差值包含这些连带影响。不可用关闭全部 presolve 代替。内置处理与旁路可能重复计费，应分别记录并比较端到端开销。
- **证明与重构。** [上游承诺等可满足](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/README.md#L32-L40)，删除变量后需重构解，或用 `--add-reduced-as-unit`。[fix 支持 SR、二进制 SR 和实验性 VeriPB，lex 支持 VeriPB](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/README.md#L71-L89)。README 与 [CLI 初始化](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/satsuma.cpp#L83-L88)对默认证明格式描述不同，复现宜[显式指定](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/src/satsuma.cpp#L362-L369)。通常还需后端证明。CP-SAT 的响应、原模型解回验和跨组一致性均不能充当此次模型变换的机器可检验证书。

上游代码采用 [MIT 许可](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/LICENSE)，复制代码需保留版权及许可声明。[构建配置](https://github.com/markusa4/satsuma/blob/bdfd13d1c82ddcbeb56ed47c48b74b6cef4f510b/CMakeLists.txt#L4-L23)使用 C++20、`-march=native` 与浮动的 dejavu `origin/main`。若后续直接集成，应单独固定依赖版本和编译参数，并核对第三方许可。
