# 如何复现

在 OR-Tools 源码根目录运行。实验位于 `experiments/satsuma_ref`，没有修改顶层构建、求解器实现、参数 proto、旧版 `build/` 中的二进制或数据集。无需重新生成 FlatZinc。构建使用 CMake、C++20、Python 3.11+ 及系统 zlib 和 bzip2 开发库，macOS 用 CommonCrypto，其他 Unix 平台需 OpenSSL 开发库。实测平台是 macOS 26.3.1 arm64、8 个逻辑 CPU、AppleClang 21、CMake 4.2.3、Python 3.14。

## 准备和执行

```bash
exp=experiments/satsuma_ref
work="$(mktemp -d)"
git rev-parse HEAD
bash "$exp/build.sh" "$work/build"
python3 "$exp/run.py" "$work/screen" --build "$work/build" --screen --dt 0.025 --seconds 3 --seeds 1
python3 "$exp/run.py" "$work/serial" --build "$work/build" --ablate
python3 "$exp/run.py" "$work/default" --build "$work/build" --workers 0 --dt 0 --seconds 1.5
python3 "$exp/run.py" "$work/followup" --build "$work/build" --roster "$exp/followup.txt" --dt 2
python3 "$exp/run.py" "$work/noip" --build "$work/build" --roster "$exp/noip.txt" --dt 30 --seconds 30
python3 "$exp/summarize.py" "$work/serial"
python3 "$exp/summarize.py" "$work/default"
python3 "$exp/summarize.py" "$work/followup"
python3 "$exp/summarize.py" "$work/noip"
python3 -B "$exp/audit.py" "$work"
```

每次用新的输出目录。只复查已有数据可直接运行 `python3 -B experiments/satsuma_ref/audit.py`。汇总器遇到数据无效或已证结果矛盾时以 2 退出。额外指定 `--strict` 时，若 Ref 系列的配对验收失败则以 1 退出。screen 是单组结构筛选，不交给四组汇总器。noip 是为比较完成同一无解证明所需成本而追加的单例复测，使用 30 确定性单位和 30 秒双上限。

- 当前源码为 [ffea732ce3](https://github.com/google/or-tools/tree/ffea732ce3b6f928e117914521b1f4be67ebcad9)，运行时显示 `CP-SAT solver v10.0.0`。固定 [dejavu f984485](https://github.com/markusa4/dejavu/tree/f9844859d9f3be5558a8f3957029236a7d26ff65) 作为头文件依赖，采用其 [MIT 许可](https://github.com/markusa4/dejavu/blob/f9844859d9f3be5558a8f3957029236a7d26ff65/LICENSE)。未复制上游 Satsuma 代码。
- 首次构建会从 GitHub 拉取依赖。实测用 `DEJAVU_DIR` 指向固定提交的本地 checkout，另外向脚本传入了预先应用仓库 `patches/` 补丁的 `-DFETCHCONTENT_SOURCE_DIR_ABSL=...`、`-DFETCHCONTENT_SOURCE_DIR_PROTOBUF=...`、`-DFETCHCONTENT_SOURCE_DIR_RE2=...` 和 `-DFETCHCONTENT_SOURCE_DIR_EIGEN3=...`。对应版本为 20260817.0、v35.1、2025-11-05、3.4.0。保留项目默认的 Gurobi 动态加载接口，因为关闭后当前版本 model_builder_helper 链接缺符号。实验只调用 CP-SAT。
- `build.sh` 通过 `CMAKE_PROJECT_ortools_INCLUDE` 仅在显式启用时加载 [inject.cmake](inject.cmake)。[CMakeLists.txt](CMakeLists.txt) 在独立构建目录生成两份转换器副本，严格匹配并替换各自唯一的 `SolveCpModel` 调用，MPS 入口重命名以避免与库冲突。普通构建不需要 dejavu。Release 下 `ref_check` 使用 CHECK，穷举辅助变量并检查投影、可行目标集合及防护条件。重新配置和增量重编后已再次通过。
- [run.py](run.py) 每次启动一个独立进程，同一个算例按种子与序号轮换模式顺序。程序拒绝已存在的结果文件，记录 HEAD、可执行文件 SHA-256、平台、预算、清单及原始 JSONL 数据。每轮检查输入大小与哈希，各次求解还记录修改前序列化 CP 模型的 SHA-256。固定数据集的 manifest SHA-256 为 `3e2f2f5a831923b882202be5e8f5273d955ea5307af10e402f34aad6cad8254e`。
- 只跑一个任务可使用下面的命令。末尾依次为模式、种子、worker 数、确定性上限、秒数，0 表示沿用默认。实验开关只供评测程序使用。

```bash
DYLD_LIBRARY_PATH="$work/build/lib" "$work/build/bin/ref_runner" datasets/CP-SAT2027/mps/no-ip-64999.mps Ref 1 1 0.5 15
```

## 选样和预算

先核对 [Satsuma 的语义](upstream.md)与 [CP-SAT 开关](compatibility.md)，再按 [screen 清单](results/screen/config.json)从每个 MiniZinc 族取最小文件，补入 GCC、GBAC、workforce、warehouse、zephyrus、filters、saeling、kitchen 的其他规模，并取小于 5,000,000 字节的纯整数 MPS。按清单顺序打破大小并列。共筛查 52 个 FZN、31 个 MPS。筛查只运行 Ref，32 例产生 lex，4 例触发 fixing。[筛查记录](results/screen/results.jsonl)只支持结构选样，不能用来估计加速比。

[主子集](subset.txt)偏向能实际触发策略的模型。9 个 FZN 来自 8 个族，GCC 两例检验 UNSAT，Nonogram 检验 SAT 及 automaton，filters 检验区间与二维不重叠，厨房和社区检测覆盖最大化，GBAC、人员分配与 Zephyrus 覆盖多种最小化模型。Zephyrus 文件已有 528 条带 symmetry_breaking 的约束，其中 264 条为 lex。8 个纯整数 MPS 包括 [集合打包 cod105](https://miplib.zib.de/instance_details_cod105.html)、[分块 graph20](https://miplib.zib.de/instance_details_graph20-20-1rand.html)、[纯可行 no-ip](https://miplib.zib.de/instance_details_no-ip-64999.html)、可固定的 supportcase18 与 neos-950242、集合覆盖 seymour、高对称 neos-3381206 和无新增约束的 gen-ip036。[加时复核](followup.txt)根据单线程差异选样，另加同族 no-ip-65059，单独统计。主样本和加时样本都不代表全库分布。未评估含连续变量的 MPS。

| 模式 | 原生 symmetry_level | dejavu | 轨道固定 | lex 前缀 |
|---|---:|---|---|---|
| Baseline | 默认 2 | 关 | 关 | 关 |
| NoSym | 0 | 关 | 关 | 关 |
| Ref | 默认 2 | 开 | 开 | 开 |
| RefNoSym | 0 | 开 | 开 | 开 |
| Fix | 默认 2 | 开 | 开 | 关 |
| Lex | 默认 2 | 开 | 关 | 开 |

所有组都保留原生 presolve、MPS 转换、FZN 搜索注解与已有破对称约束。Baseline 使用转换后的 CP-SAT 默认参数，统一设置日志、预算与种子，绕过 MiniZinc 竞赛前端的专用搜索配置。默认组 worker 参数不设，本机实测自动设为 8。单线程隔离组使用 1 worker。核心对照均跑种子 1、2、3。并行运行不可按种子精确复现。默认组的 1.5 秒为旁路加求解的预算，按实际旁路耗时扣减，解析、转换、原始哈希与回验在外。单线程组主预算为 0.5 确定性单位，加时为 2，另设 15 秒上限。CP-SAT 按检查点终止，实际可能超出上限。外部旁路没有折算成 CP-SAT 确定性单位。

## 实现与验证

[reference.cc](reference.cc) 只添加约束和尾部辅助变量。用变量、约束、出现位置三类节点构造无向有色图。保留完整离散域、每个系数、每次出现、符号、约束类型、线性域及 enforcement 角色。整数目标和浮点目标分别用精确整数与 binary64 位模式分色，目标常数和方向保持原样。遇到重复目标变量、负目标引用或非有限系数绕过。线性约束和布尔 OR、AND、XOR、AMO、EO 参与检测。其他约束涉及的变量赋予唯一颜色，包括所有区间定义中的引用。变量身份固定不代表数值固定。未参与图的变量不交换。

- 图超过 40 万节点时跳过。dejavu 种子 1，内部回溯预算 32，Schreier 支持上限 500000，保留至多 32 个不同的非平凡变量置换。校验完整原图上的双射、颜色和每一条移动边，失败立即中止。截断可能漏掉对称性。既不交换正负极性，也不推断符号翻转。没有复刻 Satsuma 的 Johnson、矩阵专用识别、迭代稳定子或证明生成。
- 固定只选一个首坐标。检查无激活条件、正布尔、无重复的 AMO、EO、OR 或全 1 线性行，选择可安全固定最多变量的一行。首坐标与同轨的互斥邻居不能同为 1，因此最大代表中的这些邻居为 0。若整行同轨且至少一个为真，首位固定为 1。不同轨道不独立重复此选择。
- 每个生成元按同一首坐标优先、其余按原编号的顺序比较，全体取字典序最大方向。跳过逐点不动的位置，最多 8 个移动位置，超出 ±2⁵⁰ 的域在该位置之前截断。前缀激活时要求 `x ≥ y`，若下一标志为假还要求 `x > y`。相等只能继续，严格胜出后可将后续标志全部设假。因此该单向编码投影后等价于非严格 lex 前缀。它也适用于有限整数域，有多个辅助扩展并不影响存在性。所有固定和前缀保留同一极大代表，仍会删去其他可行解或最优解。
- [runner.cc](runner.cc) 在求解前校验输入和修改后的模型。对返回解去掉辅助分量，在原 CP 模型上检查可行性、重算目标，FZN 使用原生模型检查器，MPS 经过 postsolve 后以原始行容差 1e-6、变量及整数容差 0 检验，重算目标紧区间，目标比较绝对容差 1e-7。UNKNOWN 没有可行目标。其非零界与已有分支时的零界记入比较，没有分支的零界保守记为空，原值独立保存。对 INFEASIBLE 不记数值界。
- `wall` 覆盖进程启动到退出，含所有检查。RSS 由独立进程 getrusage 取峰值。旁路 `ref_s` 含复制、建图、检测、校验、固定、编码及新模型验证。`builtin_s` 只累计原生日志 `Symmetry computation done` 的时间，缺少原生建图和破除开销，不能与旁路时间直接作检测器速度比较。并行 CP-SAT 返回的冲突数通常只对应首个子求解器，完整字段见原始 JSONL。
