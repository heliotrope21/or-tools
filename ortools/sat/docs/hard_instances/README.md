# CP-SAT 难例逐例记录

算例来自本地 `datasets/selected-cp-sat-hard`。每个试验最多 12 个
worker 和 1800 秒总墙钟时间。初筛使用 OR-Tools `777f666402`、
8 个 worker、20 秒求解预算。FlatZinc 使用自由搜索，MPS 通过
`solve --solver=sat`。成绩表中的目标、界和求解状态只采纳 CP-SAT
的结果。CP-SAT 自身的线性松弛仍是搜索的一部分。GLOP、SCIP 和 HiGHS
的运行只提供提示或辅助分析，其历史结果单独标注。公开参考值只用于比较。

本地日志目录为 `build/hard-instance-analysis`。逐例结果表记录在
[`screening.json`](screening.json)。已结束的原模型长跑收录在
[`long_baseline.json`](long_baseline.json)。后续尝试及其命令记录在相应小节。
初筛记录包含进入 CP-SAT 时的变量和约束类型统计、首次开始搜索和找到解
的时间。MPS 的这组统计已包含输入转换阶段的线性预处理。11 个 FlatZinc
文件中均未发现显式 `bool_xor` 或 `array_bool_xor`。
复现命令在 OR-Tools 仓库根目录执行。`$challenge` 指向
[MiniZinc Challenge 数据仓库](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702)
的本地检出目录。FlatZinc 改写使用 MiniZinc 2.9.7 和本仓库的
`ortools/flatzinc/mznlib` 编译。

本地 26 个算例中，以下 18 个已证明最优。其余 8 个的初筛和长跑
状态保留在结果表中。用户清单中的另 6 个算例缺少本地模型。

| 算例 | 原目标最优值 |
| --- | ---: |
| `n20w180.004` | 286 |
| `neos-4382714-ruvuma` | 0 |
| `csched008` | 173 |
| `map10` | −495 |
| `rococoB10-011000` | 19449 |
| `FBDk07` | 130 |
| `chessboard_n12_1` | 358 |
| `traininstance2` | 71820 |
| `square41` | 15 |
| `chessboard_n9_1` | 199 |
| `1HZ5.12p.19aa.usingEref_self` | 3382 |
| `reblock420` | −517792519.4177461 |
| `reblock115` | −36800603.2331617371863 |
| `supportcase6` | 51906.4773702517833695 |
| `cgt_12_h27_r0.05_s0.5_3` | −182012 |
| `L15-T48G30L15` | 23003760 |
| `foxgeesecorn_19` | 702 |
| `Kongu_run_code_of_0_block_240_0_input` | 50 |

## n20w180.004

- 原模型求解带时间窗的旅行商问题。`circuit(pred)` 保证巡回，
  前驱索引和 element 约束连接旅时与到达时间。
- 求解返回 `OPTIMAL`，目标和下界均为 286，8 个 worker，进程耗时
  7.865 秒。默认 CP-SAT worker 组合已经闭合了界。
- 日志位于 `screening-20s/n20w180.004.fzn.log`。

```sh
build/bin/fzn-cp-sat --threads=8 --statistics=true --fz_logging=true \
  --free_search=true \
  --params='max_time_in_seconds:20 num_workers:8 log_search_progress:true' \
  datasets/selected-cp-sat-hard/fzn/n20w180.004.fzn
```

## neos-4382714-ruvuma

- 原模型有 6,561 个四维布尔选择变量和 3,645 条 `ExactlyOne` 型等式。
  四组等式限制沿各轴的选择，第五组限制每个层内的 Sudoku 宫。
  对一个合法 Sudoku 按层循环重标号，就能构造所有层的完整排布。
  目标只有一个固定为 0 的辅助变量。
- 初筛的 8 个 worker 在 20 秒内返回 `UNKNOWN`。
- `ruvuma_hint.py` 按原始系数检查所有行和变量取值。
  CP-SAT 载入完整 hint，presolve 后对 hint 作修复，单 worker
  求解约 1.50 秒，对化简后的可行性模型返回 `OPTIMAL`。MPS 入口
  回报原目标和界均为 0。
- 本地输入的 SHA-256 为
  `348abe2a3d1b7597ebb1266f78d2b755c82e2959ff6248e68c7a5ba2985b5d90`。
  公开目录将同名条目标为不可行。本记录以该本地文件的原始行校验和
  OR-Tools 运行结果为准。[MIPLIB 条目](https://miplib.zib.de/instance_details_neos-4382714-ruvuma.html)
- 日志位于 `ruvuma-hint/neos-4382714-ruvuma.mps.log`。

```sh
trial=build/hard-instance-analysis/ruvuma-hint
mkdir -p "$trial"
python3 ortools/sat/docs/hard_instances/ruvuma_hint.py \
  datasets/selected-cp-sat-hard/mps/neos-4382714-ruvuma.mps "$trial/ruvuma.sol"
build/bin/solve --solver=sat --num_threads=1 --time_limit=30s \
  --params='num_workers:1 log_search_progress:true' \
  --input=datasets/selected-cp-sat-hard/mps/neos-4382714-ruvuma.mps \
  --sol_hint="$trial/ruvuma.sol"
```

## csched008

- 50 个不可抢占任务共用容量为 25 的累积资源。
  `x#i#t` 选择开工时刻，`s#i` 是时刻的加权和，`z#t` 记录活跃任务需求。
  资源平衡行在开工时加需求、在完工时减需求。
- 初筛使用 8 个 worker 和 20 秒，返回 `FEASIBLE`，目标 179、下界 171。
  [MIPLIB 条目](https://miplib.zib.de/instance_details_csched008.html)
- 原 MPS 的 4-worker 对照在 458.349 秒时主动结束，目标 175、下界
  171，状态 `FEASIBLE`。日志位于 `csched008-1800s/csched008.mps.log`。
- `csched008_reformulate.py` 逐行核验 MPS 系数、右端和界，
  恢复可选开工时刻以及任务的固定时长和需求。原生 `cumulative`
  用同一容量限制活跃需求。给定开工时间，可以唯一重建 `x`、`s`
  和 `z`，所有完工时刻与 makespan 目标一致。
- 自由搜索使用 8 个 worker 并开启 cumulative overload checker 和
  timetable edge finding。CP-SAT 耗时 0.210 秒，进程耗时 0.434 秒，
  返回 `OPTIMAL`，目标和下界均为 173。原始 MPS 的 351 条约束和
  变量界均通过重建日程核验。
- 日志位于 `csched008-cumulative/csched008.fzn.log`。

```sh
trial=build/hard-instance-analysis/csched008-cumulative
mkdir -p "$trial"
python3 ortools/sat/docs/hard_instances/csched008_reformulate.py \
  datasets/selected-cp-sat-hard/mps/csched008.mps "$trial/csched008.mzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/csched008.fzn" "$trial/csched008.mzn"
build/bin/fzn-cp-sat --threads=8 --free_search=true --statistics=true --fz_logging=true \
  --params='max_time_in_seconds:1795 num_workers:8 log_search_progress:true use_overload_checker_in_cumulative:true use_timetable_edge_finding_in_cumulative:true' \
  "$trial/csched008.fzn"
```

结构试验使用 MiniZinc 2.9.7、当前 checkout 的 CP-SAT MiniZinc 库。
编译日志确认输出保留了 `fzn_cumulative`。

## FBDk07

- 目标是最小化设计大小 `N = 2*n[7] + n_star`。原模型对 84 个
  频率作全异约束。28 个正差或原始频率都小于 `N/2`，其余频率是
  28 个和频 `s` 及其反射 `N-s`。
- 把每个和频折叠成 `min(s, N-s)`，并排除中点。每个差频或和频
  消耗一个互异的反射对。原全异约束等价于在 56 个代表值上作全异，
  可用对数给出 `N >= 113`。原差频的最大值是 `n[7]`，所以
  `n[7] >= 28`。对 `k=2,3` 穷举了 14,995 组原变量取值，
  核对了两个模型的可行性判定。
  [原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2025/fbd1)
- 原 FlatZinc 初筛得到目标 130、下界 102。另一次用 4 个 worker
  强制展开全异约束并将 `cp_model_probing_level` 设为 3，在 101.562
  秒主动停止，得到目标 130、下界 89。日志在
  `fbdk07-expanded-alldiff/FBDk07.fzn.log`。
- 折叠模型使用 4 个 worker，0.26 秒找到目标 130，285.831 秒
  证明下界为 130 并返回 `OPTIMAL`。求解进程总耗时 286.155 秒。
  用 `n = [2, 3, 12, 29, 37, 50, 57]`、`n_star = 16` 回验原模型，
  84 个原频率全部互异，变量界、排序和倍数限制均满足。
  日志在 `fbdk07-folded/FBDk07.fzn.log`。

```sh
trial=build/hard-instance-analysis/fbdk07-folded
mkdir -p "$trial"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/FBDk07.fzn" \
  ortools/sat/docs/hard_instances/fbd_folded.mzn "$challenge/2025/fbd1/FBDk07.dzn"
build/bin/fzn-cp-sat --threads=4 --free_search=true --statistics=true --fz_logging=true \
  --params='max_time_in_seconds:1795 num_workers:4 log_search_progress:true' \
  "$trial/FBDk07.fzn"
```

## chessboard_n9_1 与 chessboard_n12_1

- 同行、同列、同斜线上，有攻击该方向的滑行棋子就必须只剩一枚
  棋子。对每个格子，把它的占用布尔量与该线上其他格子的滑行布尔量
  放入同一条 `AtMostOne`。对长度为 1 至 6 的所有 1,092 种
  空格、普通棋子、滑行棋子的组合验证了两种写法的等价性。
- 每个车或后占据一行和一列。若共有 `s` 枚，其余两类棋子最多占
  `(n-s)^2` 格。改写保留棋子数量限制和支配规则。方阵对称破除
  从模型中省去，每组对称摆放仍有同目标值的原模型代表。
  [原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2023/chessboard)
- `chessboard_n9_1` 原模型初筛为目标 195、上界 262。
  改写模型用 8 个 worker，19.71 秒找到可行值 199，32.51 秒时
  将上界降到 226。在 828.715 秒主动结束，返回 `FEASIBLE`，
  目标和上界仍为 199 和 226。
  日志在 `chessboard-amo/chessboard_n9_1.fzn.log`。
- `chessboard_n12_1` 原模型初筛为目标 354、上界 383。
  改写用 4 个 worker，2.27 秒找到目标 357，5.94 秒达到上界 363。
  在 236.337 秒主动结束，状态 `FEASIBLE`，目标和上界仍为
  357 和 363。日志在 `chessboard-amo/n12-run/chessboard_n12_1.fzn.log`。

```sh
trial=build/hard-instance-analysis/chessboard-amo
mkdir -p "$trial"
case_name=chessboard_n9_1
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/$case_name.fzn" \
  ortools/sat/docs/hard_instances/chessboard_amo.mzn \
  "$challenge/2023/chessboard/$case_name.json"
build/bin/fzn-cp-sat --threads=8 --free_search=true --statistics=true --fz_logging=true \
  --params='max_time_in_seconds:1795 num_workers:8 log_search_progress:true' \
  "$trial/$case_name.fzn"
```

复现命令中的 `$challenge` 为数据清单所固定的 MiniZinc Challenge checkout。

### chessboard_n9_1 的最优性证明

- 本例车的上限为 0。固定皇后和马之后，删掉它们攻击的格子，以及两组
  穿过马的斜线。象的一种放法对应两条相交斜线之间的一条边。一组互不
  攻击的象恰好是一组匹配，因此可以在两组斜线之间求最大二分匹配。
- 枚举 0 到 6 个后的格局，对方阵旋转与镜像保留同一轨道代表。对每个
  格局枚举 0 到 5 匹马。增加马只会删除象的候选边，用当前匹配大小和
  数量上界提前排除不可能超过 199 的分支。
- 单线程枚举耗时 1.932 秒，访问 1,312,298 个后前缀及 454,713 个
  马前缀，得到上界 199。CP-SAT 用 3 个 worker，90.047 秒返回
  `OPTIMAL`，目标与界均为 199。对最终棋盘的每一对棋子均核验了攻击
  关系。棋子数量为 5 匹马、2 个象和 6 个后。
  日志在 `chessboard-amo/n9-matching.log` 和
  `chessboard-amo/n9-certified-run/n9_certified.fzn.log`。

```sh
trial=build/hard-instance-analysis/chessboard-amo
docs=ortools/sat/docs/hard_instances
data="$challenge/2023/chessboard/chessboard_n9_1.json"
mkdir -p "$trial"
c++ -std=c++20 -O3 "$docs/chessboard_n9_matching.cc" -o "$trial/chessboard_n9_matching"
"$trial/chessboard_n9_matching" > "$trial/n9_upper.dzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/n9_certified.fzn" \
  "$docs/chessboard_n9_certified.mzn" "$data" "$trial/n9_upper.dzn"
python3 "$docs/run_experiment.py" "$trial/n9_certified.fzn" "$trial/n9-certified-replay" --workers 3
```

### chessboard_n12_1 的最优性证明

- 设 `b` 为象与后的总数，`k` 为马与车的总数。马和车必须落在其余
  两组斜线的交点中，所以至少一个方向有 `ceil(sqrt(k))` 条斜线被
  马或车占用。这些斜线不能放象或后，得到
  `b + ceil(sqrt(k)) <= 2*n - 1`。结合行列容量以及原棋子数量
  限制，超过 357 的摆法必须有 15 匹马、没有后，并落在两类中。
  6 个车需要至少 16 个象，7 个车需要至少 9 个象。
- 枚举未被车占用的行列，用斜线占用长度和马、象的攻击邻域检查
  剩余棋盘。6 个车的 `6×6` 子棋盘没有足够的空间放置 15 匹马和
  16 个象。7 个车时，能够放至少 9 个象的 `5×5` 子棋盘有 14 类。
  只用这一步筛选，CP-SAT 用 4 个 worker、115.019 秒返回
  `FEASIBLE`，目标 358、上界 359。
- 要达到 359，`5×5` 子棋盘必须全占用，摆 10 个象和 15 匹马。
  只剩两类行列组合，各自的 10 个象位置均被唯一确定。对两类，
  都有三行的车只能放同一列，违反了不同车的列必须互异。
  `chessboard_n12_bounds.py` 复现枚举结果并核对这一反证。
- 加入所推导的上界 358 后，CP-SAT 用 4 个 worker 在 7.348 秒
  返回 `OPTIMAL`，目标和界都是 358，求解进程总耗时 7.725 秒。
  对摆法单独核对了每对棋子的攻击关系、各类棋子的数量和得分。
  日志在 `chessboard-amo/n12-cut-run/n12_cut.fzn.log`，子棋盘检查
  在 `chessboard-amo/subboard_proof.log`。

```sh
trial=build/hard-instance-analysis/chessboard-amo
docs=ortools/sat/docs/hard_instances
data="$challenge/2023/chessboard/chessboard_n12_1.json"
mkdir -p "$trial"
c++ -std=c++20 -O3 "$docs/chessboard_n12_subboards.cc" -o "$trial/subboards"
python3 "$docs/chessboard_n12_bounds.py" "$data" "$trial/subboards" "$trial/masks.dzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/n12_bound.fzn" \
  "$docs/chessboard_n12_bound.mzn" "$data" "$trial/masks.dzn"
python3 "$docs/run_experiment.py" "$trial/n12_bound.fzn" "$trial/n12-replay" \
  --workers 4 --seconds 120
```

## cgt_12_h27_r0.05_s0.5_3

- 原 FlatZinc 为 121 件售出单位选不同的购买来源，要求严格先买后卖。
  股票编号用于把同日、同股票、同价格的售出单位归入同一个对称性组。
  本算例的原模型没有买卖股票编号相同的约束，因此日期前缀按所有股票
  合计。用 MiniZinc 2.9.7 从原模型和数据重编译，除命令行注释外与本地
  FlatZinc 逐字节一致。[原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2025/cgt)
- 记可折扣收益、不可折扣收益和亏损为 `A`、`B`、`L`，净收益
  `T = A + B - L`。原模型的三个分支分别给出 `A+2(B-L)`、`T`、
  `2T`。前两个分支的目标非负，第三个分支满足 `T <= 0`。原模型
  4 个 worker、1795.7 秒的结果为 `FEASIBLE`，目标 −182012、下界
  −1932060。`cgt_incumbent.dzn` 保存并复验了这份负值解，故全局最优
  必在 `2T` 分支。`T` 只取决于销售总额和已选购买单位的成本之和。
- 将 320 件购买单位压成 202 个批次数量。选中数等于 121，并对各销售日
  `d` 要求在 `d` 之前选中的数量至少覆盖截至 `d` 的累计销量。六个销售日
  为 6、7、12、18、19、24。任何原匹配都满足这些条件。反过来，把选中的
  购买单位和销售单位分别按日期排序后逐一匹配，前缀约束保证每件均严格先买
  后卖。将同一销售组的来源编号重新升序排列即可满足原对称性约束。
- CP-SAT 对这个整数线性模型用 1 个 worker、**0.234 秒**返回 `OPTIMAL`，
  目标与下界均为 **−182012**。重构出的原匹配计算得 `A=1155`、`B=15070`、
  `L=107231`。把 121 个来源固定在原 FlatZinc，CP-SAT 用 1 个 worker、
  0.187 秒再次回报相同目标。全局下界来自等价的前缀模型，原模型的固定解
  运行负责独立回验。日志在 `cgt-prefix/solve` 和 `cgt-prefix/original-check`。

```sh
trial=build/hard-instance-analysis/cgt-prefix
docs=ortools/sat/docs/hard_instances
name=cgt_12_h27_r0.05_s0.5_3
data="$challenge/2025/cgt/$name.json"
original="datasets/selected-cp-sat-hard/fzn/$name.fzn"
mkdir -p "$trial"
python3 "$docs/cgt_prefix.py" build "$data" "$docs/cgt_incumbent.dzn" "$trial/cgt_prefix.mzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/cgt_prefix.fzn" "$trial/cgt_prefix.mzn"
python3 "$docs/run_experiment.py" "$trial/cgt_prefix.fzn" "$trial/solve-replay" --workers 1 --seconds 90
python3 "$docs/cgt_prefix.py" recover "$data" "$trial/solve-replay/result.json" "$trial/cgt_optimal.dzn" \
  --original "$original" --fixed "$trial/cgt_original_fixed.fzn"
python3 "$docs/run_experiment.py" "$trial/cgt_original_fixed.fzn" "$trial/original-check-replay" \
  --workers 1 --seconds 90
```

## foxgeesecorn_19

- 每步状态是东西岸各三种货物的数量。奇数航次向东、偶数航次向西，
  离开的一岸按种群条件发生损耗。原模型用可变下标读取最终东岸状态。
  改写让停止后的状态冻结，并把损耗分支写为互斥的显式条件。
  逐一验证了本算例 57,646 种可能的剩余种群计数，损耗结果相同。
- 最后一趟向西只会减少东岸价值，因此优化时可以选择 0 趟或在
  向东后停止。任意时刻的上界由东岸现有货物和剩余向东航次的运力
  给出。按货物单位价值加上分数背包上界，便于 LP worker 推界。
  [原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2024/fox-geese-corn)
- 原模型初筛目标 645、上界 1005。改写用 4 个 worker，173.34 秒
  找到 683，在 685.426 秒主动结束，返回 `FEASIBLE`，上界 918。
  按原规则模拟了全部 35 趟，最终东岸有 7 只狐、30 只鹅、40 份
  玉米，得分 683。日志在 `fox-states/run/foxgeesecorn_19.fzn.log`。

```sh
trial=build/hard-instance-analysis/fox-states
docs=ortools/sat/docs/hard_instances
mkdir -p "$trial"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/foxgeesecorn_19.fzn" "$docs/fox_states.mzn" \
  "$challenge/2024/fox-geese-corn/foxgeesecorn_19.dzn"
python3 "$docs/run_experiment.py" "$trial/foxgeesecorn_19.fzn" "$trial/replay" --workers 4
```

### 两岸货物守恒与 693 分排布

初始西岸有 36 只狐、37 只鹅、40 份玉米，每船最多运输 6 个单位，
三种货物分别值 9、10、8 分。分开处理东西两岸时，每条真实航线
在两岸产生同一批货物的支出和收入。在每个单岸模型里逐趟枚举可达
库存，保留每组权重下走到该库存的最小捕食损失。对每条真实航线，
两岸库存与累计损失之和等于初始库存。两岸各自的损失下界相加，
就得到共同航线必须满足的线性不等式。

把每一物种的库存按宽度 4 分组。CP-SAT 为每岸选择一组，同时满足
10 组库存不等式，再最大化东岸得分。每组都用对所有成员有效的界。
西行末航不会增加得分，只需枚举最后一趟向东的情况。至多 11 次东行
时，即使每个载运单位都值 10 分，得分也至多为 660。

| 东行次数 | 12 | 13 | 14 | 15 | 16 | 17 | 18 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 期末库存松弛的上界 | 618 | 656 | 695 | 736 | 780 | 820 | 835 |

七个期末松弛都由 CP-SAT 求到最优。另在第 16 趟后切开：对余下
每个载运单位，给两岸记一正一负的同价收入，真实航线上的这两项抵消。
单岸分别最大化剩余收入，再加上东岸终点得分，给出每对库存的未来
得分上界。将这些界加入库存匹配模型，18 次东行的 CP-SAT 上界
降至 828。与其余各期的上界合并，原问题全局上界从 918 降到 828。

按未来得分上界排序的束搜索给出一份 35 趟的候选航线。逐步模拟船上
货物、两岸库存和捕食后，终点东岸为 19 只狐、21 只鹅、39 份玉米。
把各趟载荷固定在原始 FlatZinc 后，CP-SAT 返回 693 分，耗时
0.305 秒。分别放开第 1–7、10–18、25–35 趟的载荷，三个邻域的
CP-SAT 最优值也都是 693。航线保存在 [fox_route_693.json](fox_route_693.json)。

```sh
docs=ortools/sat/docs/hard_instances
source=datasets/selected-cp-sat-hard/fzn/foxgeesecorn_19.fzn
trial=build/hard-instance-analysis/fox-bank-replay
python3 "$docs/fox_bank_projection.py" "$source" "$trial/terminal"
python3 "$docs/fox_bank_projection.py" "$source" "$trial/midpoints" --prefix 16
for model in "$trial"/terminal/*.pbtxt "$trial/midpoints/mid-16-18.pbtxt"; do
  python3 "$docs/run_experiment.py" "$model" "${model%.pbtxt}-run" \
    --workers 2 --seconds 20 --parameters='linearization_level:2'
done
python3 "$docs/fox_route.py" "$source" "$docs/fox_route_693.json" "$trial/reference.fzn"
python3 "$docs/run_experiment.py" "$trial/reference.fzn" "$trial/reference-run" --workers 2 --seconds 16
```

### 702 分的全局最优性证明

保留共同载荷，将前缀按实际航次逐层展开。状态包含东西两岸的六个库存
计数。对每个状态遍历所有总量不超过 6 的非负载荷，按原规则更新出发岸
的剩余库存和捕食、到达岸的新增库存，再将相同的两岸状态合并。因为之后
的约束只读取当前库存和航次，保留一个相同状态即可代表到达它的所有
前缀。两岸分别最大化带符号货运收入，得到每个状态的剩余得分上界。
两个岸在同一航次使用同一批货物时，收入恰好抵消。因此上界低于截止分数
的状态可以安全删去。

CP-SAT 为两岸选择一对可达的前缀库存，再求最后若干航次。相同西岸库存
对应一组东岸库存，用整数域和选择文字编码。每一趟通过同三个载荷变量
连接两岸，保留总量上限和六个库存的演化。捕食按原模型的分支条件编码。
最后一趟向东，按分值从高到低装载即可，因为西岸在这趟之后的损失不计分。
允许空船，且可用 0 趟。任何以西行为末航的航线都可以删去该航次，东岸
得分不会下降，故只需覆盖各个以东行为末航的长度。

第一组用得分截止 693，将最后六趟交给 CP-SAT。15 和 16 次东行的
分支不可行，17 和 18 次东行的最优值分别为 702 和 693。17 次东行
的分支用 4 个 worker、25.879 秒求到 702。

第二组将截止提高到 702，最后四趟用 CP-SAT 求解，未传入候选航线。
较短航程用上面的期末库存松弛或船容量排除。下表的状态数为去重后的
两岸库存对数，保留到进入最后四趟的时点。

| 东行次数 | 前缀状态数 | CP-SAT 状态与上界 | 墙钟秒 |
| --- | ---: | --- | ---: |
| 0–11 | — | 船容量给出上界 660 | — |
| 12 | — | 期末库存松弛上界 618 | 0.513 |
| 13 | — | 期末库存松弛上界 656 | 0.511 |
| 14 | — | 期末库存松弛上界 695 | 0.350 |
| 15 | 107 | `INFEASIBLE`，上界 701 | 0.131 |
| 16 | 396 | `INFEASIBLE`，上界 701 | 0.187 |
| 17 | 585 | `OPTIMAL`，目标和上界均为 702 | 0.187 |
| 18 | 643 | `INFEASIBLE`，上界 701 | 0.186 |

从 17 次东行模型的 CP-SAT 响应沿状态层反推完整航线，逐趟回验
起点库存、装载及捕食。最终东岸有 18 只狐、22 只鹅、40 份玉米，
总分 702。固定同一航线，原始 FlatZinc 用 2 个 worker、0.240 秒
复现 702。结合所有航程上界，原模型全局最优值为 **702**。
完整航线见 [fox_route_702.json](fox_route_702.json)。

```sh
docs=ortools/sat/docs/hard_instances
source=datasets/selected-cp-sat-hard/fzn/foxgeesecorn_19.fzn
trial=build/hard-instance-analysis/fox-proof-replay
python3 "$docs/fox_bank_projection.py" "$source" "$trial/terminal"
for rounds in 12 13 14; do
  python3 "$docs/run_experiment.py" "$trial/terminal/bank-$rounds.pbtxt" \
    "$trial/terminal-$rounds-run" --workers 2 --seconds 15
done
for rounds in 15 16 17 18; do
  python3 "$docs/fox_suffix.py" "$source" "$trial/rounds-$rounds" \
    --rounds "$rounds" --tail 4 --cutoff 702
  python3 "$docs/run_experiment.py" "$trial/rounds-$rounds/suffix.pbtxt" \
    "$trial/rounds-$rounds-run" --workers 4 --seconds 145
done
python3 "$docs/fox_suffix.py" "$source" "$trial/rounds-17" --rounds 17 --tail 4 --cutoff 702 \
  --recover "$trial/rounds-17-run/result.json" "$trial/route.json"
python3 "$docs/fox_route.py" "$source" "$trial/route.json" "$trial/verified.fzn"
python3 "$docs/run_experiment.py" "$trial/verified.fzn" "$trial/verified-run" --workers 2 --seconds 16
```

## Kongu_run_code_of_0_block_240_0_input

原模型把指令顺序与每一步的栈状态一起建模，最多 57 条指令，
栈深上限为 16。目标是最小化指令条数。`NOP` 只用于在有效指令后
补足长度。原始 FlatZinc 的 4-worker 长跑在 1795 秒时给出解长
50、下界 37。日志位于 `baseline-1800s`。

### 用栈高度和键值顺序证明最优

原 FlatZinc 的出现次数约束要求 30 条指令各至少执行一次，并禁止
`POP`。其中 12 条将新值压栈，11 条二元指令净减少一项，6 条
存储指令净减少两项，1 条一元指令保持栈高度。因此各执行一次
净减少 11 项。初始栈有 3 项，目标栈有 11 项，恰好需要
19 条额外的压栈或 `DUP`。其余有效指令只有保持高度的 `SWAP`，
故任何可行序列的长度都等于 **49 加上交换次数**。

模型中的指令依赖构成以下链。每条指令都必须恰好执行一次：

```text
KECCAK256_0   生成键 s21
SLOAD_0       消耗键 s21，生成中间值 s25
ADD_1         消耗 s25 和另一项，生成值 s22
SSTORE_0      消耗栈顶的键 s21 和其下方的值 s22
```

初始栈和目标栈均没有 `s21` 或 `s22`。键只被 `SLOAD_0`
和 `SSTORE_0` 消耗，值只被 `SSTORE_0` 消耗。生成值后，
恰好有一份键和一份值必须一直保留到存储，模型没有其它指令
可以消耗它们。此时值刚被压入栈顶，位于键上方。`SSTORE_0`
则要求键在值上方。无交换时，其余指令只替换栈顶的未跟踪项，
或压入额外副本。副本无法在目标栈前消去，持续保留的键和值
也无法改变相对顺序。

`kongu_stack.py` 从原 FlatZinc 核对栈端点、指令出现次数、输入
和产生值，自动识别这条链。将完整栈投影成只含键和值的栈，用
`automaton` 保留四条指令的先后、键值的压入与取出，以及
与这两项无关的步骤。任一原模型的无交换序列都映射到这个模型。
CP-SAT 关闭线性松弛后，单 worker 用 0.195 秒证明投影不可行。
直接在原始 FlatZinc 固定长度 49 并禁用交换，6 个 worker
用 90.434 秒独立返回 `INFEASIBLE`。

为求可行解，在原始模型上固定长度 50，限制唯一一次 `SWAP`
发生于 `ADD_1` 与 `SSTORE_0` 之间。6 个 worker 未读入历史
解，在 10.087 秒找到一份序列。该序列在第 37 步生成值，
第 38 步执行 `SWAP(1)`，第 39 步完成存储。逐步模拟全部
50 条指令后，固定同一序列在原始 FlatZinc 上用 0.313 秒回验
通过。允许一次交换的投影也通过了可行性检查。生成模型、证明
下界、寻找解及回验的冷启动流程合计 **11.169 秒**。
原模型全局最优值为 **50**。[指令序列](kongu_opcodes_50.json)

```sh
docs=ortools/sat/docs/hard_instances
source=datasets/selected-cp-sat-hard/fzn/Kongu_run_code_of_0_block_240_0_input.fzn
trial=build/hard-instance-analysis/kongu-replay
sat_params='extra_subsolvers:"max_lp" cp_model_probing_level:2'
python3 "$docs/kongu_stack.py" "$source" "$trial/models"
python3 "$docs/run_experiment.py" "$trial/models/projected-no-swap.pbtxt" "$trial/proof" \
  --workers 1 --seconds 25 --parameters='linearization_level:0'
python3 "$docs/run_experiment.py" "$trial/models/one-swap.fzn" "$trial/search" \
  --workers 6 --seconds 345 --parameters="$sat_params"
python3 "$docs/kongu_stack.py" "$source" "$trial/verify" --solution-log "$trial/search/one-swap.fzn.log"
python3 "$docs/run_experiment.py" "$trial/verify/projected-one-swap.pbtxt" "$trial/control" \
  --workers 1 --seconds 25 --parameters='linearization_level:0'
python3 "$docs/run_experiment.py" "$trial/verify/fixed.fzn" "$trial/original" \
  --workers 1 --seconds 25 --parameters='linearization_level:0'
```

若要在原模型中直接复证长度 49 不可行，可额外运行以下命令。

```sh
python3 "$docs/run_experiment.py" "$trial/models/no-swap.fzn" "$trial/no-swap" \
  --workers 6 --seconds 335 --parameters="$sat_params"
```

## square41

- 原 MPS 的每个 `x_r_c_s` 表示在整数坐标 `(r,c)` 放置边长 `s` 的
  正方形。全文件验证了 1,681 条逐格覆盖约束、38,406 条越界位置
  固定为零的约束、37 个按边长汇总的计数变量和 36 条公因子限制。
  边长域为 1 到 37。若每块砖的边长均为 `d>1` 的倍数，总面积
  `41^2` 也必须是 `d^2` 的倍数，这在给定边长域内不可能。
  [MIPLIB 条目](https://miplib.zib.de/instance_details_square41.html)
- 改写以整数坐标和边长表示每块砖，用原生 `NoOverlap2D` 和总面积
  确保恰好覆盖。两轴的 `cumulative` 补充投影传播。用欧几里得
  矩形切分构造并验证了一种 18 块的可行铺法，所以只需 18 个位置。
- 原 MPS 初筛目标 44、下界 5。改写用 4 个 worker，在 29.25 秒
  找到 16 块铺法，在 421.66 秒把下界提高到 13。972.880 秒结束，
  返回 `FEASIBLE`，目标 16、下界 13。
  日志在 `square41-diffn/run/square41.fzn.log`。
- 另一个试验增加边界覆盖、奇偶条纹平衡和稀疏截线覆盖等式，并开启
  `NoOverlap2D` 的 timetable 与 energetic reasoning。用 4 个 worker
  运行 258.676 秒后主动结束，目标 16、下界 12，状态 `FEASIBLE`。
  将 16 块砖的排布回验到原 MPS，每个格恰好覆盖一次，边长、公因子
  和原变量界均满足。日志在
  `square41-diffn/projection-run/square41_projection.fzn.log`。
- 精确枚举将局面压缩为每列从上往下已覆盖的高度。按行优先选择第一
  个空格，它必然是下一块砖的左上角。旋转或翻转棋盘，把最小角砖放在
  左上角。每个未填高度上的边界格必须由从该高度起铺的砖覆盖，因此可
  以按高度推导安全的剩余块数下界。相同边界状态只需保留曾探索的最大
  剩余预算。
- 单线程枚举用 280.688 秒访问 239,667,477 个状态，找到 15 块铺法并
  排除 14 块及以下。将推导的下界和回验过的铺法交给 CP-SAT，单 worker
  用 1.306 秒返回 `OPTIMAL`，目标和界均为 15。再次对最终摆法验证了
  1,681 个格子的覆盖、边界和公因子限制。证明日志在
  `square41-diffn/skyline.log`，求解日志在
  `square41-diffn/certified-run/square41_certified.fzn.log`。

```sh
trial=build/hard-instance-analysis/square41-diffn
docs=ortools/sat/docs/hard_instances
mkdir -p "$trial"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/square41.fzn" "$docs/square41_diffn.mzn"
python3 "$docs/run_experiment.py" "$trial/square41.fzn" "$trial/replay" --workers 4
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/square41_projection.fzn" "$docs/square41_projection.mzn"
python3 "$docs/run_experiment.py" "$trial/square41_projection.fzn" "$trial/projection-replay" \
  --workers 4 --parameters='use_timetabling_in_no_overlap_2d:true use_energetic_reasoning_in_no_overlap_2d:true use_area_energetic_reasoning_in_no_overlap_2d:true'
python3 "$docs/square41_check_mps.py" datasets/selected-cp-sat-hard/mps/square41.mps
c++ -std=c++20 -O3 "$docs/square41_enumerate.cc" -o "$trial/square41_enumerate"
"$trial/square41_enumerate" > "$trial/skyline.log"
python3 "$docs/square41_certificate.py" "$trial/skyline.log" "$trial/certified.dzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/square41_certified.fzn" \
  "$docs/square41_certified.mzn" "$trial/certified.dzn"
python3 "$docs/run_experiment.py" "$trial/square41_certified.fzn" "$trial/certified-replay" \
  --workers 1
```

## map10

- `y` 是地块选择变量。连续变量 `x` 受地块变量及上一层前驱之和
  约束。把每个正的 `x` 置 1 仍满足原约束，目标只会改善。按层递推
  可以在给定 `y` 后求最大可达集合。
- 用逻辑门表示可达性，并枚举各节点的小规模最小地块集合。去掉超预算
  路径及被子集覆盖的路径，支持集合多于 6 个时保留递推门。改写的目标
  是最大化原最小化目标的相反数。
  [MIPLIB 条目](https://miplib.zib.de/instance_details_map10.html)
- 原模型初筛目标 −495、下界 −584。改写使用 4 个 worker，在
  63.72 秒找到同值摆法，203.548 秒主动结束，原方向下界 −1562，
  状态 `FEASIBLE`。该展开削弱了本次运行的界。
  日志在 `map10-reachability/run/map10_small.fzn.log`。

### 固定六块地后的预算上界

正向得分是第 39 层可达的终端数。1,675 个终端合并成 1,611 个带权
布尔表达式。沿可达性电路计算每个终端必买的地块，在 AND 门取并集，
在 OR 门对仍有可能成立的子项取交集。必买地块的成本超过剩余预算时，
该项可直接置假。按终端权重统计必买次数，选出六块地
`y_21, y_19, y_30, y_24, y_45, y_22`。逐一固定它们的 64 种购买
组合，扣除已买地块的费用，然后重新计算必买集合。

对每个仍能到达的终端，把奖励以非负份额分给其必买地块。只要终端
实际得分，所有分得份额的地块必然全部买下，因此购买地块的份额之和
给出这一部分的得分上界。对没有必买地块的终端保留全额奖励。将剩余
地块按份额与费用之比从高到低装入分数背包，允许最后一块按比例购买。
五种份额分配各算一个上界，再取最小整数上界。该计算只用整数和分数
运算。

六块地各分支的上界为 331–775。目标设为至少 496 时，有 **44/64**
种购买组合可直接排除。其余 20 种保留原始可达性电路。取全部分支的
最大值 775，弱于原 MPS 初筛的正向上界 584。完整模型有 21,887 个变量、
43,576 条约束。100 个小电路中，穷举检查了 361 个分支下的 3,549 个
预算可行赋值。对本算例的 64 个预算可行地块组合，包括 495 分的原解，
另行逐项检查了 43,510 条电路约束和 63 条非平凡分支约束。

```sh
docs=ortools/sat/docs/hard_instances
trial=build/hard-instance-analysis/map10-budget
mkdir -p "$trial"
python3 "$docs/map10_partition.py" datasets/selected-cp-sat-hard/mps/map10.mps \
  "$trial/partition-six.pbtxt" --core-size 6 --target 496
```

### 经原 MPS 回验的解与分支下界

原 MPS 为最小化，记正向得分为原目标的相反数。19 块付费地的方案得到
495 分，耗资 85,117,001，预算为 85,628,419。回验程序从该方案恢复
全部 164,547 个变量，逐一检查变量界、328,818 条原约束及原目标。
原始 `map10.mps` 的 SHA-256 为
`7348389b6b5c18b04733be754f3c58556f55be1d6bec6915d65014de3b62df22`。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/map10.mps
trial=build/hard-instance-analysis/map10-replay
mkdir -p "$trial"
python3 "$docs/map10_verify.py" "$mps" "$docs/map10_incumbent_495.json" --expect -495
python3 "$docs/map10_cases.py" "$mps" "$trial/cases" --depth 5 --supports 12 --min-score 496
```

对每个可达性表达式，自底向上生成能使其成立的全部极小且可负担的地块集合。
OR 门合并各子项的集合族，AND 门取子项集合的并并核算成本。超预算的集合与包含
同族较小集合的集合均可删除。1,611 个带权终端对应 1,675 分，输出涉及
73,603 个不同集合。固定购买决策后，先扣除已买地成本，再按剩余预算过滤各族。
按终端权重选取最多终端共同需要的地块作为分支变量。浅层分割得到 17 个叶子，
可用 `cases.json` 查出每个叶子的购买与禁购清单。七个分支变量的 128 种
布尔赋值各落在唯一叶子。

下表的数字均是正向得分的上界。「不可行」表示 CP-SAT 已排除得分至少 496。
对原 MPS 分支，仅把清单内地块的 `UP 1` 替换为 `FX 0/1`。对局部松弛，
为每个终端寻找与该终端全部可负担集合相交的地块集合。终端若得分，每个
这样的集合至少要买一块地，因此松弛模型的上界适用于原分支。

| 分支 | 得分上界或排除依据 |
|---|---|
| 0、10000、10010、11000 | 必买地块与预算分别给出 445、419、491、436，CP-SAT 均返回不可行 |
| 10001、10011、10100、10101、10110 | 分支原 MPS 分别给出 390、450、409、455、479 |
| 11001、11010、11011、11100 | 分支原 MPS 分别给出 411、406、452、432 |
| 11101、11110 | 分支原 MPS 的界为 501、518，局部松弛均不可行 |
| 10111、11111 | 分支原 MPS 的界为 554、575，局部松弛分别收紧到 530、519 |

在这一步，17 个分支中剩下 2 个，原目标区间为 **[−530, −495]**。
分支 10111 要求买入 `y_21 y_22 y_24 y_30` 且禁购 `y_19`；
11111 要求买入 `y_19 y_21 y_24 y_30 y_45`。要改进原解，两者都要求
买入 `y_21 y_24 y_30`。以下命令复现 10111 的局部松弛，其他分支
可代入清单中的 `bought` 与 `banned`。运行器保存原始响应、命令和日志。

```sh
python3 "$docs/map10_case_cuts.py" "$mps" "$trial/10111.pbtxt" "$docs/map10_incumbent_495.json" \
  --buy y_21 y_22 y_24 y_30 --ban y_19 --floor 496 --samples 48
params='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"reduced_costs" subsolvers:"quick_restart" random_seed:3'
python3 "$docs/run_experiment.py" "$trial/10111.pbtxt" "$trial/cuts-10111" \
  --workers 4 --seconds 75 --parameters "$params"
python3 "$docs/map10_fix_parcels.py" "$mps" "$trial/10111.mps" \
  --buy y_21 y_22 y_24 y_30 --ban y_19
python3 "$docs/run_experiment.py" "$trial/10111.mps" "$trial/mps-10111" \
  --workers 4 --seconds 40 --parameters "${params%random_seed:3}random_seed:1"
```

### −495 的完整最优性证明

CP-SAT 找到的 495 分购买方案见 [地块清单](map10_incumbent_495.json)。
根据原 MPS 的整数标记，146 个地块决策均为二元，164,400 个状态变量
可取 [0,1] 中的实数。每个状态都受所属地块约束。有前驱的状态还受到
上一层前驱之和的约束，因此每个正状态至少有一个正前驱。保留地块决策，
将所有正状态同时上取整到 1 后，仍满足上述约束和固定值。末层目标系数
都是 −1，故一定存在整数得分的最优解。排除得分至少 496 即可证明 −495。

从树根开始，每次把同一尚未决定的地块分为购买和禁购两个分支。对局部
松弛允许的购买方案，逐终端检查它是否包括一条完整可负担路径。若某个终端
实际不可达，每条路径至少缺少一块地。只用该方案未买的地块构造与所有路径
相交的集合，便得到对整个分支成立的新约束。该约束收紧了同一分支内其他
购买方案的可达得分。再次求解后若仍有差距，则继续二分地块。

以保存的可行解启动，8 个 worker 用 **404.611 秒**完成建模、原解回验与
全部分支证明。30 次二分产生 31 个互斥且穷尽的叶子，27 个局部松弛在
得分至少 496 时由原生 CP-SAT 返回 `INFEASIBLE`；另外 4 个叶子的预算
上界分别为 445、419、491、436。对这 4 个叶子移除预算得分上界，仅保留
原购买预算及局部阻断约束，另用 4 个 worker 逐项复核，也全部返回
`INFEASIBLE`。全局得分上界为 495，与逐行回验的可行解相等。

无提示冷启动从原始 MPS 出发，5 个 worker 在 CP-SAT 日志的 13.34 秒首次找到
−495，原始搜索进程用时 55.908 秒。随后从该次输出的 CSV 重新校验原解，
以 8 个 worker 重建分支并证明最优，用时 493.719 秒。外层计时共
**549.673 秒**，包括读入、建模、找解、回验和证明，峰值 8 个 worker。
另一次只使用保存分支树的复验用 **104.333 秒、4 个 worker**，
重新求解的 31 个叶子全部返回 `INFEASIBLE`。

以下第一条命令直接从原始 MPS 找解、验证并搜索证明树；第二条使用所保存的
[分支树和分离方案](map10_certificate.json)，重新从原始 MPS 构建所有叶子的
局部松弛。复验器要求每个叶子都得到原生 CP-SAT 的 `INFEASIBLE` 响应。
运行器将每个输入、命令、原始响应与日志写入新目录。两条命令可独立执行。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/map10.mps
python3 "$docs/map10_solve.py" "$mps" build/hard-instance-analysis/map10-cold-new --workers 8 --seconds 1800
python3 "$docs/map10_replay.py" "$mps" build/hard-instance-analysis/map10-replay-new --workers 4 --seconds 1800
```

早期投影的运行结果解释了为何需要继续细分。下表统一使用正向得分，
最后一列是将松弛选出的地块还原到原 MPS 后的实际得分。

| 输入 | CP-SAT 状态 | 模型得分 | 得分上界 | 地块实际得分 |
|---|---|---:|---:|---:|
| 原 MPS，5 worker，141.075 秒 | FEASIBLE | 495 | 570 | 495 |
| 两地块阻断集 | OPTIMAL | 661 | 661 | 353 |
| 三地块阻断集 | OPTIMAL | 624 | 624 | 343 |
| 额外采样 144 个购买方案 | FEASIBLE | 511 | 563 | 448 |
| 每终端最多 8 组路径 | OPTIMAL | 630 | 630 | 351 |
| 对 496 分目标过滤路径支持 | UNKNOWN | — | 587 | — |

## rococoB10-011000

- 校验流平衡行的系数符号，识别出 45 个独立的双向需求路由，每组由
  10 个节点、一个源和一个汇组成。额外的流环只增加容量消耗，移除后
  保留一条源汇路径。将每条路径加上汇到源的人工弧和未访问节点的自环，
  交给 `subcircuit` 传播。保留原容量限制和设备成本。
  [MIPLIB 条目](https://miplib.zib.de/instance_details_rococoB10-011000.html)
- 原模型初筛目标 19787、下界 10682。4-worker 长跑用 1722.737 秒
  得到目标 19733、下界 12204。原生 `subcircuit` 对照用 4 个 worker、
  175.022 秒，目标 20747、下界 10674。两个状态均为 `FEASIBLE`。
  OR-Tools 的 SCIP 入口用 4 个 worker、1796.075 秒回报 `FEASIBLE`，
  目标 19711、下界约 15588.754。日志在 `rococo-scip`。
  日志在 `baseline-1800s/rococoB10-011000.mps.log` 和
  `rococo-paths/run/rococo_circuit.fzn.log`。

### 从双向容量恢复高容量连通网络

从 450 个流平衡行的物理边关联关系恢复 10 个节点和 45 条边。对同一商品，
沿路每条边消耗相同的一对方向负载。用相邻流平衡行的符号和容量行中的
负载系数统一方向。对每个非平凡割及其补集只保留一份，共 511 个割。
每个割上双向分别汇总必须通过的流量，取较大值，除以容量公因数 128
向上取整。每条边的累计容量为 0、128、512、768、1024 或 1920。

45 组需求中有 30 组至少一个方向超过 128。路径不可拆分，所以这 30 组
需求只能走容量至少 512 的边。再对这些需求生成 511 条割，仅计入高容量边。
该需求图连通，故高容量边必包含一棵生成树。添加 90 个有向布尔变量表示
从节点 9 出发的树，约束每个非根节点恰有一条入树弧，每个不含根的非空
子集至少有一条入弧。任何可行网络均可选出这样的树。

原始设备成本由 45 组设备的 225 个布尔档位变量精确表示。保留 180 条
档位前缀约束，放松逐商品路由。仅用普通割的 CP-SAT 下界为 11726，
加入生成树得到 15223，再加入大需求割得到 **15426**（4 worker，
进程 90.295 秒，原生 90.0105 秒）。首次生成树试验进程计时 19.621 秒，
原生计时 1004.22 秒，故不用于比较速度。只保留每条路径首尾两条边并
计入额外穿越的投影，单节点割和双节点以内的割各运行约 60 秒，下界
分别为 12211、11300。原始目标 20747 的路径通过所有投影行的回验。

### 按高容量边数分支

按 512 档成本做 Kruskal，再从被拒绝的边中依次加入最便宜的边。
任一价格前缀内，连通的 k 边图最多拥有该前缀的森林秩加 k−9 条边，
因为删去 k−9 条边即可得到树。上述贪心选择同时达到该上限或选满前缀。
因此 k 为 9 至 14 时的基础成本下界依次为 12496、13771、15186、
16681、18271、19883。要优于 19733，最多可用 13 条高容量边。

恰好 9 条时，高容量边构成树。删除一条树边，设两侧全部需求的方向最大
流量为 D，大需求的方向最大流量为 H，低容量边总数为 m。若两侧有 q 条
可能的跨割边，则这条树边至少需要 max(H, D−128 min(m,q−1)) 的容量。
对每个子树节点集和根节点求最低连接成本，枚举包含最小编号剩余节点的
子集合为下一棵子树，以此覆盖全部树。低容量边以第 m 便宜的单价计价，
扣除所有非树边相对该单价的正折扣。辅助动态规划对 m=0..36 取最小得到
18402（m=3），m≥7 均至少 20067。单独生成的树松弛交给 CP-SAT，60 秒
内给出下界 9246。动态规划的数值单独列出。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/rococoB10-011000.mps
trial=build/hard-instance-analysis/rococo-replay
mkdir -p "$trial"
python3 "$docs/rococo_cutsets.py" "$mps" "$trial/capacity.pbtxt" --capacity-only --threshold-cuts
python3 "$docs/rococo_backbone.py" "$mps" "$trial/capacity.pbtxt" "$trial/threshold-backbone.pbtxt"
python3 "$docs/rococo_counts.py" "$mps" "$trial/threshold-backbone.pbtxt" "$trial"
python3 "$docs/rococo_tree_bound.py" "$mps" "$trial/tree-nine.pbtxt"
python3 "$docs/rococo_incident.py" "$mps" "$trial/incident-pairs.pbtxt" --cut-size 2
params='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"reduced_costs" subsolvers:"quick_restart" random_seed:3'
python3 "$docs/run_experiment.py" "$trial/threshold-backbone.pbtxt" "$trial/global" --workers 4 --seconds 95 --parameters "$params"
for name in count10 count11 count12; do
  python3 "$docs/run_experiment.py" "$trial/$name.pbtxt" "$trial/$name-run" --workers 4 --seconds 80 --parameters "$params"
done
```

### 分支实测和原模型可行解 19565

对同一带生成树和两组割的模型，用第二档布尔变量之和划分全部方案。
每次使用 4 个 worker。9 条与至少 14 条另用上面的命令运行 count9、
count14，分别设置 85 秒进程时限。其余三项的进程时限为 80 秒。

| 高容量边数 | CP-SAT 下界 | 松弛解成本 |
|---|---:|---:|
| 9 | 15430 | 19343 |
| 10 | 16575 | 19776 |
| 11 | 17778 | 19848 |
| 12–13 | 19040 | 21029 |
| ≥14 | 21581 | 23306 |

纯 CP-SAT 的五个分支取最小下界 15430。把 9 条分支的辅助树下界
18402 也计入后，综合下界为 **16575**。各分支状态都是 FEASIBLE。
上表右列仅涉及设备配置。

全局松弛给出的 19432 配置固定到原模型后不可行。保留该配置允许的
11 条物理边并放开设备档位，CP-SAT 得到局部最优 19876，使用其中 10 条边。
逐次增加其余 35 条边中的一条并要求成本至多 19732，31 个子问题不可行，
4 个子问题的局部最优为 19565、19643、19684、19707。最好的方案来自
按菜单排序、从 0 编号的第 3 号边。它使用 8 条容量 1920 的边和 1 条
容量 1024 的边，全部 4456 个原始变量域和 1667 条约束通过整数回验。
这也达到恰用 9 条高容量边且没有低容量边分支的辅助下界。
[原变量稀疏解](rococo_19565.json) 中省略的变量均为零。

```sh
python3 "$docs/rococo_routes.py" "$mps" verify "$docs/rococo_19565.json"
python3 "$docs/rococo_exchange.py" "$mps" "$docs/rococo_19565.json" "$trial/exchanges"
```

以该解的 9 条高容量边为基准，轮流允许其余 36 条边中的一条升到
512 及以上，所有边均可选 128 档，也可撤掉基准边。以成本至多 19564
求解全部 36 个原模型分支，均返回原生 INFEASIBLE。三路并发，每路
4 个 worker，总耗时 5.839 秒。因此任何严格改进都至少需在这棵树外
启用两条高容量边。此阶段仅证明了局部最优性。

### 恰好 9 条高容量边的最优值为 19449

[新可行解](rococo_19449.json) 使用 5 条 1920 档、4 条 1024 档和
1 条 128 档。将未列出的变量补零，逐项核验了原 MPS 的 4456 个变量域和
1667 条约束。原目标 19449，比上一份可行解低 116。

对旧解的 36 条树外边两两组合，允许其中两条升档，其余树外边均可使用
128 档。630 次 CP-SAT 调用全部排除了成本至多 19564 的方案，耗时
110.091 秒。这项局部证明允许撤掉旧树边，未覆盖更换三条及以上的情形。

为避免依赖旧树，对全部 9 边高容量树进行以下筛选。

1. 固定低容量边数 m，沿前述子树动态规划逆向枚举。每次选取一个子树及
   连接父节点的边，用未选兄弟和子树内部的各自最低成本剪枝。只在乐观
   总成本超过截止值时删除分支。对于 19564 的截止值，跨 m 去重剩下 1447 棵。
2. 在每棵树的 36 条非树边中按价格顺序枚举 m 条低容量边。已选边按实际
   位置抵扣各基本割的需求。尚未选的每条边在每个割都先抵扣 128，并按
   剩余最便宜的档位收费。这个乐观估计已超预算时，所有后续选择均可排除。
   只需找到一种尚未排除的位置组合即可保留整棵树，最终剩下 55 棵。
3. 对每棵候选树从原始 MPS 生成模型，只禁止非树边升至 512 或以上，
   全部低容量选择、路径及原成本约束均交给 CP-SAT。在成本上限 19564 下，
   51 个分支不可行，4 个分支最优值为 19449、19458、19534、19547。
   求解及原解回验共 10.456 秒。新解来自菜单序号 8、13、15、20、23、
   31、32、34、38 组成的树。
4. 将截止值降至 19448，从头重新筛选得到 19 棵树，CP-SAT 在 3.575 秒内
   对全部 19 棵返回 INFEASIBLE。另对新解的 36 种单边扩展全部证明不可行，
   耗时 6.893 秒。每轮至多三路并行，每路 4 个 worker。

对带阈值割和生成树的容量松弛加入成本上限 19448，12–13 条分支两次
均返回 INFEASIBLE（1.875、2.653 秒）。任何改进都需要恰好 10 或 11 条
高容量边，且至少两条位于新树之外。这两支在 4 worker、70 秒内部限时下
均为 UNKNOWN，下界分别为 16551 和 17882。10 条沿用此前更强的 16575。
结合前述分支的 CP-SAT 下界，此阶段的全局区间为 [16575, 19449]。
下列复验沿用本节的 mps、docs、trial 及阈值容量模型，树生成和路由核验
须使用一致的目标截止值。树列表用于确定分支，核验阶段重新读取原 MPS。

```sh
python3 "$docs/rococo_counts.py" "$mps" "$trial/threshold-backbone.pbtxt" "$trial/capped" --cutoff 19448
for n in 10 11 12; do
  python3 "$docs/run_experiment.py" "$trial/capped/count$n.pbtxt" "$trial/capped/run$n" --workers 4 --seconds 75 --parameters "$params"
done
python3 "$docs/rococo_routes.py" "$mps" verify "$docs/rococo_19449.json"
python3 "$docs/rococo_exchange.py" "$mps" "$docs/rococo_19565.json" "$trial/pairs" --size 2
python3 "$docs/rococo_tree_candidates.py" "$mps" "$trial/capacity.pbtxt" "$trial/trees.pbtxt" --cutoff 19564
python3 "$docs/rococo_exchange.py" "$mps" "$docs/rococo_19565.json" "$trial/search" --trees "$trial/trees.json"
python3 "$docs/rococo_tree_candidates.py" "$mps" "$trial/capacity.pbtxt" "$trial/confirm.pbtxt" --cutoff 19448
python3 "$docs/rococo_exchange.py" "$mps" "$docs/rococo_19449.json" "$trial/check" --trees "$trial/confirm.json"
python3 "$docs/rococo_exchange.py" "$mps" "$docs/rococo_19449.json" "$trial/one-more"
```

### 全局最优性证明，原目标 19449

所有费用均为整数。对已回验的 [19449 方案](rococo_19449.json)，只须
排除成本不超过 19448 的网络。高容量边包含一棵生成树，因此至少 9 条。
9 条时采用上节子树递推及原模型回验，12–13 条和 14–45 条分别交给
带成本上限的 CP-SAT 容量松弛。以下是对剩余两支的处理。

| 高容量边数 | 基础成本可承受且覆盖所有节点 | 经过叶节点检查且连通 | 满足全部必要条件的候选 |
|---|---:|---:|---:|
| 10 | 1,195,687,603 | 347,165,621 | 1 |
| 11 | 3,340,576,094 | 472,941,867 | 0 |

1. 按 512 档成本排序，在 45 条物理边中递增选取固定数量的边。
   余下最便宜的边仍会超支，或未覆盖的节点数超过剩余边数的两倍时剪枝。
   按前四条边的组合序号对 4 取模分片，每个组合恰好进入一个分片。
   若某节点只接一条高容量边，该边须独自承担该节点全部大需求的方向峰值。
   各条边只收取一次必要升级费。删除不连通的候选。
2. 在高容量图上求各大需求端点间的最少跳数，乘以该需求双向流量和，
   再加小需求至少一跳的 2030 单位。对每个可能的低容量边数 m，先扣除
   全图最便宜的 m 条 128 档边费用。每个高容量边的首次升级费用都按
   升至 768 的差价计算，却允许获得升至 1920 的全部双向增量 2816。
   即使如此仍无法承载所需流量时才剪枝。
3. 对 511 个割，先假定每条低容量边均可同时对所有割贡献 128。高容量边
   的跨割容量必须至少为 max(H, D−128m)。随后返还预扣的低容量边费，
   尝试按真实价格和位置安装至多 m 条低容量边，检查每个割的大需求和总需求。
   两轮遇到不满足的割时，任何可行补全都必须提升至少一条跨割边的容量。
   按第一条提升的边分支，冻结此前未提升的边，允许所选边继续升档。
   费用单调不减，已满足的割继续成立。找到一个满足必要条件的方案后，
   保留整个高容量边集合，随后重新允许全部档位。
4. 11 条分支在上述结构筛选后为空。10 条分支仅余菜单序号
   `15 8 29 20 38 19 13 22 39 23`。限制其余 35 条边至多使用 128 档，
   保留全部原始路由决策和成本上限。CP-SAT 给出 `INFEASIBLE`。
   两支联合复验耗时 124.867 秒。分支筛选使用整数枚举，原路由判定
   使用 CP-SAT。最终状态由脚本汇总各分支和原解回验结果。

从保存的 19449 可行解启动的五分支联合复验用时 **116.415 秒**，其中
10 和 11 条分支共用 108.598 秒。19 个九边候选、1 个十边候选和两组
更高边数的容量松弛共 22 份原生 CP-SAT 响应均为 INFEASIBLE。
此计时包含原解校验、建模、结构枚举和求解，查找初始解和编译另计。

复现时从仓库根目录运行。预处理并行 8 个单线程进程，完成后再启动
CP-SAT，最多同时运行三个 4-worker 子问题。输出目录须为新目录。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/rococoB10-011000.mps
trial=build/hard-instance-analysis
mkdir -p "$trial"
c++ -O3 -std=c++20 "$docs/rococo_networks.cc" -o "$trial/rococo-enum"
python3 "$docs/rococo_verify_optimum.py" "$mps" "$docs/rococo_19449.json" \
  "$trial/rococo-enum" "$trial/rococo-full-replay"
```

两个 MPS 结构试验的复现命令可分别设置以下 `model`、`variant` 和 `compiler`。

```sh
model=map10
variant=map10-reachability
compiler=map10_reachability.py
# rococoB10-011000 uses variant=rococo-paths and compiler=rococo_circuit.py.
trial=build/hard-instance-analysis/$variant
docs=ortools/sat/docs/hard_instances
mkdir -p "$trial"
python3 "$docs/$compiler" "datasets/selected-cp-sat-hard/mps/$model.mps" "$trial/$model.mzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/$model.fzn" "$trial/$model.mzn"
python3 "$docs/run_experiment.py" "$trial/$model.fzn" "$trial/replay" --workers 4
```

## accap_a30_f300_t120

- 原模型为 300 架航班在固定时间内分配连续柜台，最小化最高柜台号
  `D` 与各航司跨度 `S` 之和。时间区间重叠图的极大团可以由起始时刻
  扫描得到。每个极大团加原生 `disjunctive`，精确表达柜台不重叠。
  [原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2024/accap)
- 任意时刻的总柜台需求给出 `D >= 64`。对每个航司，同时活跃的多架
  航班的柜台需求之和减一是跨度下界。将一对航班在原模型中的两个跨度
  不等式相加，也能得到下界。合计得到 `sum(S) >= 191`。本例各航司
  的下界都覆盖单航班自身的高度，因此可用一个起始柜台和一个跨度替代
  每对航班的不等式。目标 258 来自原模型长跑，已逐对核验柜台冲突及
  原目标值。上下界将全模型的总松弛量收至 3。
- 原模型 4 个 worker 耗时 1795.290 秒，目标 258、下界 255。
  改写用 8 个 worker，在 1.66 秒通过已验证 hint 重得 258，
  在 290.749 秒主动结束，状态 `FEASIBLE`，界仍为 255。
- 如果某航司同一时刻的航班正好占满跨度，其他航司不能使用这段柜台。
  加入该推论并测试是否存在优于 258 的解，4 个 worker、396.792 秒
  主动结束，返回 `UNKNOWN`，下界 255。日志分别在
  `accap-cliques/run/accap_a30_f300_t120.fzn.log` 和
  `accap-cliques/filled-run/accap_filled_bands.fzn.log`。
- 固定目标 255 时，最高柜台号必须为 64，每个航司的跨度都必须达到
  自身下界，第 49 时刻的航班恰好覆盖全部柜台。引入航班相对本航司首个
  柜台的偏移，3 个 worker、355.322 秒仍为 `UNKNOWN`。
- 对航司单独枚举最小宽度内的摆放，保留 1573 个航班偏移，原域有
  1768 个。对两航司枚举共同摆放，排除 2053 个经完整搜索证明不可行
  的相对位置。112 个达到节点上限的位置继续保留。仅保留高峰前后
  三个时刻的航班、所有航司起点与这些相对位置不等式的松弛，在
  1 个 worker、3.769 秒找到可行解。该结果只适用于松弛模型。
  加回全部航班后，1 个 worker、355.368 秒仍为 `UNKNOWN`。
  新日志位于 `accap-cliques` 下的 `peak-tiling-run`、
  `band-relaxation-run` 和 `projected-single-run`。
- 将航班偏移表用于达到最小跨度的航司，并仅在两个航司都达到最小跨度
  时加入相对位置禁式。这样仍覆盖全部目标不超过 257 的排布。CP-SAT
  用 4 个 worker 在 118.77 秒找到 **257**，130.217 秒返回
  `FEASIBLE`，下界 **255**。独立检查了所有航班的柜台冲突和原跨度约束，
  重新算得最高柜台号 66、跨度和 191、目标 257。可行排布保存在
  `accap_incumbent_257.dzn`，日志在 `accap-cliques/conditional-projected-run`。
- 以回验过的 257 为新截止值后，若存在更好的解，则最高柜台号只能为
  64 或 65。`accap_counter_branch.mzn` 固定柜台数分别做 CP-SAT 试验。
  64 个柜台的模型增加了峰值时刻每个柜台恰好被一个航班占用的推论。
  两段均用 6 个 worker，分别在 235.237 和 235.183 秒结束，均返回
  `UNKNOWN`，分支下界为 255 和 256。全局已回验可行值和下界仍为
  257 和 255。日志在 `accap-cliques/cp-sat-branch-0` 和
  `accap-cliques/cp-sat-branch-1`。
- 对回验排布中每对同时活跃的航班，保留其柜台顺序会产生一条差分
  不等式。将顺序、柜台边界和航司最小跨度放在同一张图中，逐条验证
  负环的边权和。65 柜台分支中所有航司跨度均取最小值，环内至少一个
  顺序必须改变。64 柜台分支最多允许一个航司增加一格跨度，子句中也
  保留能单独抵消环权重缺口的航司变量。两个分支分别从 2635 个初始
  顺序中得到 62 和 39 条有效子句。日志目录为 `accap-cliques/order-cycles`。
  加入子句后，完整的 64 和 65 柜台分支均用 3 个 worker，分别在
  495.277 和 395.221 秒返回 `UNKNOWN`，下界仍为 255 和 256。
- 将修复限制在负环筛出的航班，或扩展到这些航班所属航司。两个 65
  柜台的搜索均由 CP-SAT 在预处理内判为 `INFEASIBLE`，进程各用
  4.628 和 0.703 秒。该状态适用于保留了指定顺序的局部模型。
- 在完整的 65 柜台分支中，令 `s[a]` 为航司 `a` 所有航班的最小起始
  柜台，`s257[a]` 是回验排布的对应值。对所有航司加
  `abs(s[a] - s257[a]) <= r`，用 3 个 worker 得到以下结果。

  | `r` | CP-SAT 状态 | 墙钟秒数 | 日志子目录 |
  | ---: | --- | ---: | --- |
  | 6 | `INFEASIBLE` | 0.272 | `radius65` |
  | 12 | `INFEASIBLE` | 3.362 | `radius65-12` |
  | 24 | `UNKNOWN` | 120.343 | `radius65-24` |

- 固定 `r=12`，只约束时刻 49 有活跃航班的 15 家航司。1 个 worker
  在 13.059 秒证明 `INFEASIBLE`。因此，任何满足柜台平移、镜像对称性
  约束的 65 柜台改进排布，在该集合中必有一家满足
  `abs(s[a] - s257[a]) >= 13`。从所有航司中删去前五家也得到不可行
  （4.940 秒），删去后五家则返回 `UNKNOWN`（24.268 秒）。日志依次在
  `focus-peak`、`focus-without-first`、`focus-without-last`。最终版
  `accap_band_radius.mzn` 对高峰航司的窗口用 1 个 worker 复现了证明
  （6.136 秒），然后取窗口约束的否定，得到加回完整分支的有效子句。
- 加入位移子句后，完整 65 柜台分支用 6 个 worker 在 180.219 秒
  返回 `UNKNOWN`，下界 256。同配置的对照在 180.164 秒也返回
  `UNKNOWN`，下界同为 256。日志在 `peak-displacement-cut` 和
  `peak-displacement-control`。本例的已回验可行值和全局下界仍为
  257 和 255。
- 时刻 49 有 20 个航班，恰好需要 64 个柜台。把航班按起始柜台排序，
  相邻航班之间的起始位置差等于前一航班的宽度。65 柜台分支恰好多出
  一个空柜台，用宽度为一的节点补上。`accap_peak_circuit.mzn` 用
  CP-SAT 的原生回路表达这个顺序，加一个虚拟节点把队列末端接回
  首端，首端从 1 开始，末端结束于 `D+1`。该约束适用于任一原排布。
  分别检查 64 柜台目标 255 和 65 柜台目标 256，后者沿用已证明的
  高峰航司位移约束。两次均用 3 个 worker，分别用 360.433 和
  300.356 秒返回 `UNKNOWN`。日志在 `accap-cliques/peak-circuit`
  下的 `exact-255-replay` 和 `exact-256`。让固定搜索优先决定 64 柜台
  分支的回路后继，3 个 worker、130.355 秒仍返回 `UNKNOWN`，日志
  在 `exact-255-peak-first`。本轮全局可行值和下界仍为 257 和 255。

```sh
trial=build/hard-instance-analysis/accap-cliques
docs=ortools/sat/docs/hard_instances
data="$challenge/2024/accap/accap_a30_f300_t120.json"
mkdir -p "$trial"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/accap.fzn" \
  "$docs/accap_cliques.mzn" "$data" "$docs/accap_incumbent.dzn"
python3 "$docs/run_experiment.py" "$trial/accap.fzn" "$trial/replay" \
  --workers 8 --parameters=use_strong_propagation_in_disjunctive:true
python3 "$docs/accap_band_projection.py" "$data" "$trial/airline_pairs.dzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/accap_projected.fzn" "$docs/accap_projected.mzn" \
  "$data" "$trial/airline_pairs.dzn" "$docs/accap_incumbent.dzn"
python3 "$docs/run_experiment.py" "$trial/accap_projected.fzn" "$trial/projected-replay" \
  --workers 1 --seconds 360 --parameters=use_strong_propagation_in_disjunctive:true
minizinc --solver com.google.ortools.sat --compile --no-output-ozn -D 'radius=3;' \
  --output-fzn-to-file "$trial/accap_band_relaxation.fzn" "$docs/accap_band_relaxation.mzn" \
  "$data" "$trial/airline_pairs.dzn"
python3 "$docs/run_experiment.py" "$trial/accap_band_relaxation.fzn" "$trial/band-replay" \
  --workers 1 --seconds 180 \
  --parameters='interleave_search:false use_strong_propagation_in_disjunctive:true'
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/accap_conditional_projected.fzn" \
  "$docs/accap_conditional_projected.mzn" "$data" "$trial/airline_pairs.dzn" \
  "$docs/accap_incumbent.dzn"
python3 "$docs/run_experiment.py" "$trial/accap_conditional_projected.fzn" "$trial/conditional-replay" \
  --workers 4 --seconds 135 --parameters='extra_subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true'
python3 "$docs/accap_verify.py" "$data" "$trial/conditional-replay/accap_conditional_projected.fzn.log" --expect 257
for extra in 0 1; do
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn -D "extra_counters=$extra;" \
    --output-fzn-to-file "$trial/accap_branch_$extra.fzn" "$docs/accap_counter_branch.mzn" \
    "$data" "$trial/airline_pairs.dzn" "$docs/accap_incumbent_257.dzn"
  python3 "$docs/run_experiment.py" "$trial/accap_branch_$extra.fzn" "$trial/cp-sat-branch-replay-$extra" \
    --workers 6 --seconds 240 --parameters='extra_subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true' &
done
wait
```

差分环子句的复现命令复用上述航司排布投影。

```sh
cycles="$trial/order-cycles"
mkdir -p "$cycles"
for extra in 0 1; do
  counters=$((64 + extra))
  python3 "$docs/accap_order_cycles.py" "$data" "$docs/accap_incumbent_257.dzn" \
    "$cycles/cycles$counters.dzn" --counters "$counters"
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
    -D "extra_counters=$extra; repair_mode=0;" \
    --output-fzn-to-file "$cycles/branch$counters.fzn" "$docs/accap_order_cycle_model.mzn" \
    "$data" "$trial/airline_pairs.dzn" "$docs/accap_incumbent_257.dzn" "$cycles/cycles$counters.dzn"
  python3 "$docs/run_experiment.py" "$cycles/branch$counters.fzn" "$cycles/replay-$counters" \
    --workers 3 --seconds "$((500 - 100 * extra))" \
    --parameters='extra_subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true'
done
```

以下命令复现高峰航司窗口的不可行证明，并对比同一 65 柜台分支加入
位移子句前后的结果。

```sh
printf '%s\n' 'band_focus = {6, 7, 13, 16, 17, 18, 19, 21, 22, 24, 25, 27, 28, 29, 30};' \
  > "$cycles/focus-peak.dzn"
for window in true false; do
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
    -D "extra_counters=1; repair_mode=0; band_radius=12; restrict_to_window=$window;" \
    --output-fzn-to-file "$cycles/peak-window-$window.fzn" "$docs/accap_band_radius.mzn" \
    "$data" "$trial/airline_pairs.dzn" "$docs/accap_incumbent_257.dzn" \
    "$cycles/cycles65.dzn" "$cycles/focus-peak.dzn"
done
python3 "$docs/run_experiment.py" "$cycles/peak-window-true.fzn" "$cycles/peak-proof-replay" \
  --workers 1 --seconds 45 \
  --parameters='interleave_search:false extra_subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true'
python3 -c 'import json, sys; assert json.load(open(sys.argv[1]))["status"] == "INFEASIBLE"' \
  "$cycles/peak-proof-replay/result.json" && (
  sat_params='extra_subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true'
  python3 "$docs/run_experiment.py" "$cycles/peak-window-false.fzn" "$cycles/peak-cut-replay" \
    --workers 6 --seconds 185 --parameters="$sat_params" &
  python3 "$docs/run_experiment.py" "$cycles/branch65.fzn" "$cycles/peak-control-replay" \
    --workers 6 --seconds 185 --parameters="$sat_params" &
  wait
)
```

```sh
peak="$trial/peak-circuit"
mkdir -p "$peak"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  -D 'extra_counters=0; repair_mode=0;' --output-fzn-to-file "$peak/branch-64.fzn" \
  "$docs/accap_peak_circuit.mzn" "$data" "$trial/airline_pairs.dzn" \
  "$docs/accap_incumbent_257.dzn" "$cycles/cycles64.dzn"
sed -E 's/^var [0-9]+\.\.[0-9]+(: objective)/var 255..255\1/' "$peak/branch-64.fzn" > "$peak/branch-64-255.fzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  -D 'extra_counters=1; repair_mode=0; band_radius=12; restrict_to_window=false;' \
  --output-fzn-to-file "$peak/branch-65-displacement.fzn" \
  "$docs/accap_peak_circuit.mzn" "$docs/accap_band_radius.mzn" "$data" "$trial/airline_pairs.dzn" \
  "$docs/accap_incumbent_257.dzn" "$cycles/cycles65.dzn" "$cycles/focus-peak.dzn"
sat_params='extra_subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true'
python3 "$docs/run_experiment.py" "$peak/branch-64-255.fzn" "$peak/exact-255-check" \
  --workers 3 --seconds 365 --parameters="$sat_params"
python3 "$docs/run_experiment.py" "$peak/branch-65-displacement.fzn" "$peak/exact-256-check" \
  --workers 3 --seconds 305 --parameters="$sat_params"
sed 's/^solve /solve :: int_search(next,first_fail,indomain_min,complete) /' \
  "$peak/branch-64-255.fzn" > "$peak/branch-64-255-peak-search.fzn"
python3 "$docs/run_experiment.py" "$peak/branch-64-255-peak-search.fzn" "$peak/peak-first-check" \
  --workers 3 --seconds 135 --fixed-search \
  --parameters='num_full_subsolvers:2 subsolvers:"fixed" subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true use_optimization_hints:false'
```

### 柜台占用与航司局部位置表

比较 64、65 柜台两个改进分支。加上原有截止 `objective < 257` 后，
64 柜台分支覆盖目标 255 和 256，65 柜台分支只覆盖目标 256。
两个分支都保留原来的航司跨度、柜台不交叠和对称性约束。

柜台占用模型将同一航班使用某个柜台的状态共享给所有包含该航班的
时段。每个极大同时活跃集合内，每个柜台至多被一个航班使用。
若该集合的总需求等于柜台数，则每个柜台恰用一次。对航司再用
柜台占用约束其跨度的起点和终点。全量模型覆盖 96 个极大同时活跃
集合，峰值模型只覆盖需求至少为 58 的 4 个集合，涉及 31 个航班。

局部位置表模型把同一航司内的航班按时间重叠图分成连通分量。
对每个非单点分量，分别枚举航司达到最小跨度、以及增加一个柜台时的
相对起始位置。任何更宽的航司范围都会使目标达到 257 或以上。
枚举完全结束的 53 个分量生成 7200 个位置元组，将航司跨度与该分量
的所有偏移量放入同一个 CP-SAT 表约束。原模型继续约束不同航司
以及不同分量之间共享的柜台位置。

独立遍历了 53 张表的全部候选局部排布，核对元组集合完全一致。
以下每次运行用 3 个 worker。同一批并行最多 12 个 worker，8 次
求解的进程墙钟时间之和为 1723.331 秒。

| 模型 | 64 柜台搜索变量数 | 墙钟秒 | 65 柜台搜索变量数 | 墙钟秒 |
| --- | ---: | ---: | ---: | ---: |
| 原分支对照 | 5899 | 300.217 | 1288 | 300.163 |
| 全量柜台占用 | 40887 | 300.762 | 38760 | 300.928 |
| 峰值柜台占用 | 8339 | 130.342 | 6099 | 130.339 |
| 航司局部位置表 | 8871 | 130.363 | 2495 | 130.217 |

8 次均返回 `UNKNOWN`，64 和 65 柜台的分支下界分别为 255 和
256，均未找到低于 257 的可行排布。全量占用明显增大了预处理后
进入搜索的模型。峰值占用减少了额外变量，在 130 秒预算内同样没有
收紧目标界。日志位于 `build/hard-instance-analysis/accap-occupancy`。

```sh
docs=ortools/sat/docs/hard_instances
trial=build/hard-instance-analysis/accap-occupancy-replay
data="$challenge/2024/accap/accap_a30_f300_t120.json"
mkdir -p "$trial"
python3 "$docs/accap_band_projection.py" "$data" "$trial/airline_pairs.dzn"
python3 "$docs/accap_offset_tables.py" "$data" "$trial/offset-tables.mzn"
sat_params='extra_subsolvers:"max_lp" use_strong_propagation_in_disjunctive:true use_optimization_hints:false'
for group in control:occupancy focused:tables; do
  for variant in "${group%:*}" "${group#*:}"; do
    for extra in 0 1; do
      fields="extra_counters=$extra;"
      case "$variant" in
        control) model="$docs/accap_counter_branch.mzn"; budget=305 ;;
        occupancy) model="$docs/accap_counter_occupancy.mzn"; fields="$fields minimum_occupancy_load=0;"; budget=305 ;;
        focused) model="$docs/accap_counter_occupancy.mzn"; fields="$fields minimum_occupancy_load=58;"; budget=135 ;;
        tables) model="$trial/offset-tables.mzn"; budget=135 ;;
      esac
      label="$variant-$extra"
      minizinc --solver com.google.ortools.sat --compile --no-output-ozn -I "$docs" \
        --output-fzn-to-file "$trial/$label.fzn" -D "$fields" \
        "$model" "$data" "$docs/accap_incumbent_257.dzn" "$trial/airline_pairs.dzn"
      python3 "$docs/run_experiment.py" "$trial/$label.fzn" "$trial/$label-run" \
        --workers 3 --seconds "$budget" --parameters="$sat_params" &
    done
  done
  wait
done
```

## traininstance2

- 原 MPS 把每辆列车的末站人数乘以到达时间，展开为 501 个载客量取值
  的线性编码。每组由一条取值和式、互补指示量、比例辅助量和两侧 Big-M
  不等式组成。`train_recover_products.py` 验证每行的系数、右端、相关
  变量界和外部引用，恢复 5 个 `int_times`，移除 12,515 个辅助量和
  15,025 条线性行。[MIPLIB 条目](https://miplib.zib.de/instance_details_traininstance2.html)
- 同名 MiniZinc Challenge 源模型重新编译后，4 个 worker 在 0.11 秒
  得到目标 71820。在 208.607 秒主动结束，状态 `FEASIBLE`，下界
  60420。原 MPS 的 20 秒初筛为目标 72100、下界 4406。
  [原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2012/train)
- 固定各站各趟车的乘客截止时刻后，可以按车次和车站递推最早到发时刻。
  行程、站台间隔、上客时间、时刻表和乘客截止时刻均是下界。如果原上客
  规则要求发车恰等于截止时刻，向前压缩时它仍是一个下界且原值已相等。
  因此压缩保留可行性并弱改善目标。此变体和直接由 MPS 恢复的版本
  分别在 `traininstance2-native/earliest-run` 和 `traininstance2-native/recovered-run`。
  两次均得到 71820。最早时刻模型用 4 个 worker、451.983 秒达到下界
  63470，直接恢复的模型用 3 个 worker、246.706 秒达到下界 58510。
- 用 CP-SAT 检查原 MPS 恢复模型与枚举所需的时刻表、车站间隔、上客
  规则和乘客总量之间是否存在反例，单 worker 耗时 8.808 秒返回
  `INFEASIBLE`。因此枚举的约束对原 MPS 成立。
- 枚举上一趟车的离站时刻和各站乘客截止时刻。相同状态保留更低的前缀
  代价，并用剩余列车最早时刻和容量计算下界。7.854 秒访问了
  100,539,785 个前缀，排除了低于实际可行值 71820 的解。
- 加入推导出的下界后，CP-SAT 用 1 个 worker、37.530 秒返回
  `OPTIMAL`，目标和界均为 71820。末站到达时刻为 `[29,39,49,59,69]`，
  载客量为 `[300,310,300,300,270]`，独立回算所得目标一致。
  证书日志在 `traininstance2-native/schedule-check/verify_mps_schedule.fzn.log`，
  最优解日志在 `traininstance2-native/certified-run/train_certified.fzn.log`。

```sh
trial=build/hard-instance-analysis/traininstance2-native
docs=ortools/sat/docs/hard_instances
source="$challenge/2012/train"
mkdir -p "$trial"
python3 "$docs/train_recover_products.py" \
  datasets/selected-cp-sat-hard/mps/traininstance2.mps "$trial/traininstance2_recovered.mzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/traininstance2_recovered.fzn" "$trial/traininstance2_recovered.mzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn -I "$source" \
  --output-fzn-to-file "$trial/earliest.fzn" \
  "$docs/train_earliest.mzn" "$source/instance.2.dzn"
python3 "$docs/run_experiment.py" "$trial/earliest.fzn" "$trial/earliest-replay" --workers 4
minizinc --solver com.google.ortools.sat --compile --no-output-ozn -I "$trial" \
  --output-fzn-to-file "$trial/train_verify_schedule.fzn" "$docs/train_verify_schedule.mzn"
python3 "$docs/run_experiment.py" "$trial/train_verify_schedule.fzn" "$trial/verify-replay" \
  --workers 1 --seconds 120
python3 -c 'import json,sys; assert json.load(open(sys.argv[1]))["status"] == "INFEASIBLE"' \
  "$trial/verify-replay/result.json" || exit 1
c++ -std=c++20 -O3 "$docs/train_enumerate.cc" -o "$trial/enumerate_trains"
"$trial/enumerate_trains" 71820 > "$trial/train_lower.dzn"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn -I "$trial" \
  --output-fzn-to-file "$trial/train_certified.fzn" \
  "$docs/train_certified.mzn" "$trial/train_lower.dzn"
python3 "$docs/run_experiment.py" "$trial/train_certified.fzn" "$trial/certified-replay" \
  --workers 1
```

## tower_500_500_50_300-05

- 每部手机连接到信号最强的基站，同分时选择索引最小者。最佳信号由
  取整后的衰减系数决定，覆盖下界仍用原实数衰减计算。把每个连接选择
  翻译为基站功率等级的阈值蕴含，能保留这两种规则。连接到超载基站的
  手机不计分。[原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2025/tower)
- 原 FlatZinc 的 4-worker 长跑返回 `FEASIBLE`，1795.887 秒，
  目标 213、上界 219。按原信号并列与容量规则独立回算了 213。
- 逐阈值改写用 4 个 worker，180.109 秒主动结束，目标 205、上界
  224，状态 `FEASIBLE`。共享变体把同一对基站相同衰减比的比较合并。
  3 个 worker、369.071 秒主动结束，返回 `UNKNOWN`，上界 289。
- 共享变体再按手机计分，并补上基站被标记为可服务时的负载限制。
  3 个 worker 通过原功率 hint 找到 213，125.620 秒主动结束，状态
  `FEASIBLE`，上界 272。原模型的长跑保有最好的已知界。
  三个日志分别在 `tower-thresholds/run`、`tower-thresholds/shared-run`
  和 `tower-thresholds/score-run`。
- 新的布尔改写为每部手机把所有 `(基站, 功率档)` 按整数信号强度降序、
  基站编号升序排列。一个事件成立当且仅当该基站的实际功率达到对应档位。
  第一个成立的事件给出最强基站。因为信号随功率单调，同一基站连续出现
  的一段事件可合并为最低档的一个布尔量。加上原实数信号的覆盖门槛、
  原始负载与超载判定后，模型保留原目标。全域有 25,764 段信号事件和
  3,180 个可覆盖的连接选择。用 10,440 个小规模赋值穷举检查了信号并列
  和合并规则，固定全部功率档时用 1 个 worker 在 0.258 秒重得 213。
- 直接写前缀析取会让 MiniZinc 把前缀重复展开，生成约 96 MB 的
  FlatZinc。改为显式三元及更短的子句后，输出约 13 MB。在保留目标
  大于 213 的全域试验中，6 个 worker 在 232.583 秒主动结束，返回
  `UNKNOWN`，上界 245。同样测试目标大于 213 的原模型在 321.973 秒
  主动结束，返回 `UNKNOWN`，上界 240。两次都未改进历史上界 219。
  日志在 `event-clauses-cutoff` 和 `original-cutoff-control`。
- 将各基站限制在 `tower_incumbent_213.dzn` 所给功率的上下 1 档内，
  106 部手机的最强基站即可固定。3 个 worker 用 2.341 秒证明布尔
  改写的最优值为 213。只给原 FlatZinc 加上相同的功率区间，用
  3 个 worker 在 4.863 秒独立复证了 213。任何更好的排布都至少要让
  一个基站偏离该参考功率 2 档。`tower_fzn_window.py` 校验原窗口
  模型和已结束的 `OPTIMAL` 结果，随后生成窗口的补集和改进目标截止值。
  日志在 `radius-1-search` 和 `original-radius-one-proof`。
- 对相同排布统一扩大到上下 2 档和上下 3 档。两次均用 3 个 worker，
  分别在 240.445 和 240.614 秒返回 `FEASIBLE`，目标分别为 213 和
  211，两份赋值均通过原始规则回验。上界分别为 227 和 255。日志在
  `radius-2-search` 和 `radius-3-repair-hint`。
- 参考排布中有六座超载基站（2、13、28、38、45、50）。将它们的功率域
  恢复到 1 至 10，其他基站保留上下 1 档。布尔模型有 1,844 段事件、
  965 个连接选择，6 个 worker 用 4.186 秒证明该窗口内最优仍为 213。
  因此要改进，至少有一座在参考排布中未超载的基站需要调动 2 档。
  CP-SAT 在原 FlatZinc 上用 3 个 worker、42.566 秒复证了 213。
  日志在 `overloaded-window-search` 和 `original-free-overloaded`。
- 在六座超载基站已经放开的窗口中，还有七座基站与之没有任何共同的
  候选手机。这七座也放开后，CP-SAT 在布尔模型上用 6.662 秒、在原
  FlatZinc 上用 52.864 秒分别证明最优仍为 213。于是超过 213 的解
  必须让其余 37 座基站中的至少一座偏离参考档位 2 档或更多。
  日志在 `events-free-thirteen` 和 `original-free-thirteen`。
- 再按与超载基站共享候选手机的数量、各自候选手机总数和编号排序，
  放开 20 座基站。其余 30 座仍限于参考功率上下 1 档。布尔模型有
  2,784 段事件、1,282 个连接选择，3 个 worker 在 63.252 秒证明
  最优为 213。因此要超过 213，这 30 座基站中的至少一座需偏离 2 档或更多。
  同窗口的原 FlatZinc 用 3 个 worker、90.861 秒返回 `FEASIBLE`，
  目标 213、上界 230。
  继续放开 27 座的试验用 3 个 worker 在 90.587 秒返回 `UNKNOWN`，
  上界 257。日志在 `events-free-20`、`original-free-20` 和 `events-free-27`。
- 只排除原始上下 1 档窗口的整模用 6 个 worker、360.862 秒返回
  `UNKNOWN`，上界 232。再把放开 13 座的窗口从整模排除，结合历史上界
  显式保留目标 `[214,219]`，6 个 worker、120.824 秒返回 `UNKNOWN`。
  全局可行值和上界仍为 213 和 219。日志在 `original-outside-one` 和
  `original-outside-thirteen`。

```sh
trial=build/hard-instance-analysis/tower-thresholds
docs=ortools/sat/docs/hard_instances
data="$challenge/2025/tower/tower_500_500_50_300-05.dzn"
hint=build/hard-instance-analysis/baseline-1800s/tower_500_500_50_300-05.fzn.log
mkdir -p "$trial"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/tower_thresholds.fzn" "$docs/tower_thresholds.mzn" "$data"
python3 "$docs/run_experiment.py" "$trial/tower_thresholds.fzn" "$trial/threshold-replay" --workers 4
python3 "$docs/tower_shared.py" "$data" "$trial/tower_shared.mzn" --hint-log "$hint" --group-scores
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/tower_shared.fzn" "$trial/tower_shared.mzn"
python3 "$docs/run_experiment.py" "$trial/tower_shared.fzn" "$trial/shared-replay" --workers 3
```

以下命令从仓库保存的 213 分排布复现布尔模型和原模型的局部证明。

```sh
incumbent="$docs/tower_incumbent_213.dzn"
original=datasets/selected-cp-sat-hard/fzn/tower_500_500_50_300-05.fzn
sat_params='extra_subsolvers:"max_lp" extra_subsolvers:"objective_lb_search_no_lp"'
for radius in 1 2 3; do
  name="$trial/tower_radius_$radius"
  python3 "$docs/tower_event_model.py" "$data" "$name.mzn" --hint-log "$incumbent" --radius "$radius"
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
    --output-fzn-to-file "$name.fzn" "$name.mzn"
done
python3 "$docs/run_experiment.py" "$trial/tower_radius_1.fzn" "$trial/radius-one-replay" \
  --workers 3 --seconds 185 --parameters="$sat_params"
python3 "$docs/run_experiment.py" "$trial/tower_radius_2.fzn" "$trial/radius-two-replay" \
  --workers 3 --seconds 245 --parameters="$sat_params"
python3 "$docs/run_experiment.py" "$trial/tower_radius_3.fzn" "$trial/radius-three-replay" \
  --workers 3 --seconds 245 --parameters="$sat_params repair_hint:true hint_conflict_limit:10000"
python3 "$docs/tower_event_model.py" "$data" "$trial/tower_overloaded_window.mzn" \
  --hint-log "$incumbent" --radius 1 --unrestricted 2 13 28 38 45 50 --above 212
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/tower_overloaded_window.fzn" "$trial/tower_overloaded_window.mzn"
python3 "$docs/run_experiment.py" "$trial/tower_overloaded_window.fzn" "$trial/overloaded-window-replay" \
  --workers 6 --seconds 185 --parameters='extra_subsolvers:"max_lp" repair_hint:true hint_conflict_limit:10000'
python3 "$docs/tower_fzn_window.py" "$original" "$incumbent" "$trial/original_radius_one.fzn" --radius 1
python3 "$docs/run_experiment.py" "$trial/original_radius_one.fzn" "$trial/original-window-replay" \
  --workers 3 --seconds 95 --parameters='extra_subsolvers:"max_lp"'
python3 "$docs/tower_fzn_window.py" "$original" "$incumbent" "$trial/original_improving_outside_one.fzn" \
  --radius 1 --exclude-with "$trial/original-window-replay/result.json"
python3 "$docs/run_experiment.py" "$trial/original_improving_outside_one.fzn" "$trial/outside-one-replay" \
  --workers 6 --seconds 365 \
  --parameters='num_full_subsolvers:4 subsolvers:"core" subsolvers:"core_default_lp" subsolvers:"default_lp" subsolvers:"max_lp"'
python3 "$docs/tower_fzn_window.py" "$original" "$incumbent" "$trial/original_free_overloaded.fzn" \
  --radius 1 --unrestricted 2 13 28 38 45 50
python3 "$docs/tower_fzn_window.py" "$original" "$incumbent" "$trial/original_free_thirteen.fzn" \
  --radius 1 --unrestricted 2 9 13 14 21 24 28 38 42 45 46 48 50
for name in overloaded thirteen; do
  python3 "$docs/run_experiment.py" "$trial/original_free_$name.fzn" "$trial/free-$name-replay" \
    --workers 3 --seconds 80 --parameters='extra_subsolvers:"max_lp"'
done
python3 "$docs/tower_fzn_window.py" "$original" "$incumbent" "$trial/original_excluding_thirteen.fzn" \
  --radius 1 --unrestricted 2 9 13 14 21 24 28 38 42 45 46 48 50 \
  --exclude-with "$trial/free-thirteen-replay/result.json"
python3 - "$trial/original_excluding_thirteen.fzn" "$trial/original_excluding_thirteen_through_219.fzn" <<'PY'
from pathlib import Path
import re, sys
model = Path(sys.argv[1]).read_text()
rewritten, count = re.subn(r'^var 214\.\.300(: objective\b)', r'var 214..219\1', model, flags=re.M)
assert count == 1
Path(sys.argv[2]).write_text(rewritten)
PY
python3 "$docs/run_experiment.py" "$trial/original_excluding_thirteen_through_219.fzn" \
  "$trial/outside-thirteen-replay" --workers 6 --seconds 125 \
  --parameters='num_full_subsolvers:4 subsolvers:"core" subsolvers:"core_default_lp" subsolvers:"default_lp" subsolvers:"max_lp"'
python3 "$docs/tower_event_model.py" "$data" "$trial/tower_free_20.mzn" --hint-log "$incumbent" \
  --radius 1 --unrestricted 2 3 4 7 9 13 14 16 21 24 25 28 31 38 42 45 46 48 49 50 --above 212
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/tower_free_20.fzn" "$trial/tower_free_20.mzn"
python3 "$docs/run_experiment.py" "$trial/tower_free_20.fzn" "$trial/free-20-replay" \
  --workers 3 --seconds 95 --parameters='extra_subsolvers:"max_lp" repair_hint:true hint_conflict_limit:10000'
python3 "$docs/tower_fzn_window.py" "$original" "$incumbent" "$trial/original_free_20.fzn" --radius 1 \
  --unrestricted 2 3 4 7 9 13 14 16 21 24 25 28 31 38 42 45 46 48 49 50
python3 "$docs/run_experiment.py" "$trial/original_free_20.fzn" "$trial/original-free-20-replay" \
  --workers 3 --seconds 95 --parameters='extra_subsolvers:"max_lp"'
```

### 强信号阈值与超载分支

令 `G[t,p]` 表示基站 `t` 的功率至少为 `p`。若手机 `h`
连接到 `t`，当 `t` 的功率不超过 `p` 时，任一竞争基站 `q`
的功率都不能超过一个由信号比较决定的阈值 `b`。这条条件可以写成
三个文字的子句：

```text
not connect[h,t] OR G[t,p+1] OR not G[q,b+1]
```

竞争基站编号较小时，比较必须严格大于其信号。每对基站的阈值随
主基站功率单调变化，相邻功率给出相同阈值时只需保留较高功率对应的
子句。逐一穷举了 1352 种不同衰减系数、覆盖门槛和并列规则组合下的
全部功率对，子句与直接比较完全一致。

完整原生模型要求每部手机恰选一个满足最强信号和覆盖门槛的基站。
每座基站的负载是所有连接手机需求之和，超过容量时该站的全部手机
均不计分。固定参考功率后，1 个 worker 用 2.089 秒重得 213。
共享版将多个连接共用的同一对基站的相同阈值比较提出来，只建一次。

| 允许得分 214–219 的模型 | 变量数 | 约束数 | CP-SAT 上界 | 墙钟秒 |
| --- | ---: | ---: | ---: | ---: |
| 原 FlatZinc | — | — | 219 | 390.589 |
| 完整阈值 | 6862 | 208998 | **217** | 391.460 |
| 共享 5943 组比较的完整阈值 | 12805 | 100026 | 218 | 240.662 |

表中原生变量和约束数在预处理之前统计。三次均用 6 个 worker，
返回 `UNKNOWN`，未找到得分超过 213 的排布。完整阈值模型的
`bool_core` 先后排除了 219 和 218，最终响应中的上界也是 217。
由于原可行排布在该模型中有相同得分，原问题全局上界缩到 **217**。

另一个松弛只给计分手机分配最强基站，暂时漏计同站未计分手机的需求。
对已经超载的候选基站，取一组需求超过容量的手机，从最强信号比较
推出让这些手机必然连接到该站的功率条件。只要这些条件同时成立，
该基站就不能计分。每条子句都重新核对手机需求和所有竞争基站阈值。
若最强基站的信号达不到原覆盖门槛，也可用相同的比较条件排除该组合。

| 松弛加入的子句数 | CP-SAT 松弛目标 | 按原模型回算 | 生成的新子句数 | 墙钟秒 |
| ---: | ---: | --- | ---: | ---: |
| 0 | 219 | 75 | 27 | 6.358 |
| 27 | 219 | 12 部手机不满足覆盖门槛 | 40 | 8.033 |
| 67 | 219 | 65 | 25 | 15.276 |
| 92 | 219 | 11 部手机不满足覆盖门槛 | 39 | 8.086 |

四轮的松弛目标均碰到输入上界 219，产生的 131 条子句未闭合该松弛。
将第一轮功率固定回原始 FlatZinc，CP-SAT 用 1.426 秒复验为 75。

继续在原 FlatZinc 上按超载状态分支，所有功率仍可在原域自由取值。
参考排布中的超载基站为 2、13、28、38、45、50。固定同一组超载
标记时，6 个 worker 用 23.172 秒排除所有得分 214 至 219 的排布。
只允许这六座中恰好一座恢复、其余基站保持状态时，3 个 worker 用
34.007 秒返回 `INFEASIBLE`。这些限制针对的是负载状态，因此
即使某组功率与参考排布相距很远，也包括在相应证明里。
只新增一座超载基站且原六座维持超载的分支，3 个 worker 用
200.844 秒返回 `UNKNOWN`，保留输入上界 219。记恢复数为
`R`、新增超载数为 `N`，两个已关分支合起来给出
`R + 2N >= 2`。生成端点模型时，从原 FlatZinc 重建两个分支并逐字节
核对输入，检查两份 CP-SAT 不可行日志后才加入该约束。

以下命令使用上面已核验的参考功率与全局上界 219。各求解命令
按顺序运行即可复现，两个长跑对照均使用相同的 worker 组合与随机种子。

```sh
docs=ortools/sat/docs/hard_instances
data="$challenge/2025/tower/tower_500_500_50_300-05.dzn"
source=datasets/selected-cp-sat-hard/fzn/tower_500_500_50_300-05.fzn
trial=build/hard-instance-analysis/tower-capacity-replay
ref="$docs/tower_incumbent_213.dzn"
profile='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"core" subsolvers:"quick_restart" subsolvers:"objective_lb_search_max_lp" random_seed:2'
mkdir -p "$trial"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/control.fzn" --original "$source"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/exact.pbtxt" --exact
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/shared.pbtxt" --exact --shared
for model in control.fzn exact.pbtxt shared.pbtxt; do
  limit=395
  if [ "$model" = shared.pbtxt ]; then limit=245; fi
  python3 "$docs/run_experiment.py" "$trial/$model" "$trial/${model%.*}-run" \
    --workers 6 --seconds "$limit" --parameters="$profile"
done
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/fixed.pbtxt" \
  --exact --lower 213 --upper 213 --reference "$ref"
python3 "$docs/run_experiment.py" "$trial/fixed.pbtxt" "$trial/fixed-run" \
  --workers 1 --seconds 35 --parameters='fix_variables_to_their_hinted_value:true'
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/mask.fzn" --original "$source" --mask "$ref"
python3 "$docs/run_experiment.py" "$trial/mask.fzn" "$trial/mask-run" \
  --workers 6 --seconds 195 --parameters="$profile"
branch_profile='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:2'
for branch in recovery new; do
  recover=0
  newly_overloaded=0
  if [ "$branch" = recovery ]; then recover=1; else newly_overloaded=1; fi
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/mask-$branch.fzn" \
    --original "$source" --mask "$ref" --mask-changes "$recover" "$newly_overloaded"
  python3 "$docs/run_experiment.py" "$trial/mask-$branch.fzn" "$trial/mask-$branch-run" \
    --workers 3 --seconds 205 --parameters="$branch_profile"
done
```

用 CP-SAT 的松弛解生成容量和覆盖子句，再把这些子句加回下一次求解。

```sh
relax_profile='extra_subsolvers:"max_lp" random_seed:2'
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/relaxed.pbtxt" --lower 210
python3 "$docs/run_experiment.py" "$trial/relaxed.pbtxt" "$trial/relaxed-run" \
  --workers 6 --seconds 75 --parameters="$relax_profile"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/cuts-0.json" \
  --refine "$trial/relaxed-run/result.json"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/fixed-75.fzn" \
  --original "$source" --lower 0 --upper 300 --reference "$trial/cuts-0.dzn"
python3 "$docs/run_experiment.py" "$trial/fixed-75.fzn" "$trial/original-75-run" \
  --workers 1 --seconds 25
for iteration in 1 2 3; do
  previous="$trial/cuts-$((iteration - 1)).json"
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/relaxed-$iteration.pbtxt" \
    --lower 210 --cuts "$previous"
  python3 "$docs/run_experiment.py" "$trial/relaxed-$iteration.pbtxt" "$trial/relaxed-$iteration-run" \
    --workers 6 --seconds 40 --parameters="$relax_profile"
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/cuts-$iteration.json" \
    --refine "$trial/relaxed-$iteration-run/result.json" --cuts "$previous"
done
```

将完整阈值模型已得上界 217 带入后续搜索。第一组直接以计分文字之和
作为目标，仍检查 214 至 217。第二组在原始 FlatZinc 上单查得分
217，使用上述两个超载分支的证据排除已证明不可行的区域。
两组各用 6 个 worker，分别在 280.808 和 170.778 秒返回
`UNKNOWN`，上界均为 217。

最终已回验可行值为 **213**，全局上界为 **217**。本轮 14 次
CP-SAT 求解的进程墙钟时间之和为 1773.588 秒，并行最多 12 个
worker。原始日志和结果位于
`build/hard-instance-analysis/tower-capacity-cuts`。

```sh
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/direct.pbtxt" \
  --exact --direct --lower 214 --upper 217
python3 "$docs/run_experiment.py" "$trial/direct.pbtxt" "$trial/direct-run" \
  --workers 6 --seconds 285 --parameters="$profile"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/endpoint.fzn" \
  --original "$source" --lower 217 --upper 217 --mask "$ref" \
  --outside-mask-proofs "$trial/mask-run/result.json" "$trial/mask-recovery-run/result.json"
python3 "$docs/run_experiment.py" "$trial/endpoint.fzn" "$trial/endpoint-run" \
  --workers 6 --seconds 175 --parameters="$profile"
```

### 分开计分负载与超载负载

设 `A[h,t]` 为手机连接到基站的布尔量，`S[h,t]` 为通过该站计分
的布尔量，`G[t]` 表示该站未超载。保留原有的
`S[h,t] = A[h,t] and G[t]`，并把容量判定写成两条无条件整数行：

```text
sum_h demand[h] * S[h,t]                 <= capacity[t] * G[t]
sum_h demand[h] * (A[h,t] - S[h,t])      >= (capacity[t]+1) * (1-G[t])
```

在整数解上，每部连接的手机恰好计入一侧。当 `G[t] = 1` 时，
第一条限制全站负载。当 `G[t] = 0` 时，第二条要求全站负载至少
为容量加一。另一项改写将同一手机的全部计分选择合并为单个布尔量，
把 3180 个按连接计分的目标项合为 300 个按手机计分的目标项。
固定参考功率的 CP-SAT 对照用 1 个 worker、0.513 秒重得 213。
同一初始功率和 6-worker 组合下，两种目标写法分别在 450.835
和 450.803 秒返回 `FEASIBLE`。两份功率经独立回算均为 213，
上界都为 217。两份功率分别改动了参考排布中的 7 座和 11 座基站，
计分手机集合与参考排布相同。
把两份功率固定回原始 FlatZinc，单 worker 分别用 0.508 和
0.510 秒复验为 213。

扫描每座基站的 10 个功率档。固定主基站最低功率，把所有竞争基站
放到最高档，可以求出必然连接的手机。有些手机只需再限制一座竞争
基站的最高功率，即可推出必然连接。用最坏的竞争功率核验这些条件
后，可加入必然连接和最低覆盖子句。若由同一组功率条件推出的手机
需求总和超过容量，就直接推出主基站不能计分。此次生成 1370 条
必然连接、13 条覆盖、102 条超载子句。例如 2 号基站达到
第 2 档时，即使其它基站全部开到第 10 档，也有 8 部手机必然
连接到它，需求合计 526。第 1 档的有效功率为零，因此 2 号
基站本身没有可计分的功率档。
逐条在主基站取最低功率、竞争基站取允许的最高功率时核算了
1485 条新增子句。加上这些子句后，固定参考功率用 0.460 秒再次
回验得分 213。

最后按原来 213 部计分手机中有多少部掉出计分集合分支。各基站仍
可取完整功率域，保留计分的手机也可换到其它基站。

| 原计分手机掉分数 | CP-SAT 状态 | 上界 | 墙钟秒 |
| --- | --- | ---: | ---: |
| 0 | `INFEASIBLE` | — | 3.942 |
| 1–2 | `INFEASIBLE` | — | 5.819 |
| 3–6 | `INFEASIBLE` | — | 17.935 |
| 7–12 | `UNKNOWN` | 217 | 114.403 |
| 13–20 | `UNKNOWN` | 217 | 100.715 |

表中均用 3 个 worker 检查得分 214 至 217。已有全局上界排除
218 或更高，因此严格改进至少要让原计分集合中的 **7 部**手机掉分，
同时让原不计分集合中的 **8 部**手机得分。生成补集时核对三份
CP-SAT 响应，并确认三个输入与整模逐行一致，差异只在保留计分
手机数的约束。三个区间连续覆盖 0–6，补集保留所有剩余改进方案。

含必然连接子句的整模在 405.883 秒返回 `FEASIBLE`，得分
213、上界 217。补集在 237.660 秒返回 `UNKNOWN`，上界仍为 217。
两次各使用 6 个 worker。全局区间保持 **[213, 217]**。
本轮 13 次 CP-SAT 运行累计墙钟 1789.986 秒，并行最多
12 个 worker。日志位于 `build/hard-instance-analysis/tower-load-bounds`。

```sh
docs=ortools/sat/docs/hard_instances
data="$challenge/2025/tower/tower_500_500_50_300-05.dzn"
ref="$docs/tower_incumbent_213.dzn"
trial=build/hard-instance-analysis/tower-load-replay
profile='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"lb_tree_search" random_seed:2'
branch='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:2'
mkdir -p "$trial"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/load.pbtxt" \
  --exact --balanced-load --direct --lower 213 --upper 217 --reference "$ref"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/handset.pbtxt" \
  --exact --balanced-load --handset-score --direct --lower 213 --upper 217 --reference "$ref"
for name in load handset; do
  python3 "$docs/run_experiment.py" "$trial/$name.pbtxt" "$trial/$name-run" \
    --workers 6 --seconds 455 --parameters="$profile" &
done
wait
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/forced.pbtxt" \
  --exact --balanced-load --handset-score --direct --forced-winners --lower 213 --upper 217 --reference "$ref"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/no-loss.pbtxt" \
  --exact --balanced-load --handset-score --direct --forced-winners --lower 214 --upper 217 \
  --reference "$ref" --lost-reference 0 0
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/one-two-loss.pbtxt" \
  --exact --balanced-load --handset-score --direct --forced-winners --lower 214 --upper 217 \
  --reference "$ref" --lost-reference 1 2
python3 "$docs/run_experiment.py" "$trial/forced.pbtxt" "$trial/forced-run" \
  --workers 6 --seconds 410 --parameters="$profile" &
for name in no-loss one-two-loss; do
  python3 "$docs/run_experiment.py" "$trial/$name.pbtxt" "$trial/$name-run" \
    --workers 3 --seconds 165 --parameters="$branch" &
done
wait
```

```sh
for entry in 3:6:118 7:12:118 13:20:105; do
  first="${entry%%:*}"
  rest="${entry#*:}"
  last="${rest%%:*}"
  limit="${rest#*:}"
  name="loss-$first-$last"
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name.pbtxt" \
    --exact --balanced-load --handset-score --direct --forced-winners --lower 214 --upper 217 \
    --reference "$ref" --lost-reference "$first" "$last"
  python3 "$docs/run_experiment.py" "$trial/$name.pbtxt" "$trial/$name-run" \
    --workers 3 --seconds "$limit" --parameters="$branch"
done
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/outside.pbtxt" \
  --exact --balanced-load --handset-score --direct --forced-winners --lower 214 --upper 217 \
  --reference "$ref" --outside-loss-proofs \
  "$trial/no-loss-run/result.json" "$trial/one-two-loss-run/result.json" "$trial/loss-3-6-run/result.json"
python3 "$docs/run_experiment.py" "$trial/outside.pbtxt" "$trial/outside-run" \
  --workers 6 --seconds 242 --parameters="$profile"
```

用整模响应中的功率固定原始 FlatZinc，复验两份不同的 213 分排布。

```sh
source=datasets/selected-cp-sat-hard/fzn/tower_500_500_50_300-05.fzn
for name in load handset; do
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name-power.json" \
    --refine "$trial/$name-run/result.json"
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/original-$name.fzn" \
    --original "$source" --lower 213 --upper 213 --reference "$trial/$name-power.dzn"
  python3 "$docs/run_experiment.py" "$trial/original-$name.fzn" "$trial/original-$name-run" \
    --workers 1 --seconds 5
done
```

### 逐个检查计分集合的变化

记 `L` 为原来计分、现在掉分的手机数，`G` 为原来不计分、现在
计分的手机数。对同一参考排布，任意方案的得分满足
`score = 213 + G - L`。因此，在得分至少 214 的模型上最小化
`L`，CP-SAT 的下界可以直接限制任何改进方案必须更换多少部手机。
固定 `L = k` 后，仅最大化 87 部原不计分手机中的新增计分数。
在原全局上界 217 下，新增数必须落在 `[k+1,k+4]`。两种模型都使用
整数变量记录 `L` 和 `G`，保留原始信号、覆盖和容量约束。

| 固定掉分数 | 新增计分数范围 | CP-SAT 结果 | 进程墙钟秒 |
| ---: | ---: | --- | ---: |
| 7 | 8–11 | `INFEASIBLE` | 17.567 |
| 8 | 9–12 | `INFEASIBLE` | 18.560 |
| 9 | 10–13 | `INFEASIBLE` | 50.588 |
| 10 | 11–14 | `INFEASIBLE` | 72.611 |
| 11 | 12–15 | `UNKNOWN` | 49.258 |
| 12 | 13–16 | `UNKNOWN` | 49.208 |

每个固定掉分分支使用 3 个 worker。合并此前的 0–6 部证明后，
任意严格改进必须有 `L >= 11` 且 `G >= 12`。作为对照，
6 个 worker 在含原 0–6 部排除条件的整模上最小化掉分数，
返回 `UNKNOWN`，只保住下界 7。该试验与掉分 11、12 部的首次
试验的求解器时钟分别为 1151.809、934.084、934.092 秒，外层
记录分别为 266.560、49.258、49.208 秒。三份求解器进程的时钟
均超过配置时限，相关用时单列。

换种子重跑两段后，掉分 11 部的分支用 118.359 秒返回
`INFEASIBLE`。掉分 12 部在 125.456 秒返回 `UNKNOWN`，
新增计分数上界仍为 16。合并已证区间 0–11 后，任意严格改进
必须有 **`L >= 12` 且 `G >= 13`**。

#### 保留连接结果的最低功率

给定各手机的连接方案，若某基站降一档仍覆盖其所有手机，且仍以
最强信号赢得这些手机，其它手机的连接也不会改变，因为该基站的
竞争信号降低了。反复降低可降的功率总会停止。因此，可以要求每座
高于最低档的基站选出一部阻止降档的手机，并保留每种连接方案的
至少一组功率。若所选手机的覆盖或竞争门槛使当前档位已经是其最早
候选档，直接接受这条理由。否则必须有一个竞争基站会在降档后抢走
它。连接、计分、负载和掉分数均保持原义。

参照排布可以从各基站最低档开始，按固定的连接关系同步抬高功率，
直到每部手机重获已指定的连接。该过程从不超过原排布功率。原 213
分排布只需将 3 号和 17 号基站各降低一档，全部 300 部手机的
连接和负载都相同。对三个其他的 213 分排布也独立核对了这一过程，
其中 0、1、4 座基站可降档。每个归一化排布逐站检查降一档都会
改变连接或违反覆盖，完整模型还对归一化的参考功率做了固定回验。

补集生成器先重建未限制功率的整模，并核对原始掉分分段及逐个
掉分数的 CP-SAT 不可行响应。每个新增分支必须连续覆盖下一个
掉分数，输入约束和目标逐行比对。随后用同一个已验证的补集做
功率去重对照。最低功率限制只在这一验证之后加入。

对照使用当时已证的 0–10 部排除条件，两个模型各用 6 个 worker。
最低功率版在 320.654 秒返回 `UNKNOWN`，上界 217。原功率版在
320.927 秒返回 `UNKNOWN`，上界同为 217。去重版预处理后
有 9578 个变量，原功率版有 6606 个。已知最优区间仍是
**[213, 217]**。13 次运行的包装器进程墙钟之和为 1410.711 秒，
从试验目录创建到最后一份结果写入共 1681.338 秒，包含上述时钟
差异期间。并行最多用 12 个 worker。日志位于
`build/hard-instance-analysis/tower-service-change`。

```sh
docs=ortools/sat/docs/hard_instances
data="$challenge/2025/tower/tower_500_500_50_300-05.dzn"
ref="$docs/tower_incumbent_213.dzn"
previous=build/hard-instance-analysis/tower-load-bounds
trial=build/hard-instance-analysis/tower-service-change-replay
full='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"lb_tree_search" random_seed:2'
branch='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core"'
mkdir -p "$trial"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/min-loss.pbtxt" \
  --exact --balanced-load --handset-score --direct --forced-winners --reference "$ref" \
  --lower 214 --upper 217 --objective loss --outside-loss-proofs \
  "$previous/no-loss-run/result.json" "$previous/one-two-loss-run/result.json" \
  "$previous/loss-3-6-run/result.json"
python3 "$docs/run_experiment.py" "$trial/min-loss.pbtxt" "$trial/min-loss-run" \
  --workers 6 --seconds 445 --parameters="$full" &
for pair in 7:8 9:10 11:12; do
  for k in "${pair%:*}" "${pair#*:}"; do
    python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/gain-$k.pbtxt" \
      --exact --balanced-load --handset-score --direct --forced-winners --reference "$ref" \
      --lower 214 --upper 217 --objective gain --lost-reference "$k" "$k"
  done
  first_limit=115
  if [ "$pair" = 7:8 ]; then first_limit=185; fi
  for k in "${pair%:*}" "${pair#*:}"; do
    python3 "$docs/run_experiment.py" "$trial/gain-$k.pbtxt" "$trial/gain-$k-run" \
      --workers 3 --seconds "$first_limit" --parameters="$branch random_seed:2" &
    if [ "$k" = "${pair%:*}" ]; then first_pid=$!; else second_pid=$!; fi
  done
  wait "$first_pid" "$second_pid"
done
for k in 11 12; do
  python3 "$docs/run_experiment.py" "$trial/gain-$k.pbtxt" "$trial/gain-$k-retry-run" \
    --workers 3 --seconds 130 --parameters="$branch random_seed:3" &
done
wait
```

生成证明补集时可按序追加第 11 部的已验证结果。以下对照保留
实测的 0–10 部排除条件。

```sh
for mode in plain-complement canonical; do
  set --
  if [ "$mode" = canonical ]; then set -- --minimal-power; fi
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$mode.pbtxt" \
    --exact --balanced-load --handset-score --direct --forced-winners --reference "$ref" \
    --lower 214 --upper 217 "$@" --outside-loss-proofs \
    "$previous/no-loss-run/result.json" "$previous/one-two-loss-run/result.json" \
    "$previous/loss-3-6-run/result.json" --outside-gain-proofs \
    "$trial/gain-7-run/result.json" "$trial/gain-8-run/result.json" \
    "$trial/gain-9-run/result.json" "$trial/gain-10-run/result.json"
  python3 "$docs/run_experiment.py" "$trial/$mode.pbtxt" "$trial/$mode-run" \
    --workers 6 --seconds 325 --parameters="$full" &
done
wait
```

### 合并超载状态与计分集合证明

在 214–217 分的精确原生模型中，复用原 FlatZinc 的两份超载分支
证明。重建这两个 FlatZinc 并与已求解的输入逐字节比对，再将
`R + 2N >= 2` 写入原生的基站状态变量。这里 `R` 是原超载基站
中恢复的数量，`N` 是原未超载基站中变成超载的数量。44 座原未
超载基站中仍未超载的数量为 `44 - N`，直接在这一布尔和上分支。

在已经排除掉分数 0–11 的模型上，CP-SAT 分别证明 `N = 0`
和 `N = 1` 不可行。它还在固定 `L = 12`、仅加入
`R + 2N >= 2` 的分支中最大化新增计分数，并返回
`INFEASIBLE`。这排除了此前两次运行均未判定的掉分数 12。
由 `score = 213 + G - L` 得到任何严格改进必须满足
**`L >= 13`、`G >= 14`、`N >= 2`**。

将这些条件写回整模时，验证器先重建掉分 12 部的分支，核对超载
约束和新增计分目标。随后按 `N = 0, 1` 重建基站分支。允许
当前模型把掉分下界从 12 收紧到 13，对应原计分手机保留数量的上界
从 201 收紧到 200。验证器逐行核对其余约束和目标，并检查保留数量
的区间包含关系。每份证据同时核对 CP-SAT 命令、输入和不可行响应，
提示值仅用于搜索。

| 运行 | 214–217 分内的搜索范围 | worker | CP-SAT 结果 | 界 | 进程墙钟秒 |
| --- | --- | ---: | --- | --- | ---: |
| `joint-global` | `L >= 12` | 6 | `UNKNOWN` | 得分 ≤ 217 | 441.063 |
| `no-new-overload` | `L >= 12, N = 0` | 3 | `INFEASIBLE` | | 5.064 |
| `gain-12` | `L = 12`，最大化 `G` | 3 | `INFEASIBLE` | | 107.160 |
| `one-new-overload` | `L >= 12, N = 1` | 3 | `INFEASIBLE` | | 126.535 |
| `joint-outside` | `L >= 13, N >= 1` | 6 | `UNKNOWN` | 得分 ≤ 217 | 371.194 |
| `gain-13` | `L = 13`，最大化 `G` | 3 | `UNKNOWN` | `G ≤ 17` | 186.220 |
| `endpoint-217` | 得分 217，`L >= 13, N >= 1` | 3 | `UNKNOWN` | 得分 ≤ 217 | 250.898 |
| `endpoint-217-two-new` | 得分 217，`L >= 13, N >= 2` | 6 | `UNKNOWN` | 得分 ≤ 217 | 85.907 |
| `two-new-overload` | `L >= 13, N = 2` | 3 | `UNKNOWN` | 得分 ≤ 217 | 205.823 |

最优值区间仍为 **[213, 217]**。掉分 13 部与新增两座超载
基站的分支仍待判定。217 分端点的两份输入只在新增超载数下界上
不同，先启动的版本保留 `N >= 1`，第二份使用已验证的 `N >= 2`。
两次采用不同的 worker 配置与时限。9 次运行的进程墙钟累计
1779.864 秒，从试验目录创建到最终结果写入共 842.334 秒，
并行最多 12 个 worker。完整日志和求解器响应位于
`build/hard-instance-analysis/tower-overload-service`。

以下命令使用已有的原 FlatZinc 超载分支报告和前一轮掉分分支报告。
所有求解都由本仓库的 CP-SAT 完成。

```bash
docs=ortools/sat/docs/hard_instances
data="$challenge/2025/tower/tower_500_500_50_300-05.dzn"
fzn=datasets/selected-cp-sat-hard/fzn/tower_500_500_50_300-05.fzn
old=build/hard-instance-analysis/tower-capacity-cuts
previous=build/hard-instance-analysis/tower-load-bounds
recent=build/hard-instance-analysis/tower-service-change
trial=build/hard-instance-analysis/tower-overload-service-replay
full='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"lb_tree_search" random_seed:3'
branch='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:3'
endpoint='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"quick_restart" random_seed:4'
mkdir -p "$trial"

common=(--exact --balanced-load --handset-score --direct --forced-winners
  --reference "$docs/tower_incumbent_213.dzn" --lower 214 --upper 217
  --native-mask-proofs "$fzn" "$old/mask-run/result.json" "$old/mask-recovery-run/result.json")
loss=(--outside-loss-proofs "$previous/no-loss-run/result.json"
  "$previous/one-two-loss-run/result.json" "$previous/loss-3-6-run/result.json")
gain=(--outside-gain-proofs "$recent/gain-7-run/result.json" "$recent/gain-8-run/result.json"
  "$recent/gain-9-run/result.json" "$recent/gain-10-run/result.json"
  "$recent/gain-11-retry-run/result.json")
generate() {
  local name=$1
  shift
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name.pbtxt" "${common[@]}" "$@"
}
solve() {
  python3 "$docs/run_experiment.py" "$trial/$1.pbtxt" "$trial/$1-run" \
    --workers "$2" --seconds "$3" --parameters="$4"
}

generate joint-global "${loss[@]}" "${gain[@]}"
generate no-new-overload "${loss[@]}" "${gain[@]}" --new-overloads 0 0
generate one-new-overload "${loss[@]}" "${gain[@]}" --new-overloads 1 1
generate gain-12 --objective gain --lost-reference 12 12
generate gain-13 --objective gain --lost-reference 13 13

solve joint-global 6 445 "$full" &
global_pid=$!
solve no-new-overload 3 225 "$branch" &
no_new_pid=$!
solve gain-12 3 225 "$branch" &
gain_pid=$!
wait "$no_new_pid" "$gain_pid"
solve one-new-overload 3 215 "$branch"

gain+=("$trial/gain-12-run/result.json")
generate joint-outside "${loss[@]}" "${gain[@]}" \
  --outside-new-overload-proofs "$trial/no-new-overload-run/result.json"
fix_score() {
  python3 - "$1" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
model = (path / "joint-outside.pbtxt").read_text()
line = 'variables { name: "score" domain: [214, 217] }'
assert model.count(line) == 1
(path / "endpoint-217.pbtxt").write_text(
    model.replace(line, 'variables { name: "score" domain: [217, 217] }')
)
PY
}
fix_score "$trial"
solve joint-outside 6 375 "$full" &
outside_pid=$!
wait "$global_pid"
solve endpoint-217 3 255 "$endpoint" &
endpoint_pid=$!
generate two-new-overload "${loss[@]}" "${gain[@]}" --new-overloads 2 2
(
  solve gain-13 3 190 "$branch"
  solve two-new-overload 3 210 "$branch"
) &
second_branch_pid=$!

mkdir -p "$trial/two-new"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/two-new/joint-outside.pbtxt" \
  "${common[@]}" "${loss[@]}" "${gain[@]}" --outside-new-overload-proofs \
  "$trial/no-new-overload-run/result.json" "$trial/one-new-overload-run/result.json"
fix_score "$trial/two-new"
wait "$outside_pid"
python3 "$docs/run_experiment.py" "$trial/two-new/endpoint-217.pbtxt" \
  "$trial/endpoint-217-two-new-run" --workers 6 --seconds 90 --parameters="$full"
wait "$endpoint_pid" "$second_branch_pid"
```

### 合并功率窗口与容量人数界

参考功率记作 `p_ref`。此前原 FlatZinc 已证明，当 13 座基站的
功率放开、其余 37 座限制在 `p_ref ± 1` 时，最优值为 213。
在精确原生模型中，窗口补集是一条析取。对每座仍有限制的基站，
功率低于窗口下限或高于窗口上限的阈值文字各贡献一项。生成器只在
原 FlatZinc 窗口重新生成并与求解输入相符、CP-SAT 最优值和上界
均低于搜索分数下限时加入这条子句。

另外复查了此前放开 20 座基站的事件模型。从同一份数据和参考功率
重建 MiniZinc，再用 MiniZinc 2.9.7 编译。去掉记载编译环境的文件头后，
FlatZinc 与 CP-SAT 的历史输入逐字节相同。该运行用 3 个 worker、
63.252 秒返回 `OPTIMAL`，目标与上界均为 213。事件模型包含所有
满足该窗口且得分高于 212 的原始方案，因此任何超过 213 分的方案，
在其余 **30 座基站** 中至少有一座需要偏离参考功率 2 档或更多。
原生生成器校验编译模型正文、参考功率、半径与放开集合的指纹，
并核对命令及最优响应。由此可在原生模型中排除这个更大的窗口。

计分模型先按先前已证的完整区间核对掉分与超载分支。之后才固定
目标分数，并显式保留 `L` 和 `G` 的域与等式
`score = 213 + G - L`。搜索 217 分时，`L >= 13` 推出
`G >= 17`。固定掉分 13 部、搜索 214–217 分时，新增计分数为
14–17。

容量人数界对每座基站分别处理全体可计分手机和原来未计分的手机。
给定一个功率档，只使用能够在该档位连接到本站的候选手机。按需求
从小到大取前缀，容量可容纳的最长前缀是计分人数上界。这个上界
随功率档单调递增，相邻档上界的增量写成阈值文字的系数。按需求
从大到小取前缀，首个累计需求超容量的位置给出超载基站的连接人数
下界。如果当前功率档的候选总需求仍小于等于容量，本站也一定
未超载。加强模型共加入 231 条人数不等式和 50 条超载功率子句。
逐一穷举核对了 2,400 个窗口赋值和 3,817 个小型基站容量赋值。

最后把窗口扩大到放开 27 座基站。该窗口同时保留完整的 214–217 分
区间，以及已证的 `L >= 13` 和 `N >= 2`。容量人数界只由原始
连接和容量约束推出。因此任何超过 213 分的方案只要落在这一区域，
就会被该模型覆盖。CP-SAT 用 3 个 worker、111.099 秒返回
`INFEASIBLE`，证明任何更高分方案都必须在其余 **23 座基站**
中至少有一座偏离参考功率 2 档或更多。这 23 座的编号是
1、5、6、8、11、12、15、18、20、22、23、26、30、33、34、35、
37、39、40、41、43、44、47。

生成最后一份 217 分模型时，`--outside-native-power-window` 先按
完整的 214–217 分区间重建窗口内模型，逐行核对与不可行响应关联的
求解输入。随后把窗口内的各个限制换成一条窗口外析取，再固定 217 分。

| 运行 | 目标与范围 | worker | CP-SAT 结果 | 上界 | 进程墙钟秒 |
| --- | --- | ---: | --- | ---: | ---: |
| `endpoint-217-window` | 217 分，排除放开 13 座基站的窗口 | 6 | `UNKNOWN` | 217 | 535.489 |
| `loss-13-window` | 214–217 分，掉分恰好 13 部，排除放开 13 座基站的窗口 | 3 | `UNKNOWN` | 217 | 440.691 |
| `inside-20` | 214–217 分，放开 20 座基站的窗口 | 3 | `UNKNOWN` | 217 | 115.435 |
| `inside-27-capacity` | 214–217 分，放开 27 座基站的窗口，加容量人数界 | 3 | `INFEASIBLE` | | 111.099 |
| `endpoint-217-capacity` | 217 分，排除放开 20 座基站的窗口，加容量人数界 | 6 | `UNKNOWN` | 217 | 405.996 |
| `endpoint-217-outside27` | 217 分，排除放开 27 座基站的窗口，加容量人数界 | 6 | `UNKNOWN` | 217 | 171.384 |
| `audit-capacity-213` | 固定原参考功率，用加强模型复验 213 分 | 1 | `OPTIMAL` | 213 | 1.065 |

全局区间仍为 **[213, 217]**，得分 217 和掉分恰好 13 部的分支
仍待判定。七次运行均使用本地 CP-SAT v9.15.0，进程墙钟累计
1781.159 秒，从试验目录建立至最终结果写入共 852.883 秒，并行
最多 12 个 worker。日志和响应位于
`build/hard-instance-analysis/tower-power-score`。

复验解的 50 个功率与原参考排布逐项相同，并按原信号、覆盖和容量
规则独立回算为 213 分。七份输入均按下列命令重建并逐字节核对。
用相同的原生不可行报告请求半径 0 的窗口时，校验器拒绝复用。

以下复跑命令以工作区根目录为当前目录，并使用前几轮已生成的
CP-SAT 报告。`dataset_root` 是本地 MiniZinc、挑战数据与 CP-SAT
MiniZinc 配置所在目录。

```bash
docs=ortools/sat/docs/hard_instances
data="$dataset_root/mzn-challenge/2025/tower/tower_500_500_50_300-05.dzn"
ref="$docs/tower_incumbent_213.dzn"
fzn=datasets/selected-cp-sat-hard/fzn/tower_500_500_50_300-05.fzn
history=build/hard-instance-analysis/tower-thresholds
masks=build/hard-instance-analysis/tower-capacity-cuts
previous=build/hard-instance-analysis/tower-load-bounds
recent=build/hard-instance-analysis/tower-service-change
last=build/hard-instance-analysis/tower-overload-service
trial=build/hard-instance-analysis/tower-power-score-replay
mkdir -p "$trial"
free13=(2 9 13 14 21 24 28 38 42 45 46 48 50)
free20=(2 3 4 7 9 13 14 16 21 24 25 28 31 38 42 45 46 48 49 50)
free27=(2 3 4 7 9 10 13 14 16 17 19 21 24 25 27 28 29 31 32 36 38 42 45 46 48 49 50)

python3 "$docs/tower_event_model.py" "$data" "$trial/tower_free_20.mzn" \
  --hint-log "$ref" --radius 1 --unrestricted "${free20[@]}" --above 212
"$dataset_root/mzn-build/minizinc" \
  --stdlib-dir "$dataset_root/libminizinc/share/minizinc" --solver "$dataset_root/cp-sat.msc" \
  --compile --no-output-ozn --output-fzn-to-file "$trial/tower_free_20.fzn" "$trial/tower_free_20.mzn"

common=(--exact --balanced-load --handset-score --direct --forced-winners --reference "$ref"
  --lower 214 --upper 217 --score-counts --native-mask-proofs "$fzn"
  "$masks/mask-run/result.json" "$masks/mask-recovery-run/result.json"
  --outside-new-overload-proofs "$last/no-new-overload-run/result.json" "$last/one-new-overload-run/result.json")
loss=(--outside-loss-proofs "$previous/no-loss-run/result.json"
  "$previous/one-two-loss-run/result.json" "$previous/loss-3-6-run/result.json")
gain=(--outside-gain-proofs "$recent/gain-7-run/result.json" "$recent/gain-8-run/result.json"
  "$recent/gain-9-run/result.json" "$recent/gain-10-run/result.json"
  "$recent/gain-11-retry-run/result.json" "$last/gain-12-run/result.json")
outside13=(--outside-power-window "$fzn" "$history/original-free-thirteen/result.json"
  --window-unrestricted "${free13[@]}")
outside20=(--outside-power-window "$trial/tower_free_20.fzn" "$history/events-free-20/result.json"
  --window-unrestricted "${free20[@]}")
full='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"lb_tree_search" random_seed:5'
quick='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"quick_restart" random_seed:5'
core='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:5'
generate() {
  local name=$1
  shift
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name.pbtxt" "${common[@]}" "$@"
}
solve() {
  python3 "$docs/run_experiment.py" "$trial/$1.pbtxt" "$trial/$1-run" \
    --workers "$2" --seconds "$3" --parameters="$4"
}

generate endpoint-217-window "${loss[@]}" "${gain[@]}" "${outside13[@]}" --target-score 217
solve endpoint-217-window 6 540 "$full" &
endpoint_pid=$!
generate loss-13-window "${outside13[@]}" --lost-reference 13 13
solve loss-13-window 3 445 "$quick" &
loss_pid=$!
generate inside-20 "${loss[@]}" "${gain[@]}" --inside-power-window --window-unrestricted "${free20[@]}"
solve inside-20 3 120 "$quick"
generate inside-27-capacity "${loss[@]}" "${gain[@]}" --capacity-counts \
  --inside-power-window --window-unrestricted "${free27[@]}"
solve inside-27-capacity 3 275 "$core" &
inside_pid=$!
generate endpoint-217-capacity "${loss[@]}" "${gain[@]}" "${outside20[@]}" \
  --capacity-counts --target-score 217
wait "$loss_pid" "$inside_pid"
solve endpoint-217-capacity 6 410 "$full" &
capacity_pid=$!
mkdir -p "$trial/outside27"
generate outside27/endpoint-217-capacity "${loss[@]}" "${gain[@]}" --capacity-counts --target-score 217 \
  --outside-native-power-window "$trial/inside-27-capacity-run/result.json" \
  --window-unrestricted "${free27[@]}"
wait "$endpoint_pid"
python3 "$docs/run_experiment.py" "$trial/outside27/endpoint-217-capacity.pbtxt" \
  "$trial/endpoint-217-outside27-run" --workers 6 --seconds 175 --parameters="$full"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/audit-capacity-213.pbtxt" \
  --exact --balanced-load --handset-score --direct --forced-winners --reference "$ref" \
  --score-counts --capacity-counts --lower 213 --upper 213
solve audit-capacity-213 1 7 'fix_variables_to_their_hinted_value:true'
wait "$capacity_pid"
```

### 按单座基站偏离方向分支

记 `F` 为那 23 座基站中偏离参考功率至少 2 档的数量。此前
排除了 `F = 0`，本轮在完整的 214–217 分区间上检查 `F = 1`，
保留 `L >= 13` 和 `N >= 2`。原生模型有 42 个可能的偏离方向，
每座基站的上调和下调阈值互斥。因此对所有方向文字施加
`exactly_one`，即可表示恰好一座偏离。分组试验把候选范围之外
的方向文字固定为假。

每个方向对应一个功率盒。偏离基站只能向指定方向越过窗口，其余
22 座在参考功率上下 1 档内，旧窗口原已放开的 27 座保留原域。
要判断手机在这个盒中能否连接到某座基站，可将该站功率取上界，
其余基站取下界，再检查原覆盖门槛、最强信号和并列规则。若这个
赋值都不能连到该站，整个盒中都可以排除这一连接。模型将每个
连接文字蕴含到支持它的偏离方向的析取。三组首轮试验的预处理模型
分别保留 4,712、4,076 和 3,466 个变量。

较小的半组进一步拆为四个三站分支。给定偏离方向，若某部手机只剩
一个候选基站，它的需求就计入该站的必需负载。必需负载已超容量时，
该方向会固定基站超载。所有候选手机的总需求都在容量内时，基站
一定未超载。其余有必需负载的基站先从容量扣除必需需求，再按可选
需求从小到大计入最多能容纳的人数，得到该方向下的计分人数上界。
穷举核对了 32,000 个小型功率赋值和 4,645 个带方向条件的负载赋值。

再定义 `F_all` 为全部 50 座基站中偏离至少 2 档的数量。检查
`F_all = 1` 时，上一轮的 `F >= 1` 保证唯一的偏离者仍在那
23 座里，其余 49 座都必须在参考功率上下 1 档内。这个分支也用
方向及负载筛选，并保留完整的 214–217 分区间。CP-SAT 用
3 个 worker、7.055 秒返回 `INFEASIBLE`。因此任何超过 213 分的方案
都必须满足 **`F_all >= 2`**，其中至少一座来自已知的 23 座。

对 `F_all = 2`，把方向文字的和直接固定为 2，并加入已知 23 座
中至少一座偏离的条件。判断一部手机能否以某个功率档连接给定
基站时，可以数出必须偏离的基站。若该站功率本身越界，计入该站。
若某竞争基站能允许的最高功率低于其窗口下限，就必须让该竞争
基站向下偏离。超过两座，或恰好两座且均在那 23 座之外时，
排除该连接与功率档的组合。对方向计数、指定基站集合与连接筛选，
穷举核对了 23,040 个小型赋值。

217 分另用信号事件编码复查。每部手机按强度和基站编号枚举功率
阈值事件，由第一个成立的事件确定连接。按同一参考解在该模型上
加入 `L >= 13`、`N >= 2`、`F >= 1`，并由 217 分推出
`G >= 17`。发射事件模型时单独检查了两个计分集合、44 座原未
超载基站和 42 个偏离方向，旧窗口的 MiniZinc 输入也可逐字节重建。
MiniZinc 生成 FlatZinc，求解使用本地 CP-SAT。

| 运行 | 偏离基站范围 | worker | CP-SAT 结果 | 得分上界 | 进程墙钟秒 |
| --- | --- | ---: | --- | ---: | ---: |
| `one-far` | 23 座中的一座 | 6 | `UNKNOWN` | 217 | 370.675 |
| `one-far-first` | 1、5、6、8、11、12、15、18、20、22、23 | 3 | `UNKNOWN` | 217 | 240.545 |
| `one-far-second` | 26、30、33、34、35、37、39、40、41、43、44、47 | 3 | `UNKNOWN` | 217 | 240.442 |
| `one-far-small-1` | 26、30、33 | 3 | `UNKNOWN` | 217 | 95.830 |
| `one-far-small-2` | 34、35、37 | 3 | `UNKNOWN` | 217 | 95.752 |
| `one-far-small-3` | 39、40、41 | 3 | `UNKNOWN` | 217 | 95.752 |
| `one-far-small-4` | 43、44、47 | 3 | `UNKNOWN` | 217 | 95.696 |
| `one-far-all50` | 50 座中恰好一座，且在已知 23 座内 | 3 | `INFEASIBLE` | | 7.055 |
| `two-far-all50` | 50 座中恰好两座，至少一座来自已知 23 座 | 3 | `UNKNOWN` | 217 | 35.953 |
| `endpoint-events` | 固定 217 分，信号事件编码，`F >= 1` | 6 | `UNKNOWN` | 217 | 511.651 |

全局最优值区间仍为 **[213, 217]**。尚待判定的区域满足
`F_all >= 2`，其中 `F = 1` 的分支还需要至少一座来自其余
27 座基站的偏离。十次 CP-SAT 运行的进程墙钟累计
1789.351 秒，从试验目录创建到最后一份结果写入共 782.057 秒，
并行最多 12 个 worker。日志位于
`build/hard-instance-analysis/tower-far-branches`。

复跑沿用上一节的本地路径、`free27`、`common`、`loss` 和
`gain`。其中 `common` 使用 214–217 分区间及此前的超载证明。
按下列命令重建的九份原生输入和信号事件 FlatZinc 正文均与求解输入
逐字节一致。

```bash
trial=build/hard-instance-analysis/tower-far-branches-replay
power_trials=build/hard-instance-analysis/tower-power-score
mkdir -p "$trial"
window=(--outside-native-power-window "$power_trials/inside-27-capacity-run/result.json"
  --window-unrestricted "${free27[@]}")
first=(1 5 6 8 11 12 15 18 20 22 23)
second=(26 30 33 34 35 37 39 40 41 43 44 47)
full='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"lb_tree_search" random_seed:6'
branch='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:6'
compact='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"quick_restart_no_lp" random_seed:7'
events='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"default_lp" subsolvers:"no_lp" subsolvers:"quick_restart_no_lp" subsolvers:"core" random_seed:6'
generate() {
  local name=$1
  shift
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name.pbtxt" \
    "${common[@]}" "${loss[@]}" "${gain[@]}" "${window[@]}" \
    --capacity-counts --one-far-tower "$@"
}
solve() {
  python3 "$docs/run_experiment.py" "$trial/$1.pbtxt" "$trial/$1-run" \
    --workers "$2" --seconds "$3" --parameters="$4"
}

generate one-far
solve one-far 6 375 "$full" &
all_pid=$!
generate one-far-first --escape-towers "${first[@]}"
solve one-far-first 3 245 "$branch" &
first_pid=$!
generate one-far-second --escape-towers "${second[@]}"
solve one-far-second 3 245 "$branch" &
second_pid=$!
wait "$first_pid" "$second_pid"

python3 "$docs/tower_event_model.py" "$data" "$trial/endpoint-events.mzn" \
  --hint-log "$ref" --target-score 217 --min-loss 13 --min-new-overloads 2 \
  --outside-radius 1 --min-far-towers 1 --unrestricted "${free27[@]}"
"$dataset_root/mzn-build/minizinc" \
  --stdlib-dir "$dataset_root/libminizinc/share/minizinc" --solver "$dataset_root/cp-sat.msc" \
  --compile --no-output-ozn --output-fzn-to-file "$trial/endpoint-events.fzn" "$trial/endpoint-events.mzn"
python3 "$docs/run_experiment.py" "$trial/endpoint-events.fzn" "$trial/endpoint-events-run" \
  --workers 6 --seconds 515 --parameters="$events" &
events_pid=$!

groups=('26 30 33' '34 35 37' '39 40 41' '43 44 47')
for i in 0 1 2 3; do
  read -ra stations <<< "${groups[$i]}"
  generate "one-far-small-$((i+1))" --far-load-bounds --escape-towers "${stations[@]}"
done
wait "$all_pid"
for i in 1 3; do
  solve "one-far-small-$i" 3 100 "$compact" &
  part_pid=$!
  solve "one-far-small-$((i+1))" 3 100 "$compact"
  wait "$part_pid"
done
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/one-far-all50.pbtxt" \
  "${common[@]}" "${loss[@]}" "${gain[@]}" --capacity-counts \
  --outside-power-window "$fzn" "$history/original-radius-one-proof/result.json" \
  --one-far-tower --far-load-bounds --escape-towers "${first[@]}" "${second[@]}"
solve one-far-all50 3 40 "$compact"
python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/two-far-all50.pbtxt" \
  "${common[@]}" "${loss[@]}" "${gain[@]}" --capacity-counts \
  --outside-power-window "$fzn" "$history/original-radius-one-proof/result.json" \
  --exact-far-towers 2 --require-far-from "${first[@]}" "${second[@]}"
solve two-far-all50 3 40 "$compact"
wait "$events_pid"
```

### 按方向拆分越界计数并复用证明

沿用 `F_all` 表示全部 50 座中偏离参考功率至少 2 档的座数，
`F` 表示已确定的 23 座中偏离的座数。记 `D` 为向下偏离的
座数。固定 `F_all = k` 后，`D = 0, ..., k` 是完整且互斥的
划分。模型保留 214–217 分的完整区间、`L >= 13`、`N >= 2`
和 `F >= 1`。

给定手机、拟连接基站及其功率档后，先由最强信号比较得出各竞争
基站的最高允许功率。若最高允许功率已低于原始功率域，排除这组
连接与功率。若只低于窗口下限，竞争基站必须向下越界。拟连接
基站本身也可能消耗一个上调或下调名额。

然后检查两个方向剩余的名额能否补齐。一座基站只能选择一个
方向，所以两个候选集合各自必须足够大，且并集大小至少等于
两种剩余名额之和。若已确定的偏离者中没有来自指定的 23 座，
依次预留一座符合方向的候选，再检验剩余名额。这个检验只用
集合位运算，避免为每个手机和功率档枚举所有基站组合。相邻的
不可行功率档合并为一条区间子句。穷举核对了 65,536 个候选集合
计数和 14,208 个连接与功率档组合。

此前 35.953 秒未判定的两座分支，用原样输入和新的 CP-SAT
worker 组合重跑后返回 `INFEASIBLE`。新模型按两座越界中的
下调座数拆分，三个分支也全部返回 `INFEASIBLE`。之后直接
检查 `F_all = 3`，用 6 个 worker、178.833 秒证为不可行。
因此任何超过 213 分的方案必须满足 **`F_all >= 4`**，且其中
至少一座仍来自已知的 23 座。

固定 217 分的判定模型通过 `--outside-far-count-proofs` 复用
这段连续的不可行分支。生成器先重建指定 23 座全部在窗口内的模型，
核对 `F >= 1` 的原生证明。再按原来的 214–217 分区间重建
恰好越界 1、2、3 座的模型，逐行核对输入，检查命令和原生不可行响应。
全部通过后才加入 `F_all >= 4`，将得分固定为 217，并用
`--feasibility-only` 去掉目标函数，只检查该得分能否达到。

| 运行 | 检查范围 | worker | CP-SAT 结果 | 进程墙钟秒 |
| --- | --- | ---: | --- | ---: |
| `two-far-control` | `F_all = 2`，原样输入 | 6 | `INFEASIBLE` | 13.463 |
| `two-far-down-0` | `F_all = 2, D = 0` | 3 | `INFEASIBLE` | 3.652 |
| `two-far-down-1` | `F_all = 2, D = 1` | 3 | `INFEASIBLE` | 5.909 |
| `two-far-down-2` | `F_all = 2, D = 2` | 3 | `INFEASIBLE` | 2.909 |
| `far-exact-3` | `F_all = 3` | 6 | `INFEASIBLE` | 178.833 |
| `far-exact-4` | `F_all = 4` | 6 | `UNKNOWN` | 290.452 |
| `endpoint-certified` | 固定 217 分，`F_all >= 4` | 6 | `UNKNOWN` | 441.117 |
| `four-far-down-0` | `F_all = 4, D = 0` | 3 | `INFEASIBLE` | 63.923 |
| `four-far-down-1` | `F_all = 4, D = 1` | 3 | `UNKNOWN` | 145.766 |
| `four-far-down-2` | `F_all = 4, D = 2` | 3 | `UNKNOWN` | 205.674 |
| `four-far-down-3` | `F_all = 4, D = 3` | 3 | `UNKNOWN` | 145.898 |
| `four-far-down-4` | `F_all = 4, D = 4` | 3 | `INFEASIBLE` | 87.760 |
| `directional-complement` | 214–217 分，`F_all >= 4`，排除 `(4, 0)` 和 `(4, 4)` | 6 | `UNKNOWN` | 188.272 |

四座越界的全量模型预处理后有 4,612 个变量。固定 `D = 0, 1, 2, 3, 4`
后分别有 2,269、3,227、3,910、4,271 和 3,682 个。全上调和全下调
均被排除，因此恰好四座越界的更优方案至少有一座上调、至少一座下调。

部分方向已证不可行时，可将每份 `--far-direction-proof k d REPORT`
与 `F_all = k, D = d` 的完整模型比对，再把这对计数加入禁止表。
同一个总数的所有下调计数都通过校验时，可以直接提高全局
`F_all` 下界。这样即使某个总数的全量模型超时，已关闭的方向
仍可用于整模。
最后的原生优化模型保留 214–217 分，将 `(4, 0)` 和 `(4, 4)`
写入禁止表。带符号的计数等式和禁止表在 81 个小型功率方向赋值上逐一核对。
以下命令生成的 12 个新输入均与实际求解输入逐字节一致。证明
校验拒绝了反序的计数报告、只覆盖一个方向的报告、方向标记错误的
报告和 `UNKNOWN` 结果。

最优值区间仍为 **[213, 217]**。恰好四座越界时的三个混合方向
以及 217 分仍待判定。13 次主试验的进程墙钟共 1773.628 秒。
重建模型的检查中，另外触发了两座越界三个方向的短复跑，三次
分别用 5.520、4.024 和 11.733 秒再次返回 `INFEASIBLE`。
这 21.277 秒一并计入预算，最后一组在 188.272 秒正常停止并输出
结果。总计 **1794.905 秒**，并行最多 12 个 worker。主试验目录
创建到最终结果写入共 1121.785 秒，日志位于
`build/hard-instance-analysis/tower-paired-powers`。复跑命令将
最后一组直接设为 188 秒的内部时限。

以下命令沿用上面的 `docs`、`data`、`fzn`、`history`、
`common`、`loss` 和 `gain`，以及对应的 CP-SAT 报告。

```bash
trial=build/hard-instance-analysis/tower-paired-powers-replay
far=build/hard-instance-analysis/tower-far-branches
power_trials=build/hard-instance-analysis/tower-power-score
mkdir -p "$trial"
required=(1 5 6 8 11 12 15 18 20 22 23 26 30 33 34 35 37 39 40 41 43 44 47)
scope=(--outside-power-window "$fzn" "$history/original-radius-one-proof/result.json"
  --require-far-from "${required[@]}")
full='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"lb_tree_search" random_seed:8'
branch='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:8'
direction='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:9'
decide='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"default_lp" subsolvers:"no_lp" subsolvers:"quick_restart_no_lp" random_seed:8'
generate() {
  local name=$1
  shift
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name.pbtxt" \
    "${common[@]}" "${loss[@]}" "${gain[@]}" --capacity-counts "${scope[@]}" "$@"
}
solve() {
  python3 "$docs/run_experiment.py" "$trial/$1.pbtxt" "$trial/$1-run" \
    --workers "$2" --seconds "$3" --parameters="$4"
}

python3 "$docs/run_experiment.py" "$far/two-far-all50.pbtxt" "$trial/two-far-control-run" \
  --workers 6 --seconds 455 --parameters="$full"
for down in 0 2 1; do
  generate "two-far-down-$down" --exact-far-towers 2 --far-down-count "$down"
  solve "two-far-down-$down" 3 265 "$branch"
done

generate far-exact-3 --exact-far-towers 3
solve far-exact-3 6 265 "$full" &
three_pid=$!
generate far-exact-4 --exact-far-towers 4
solve far-exact-4 6 295 "$full" &
four_pid=$!
wait "$three_pid"
proofs=(--outside-far-count-proofs "$far/one-far-all50-run/result.json"
  "$trial/two-far-control-run/result.json" "$trial/far-exact-3-run/result.json"
  --far-required-window-proof "$power_trials/inside-27-capacity-run/result.json")
generate endpoint-certified "${proofs[@]}" --target-score 217 --feasibility-only
solve endpoint-certified 6 445 "$decide" &
endpoint_pid=$!
for down in 0 4 1 3 2; do
  generate "four-far-down-$down" --exact-far-towers 4 --far-down-count "$down"
done

wait "$four_pid"
solve four-far-down-0 3 130 "$direction" &
part_pid=$!
solve four-far-down-4 3 130 "$direction"
wait "$part_pid"
solve four-far-down-1 3 150 "$direction" &
part_pid=$!
solve four-far-down-3 3 150 "$direction"
wait "$part_pid"
solve four-far-down-2 3 210 "$direction"
wait "$endpoint_pid"

complement='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_no_lp" subsolvers:"quick_restart" random_seed:10'
generate directional-complement "${proofs[@]}" \
  --far-direction-proof 4 0 "$trial/four-far-down-0-run/result.json" \
  --far-direction-proof 4 4 "$trial/four-far-down-4-run/result.json"
solve directional-complement 6 193 "$complement"
```

### 按两组基站的越界座数细分

上一轮证明 `F_all >= 4` 且 `F >= 1`。在恰好四座越界时，
`D = 1, 2, 3` 和 `F = 1, 2, 3, 4` 给出 12 个互斥分支。
这里 `F` 仍只数预先证明确实至少要动一座的那 23 座，`D`
数全场向下越界的基站。其余 27 座的越界数为 `F_all - F`。

筛选手机与基站的连接时，先扣除按信号比较已经确定必须越界的基站，
再枚举指定组中剩余下调名额的分配。每一种分配分别在两组内用候选
集合的大小与并集大小检查上调、下调能否同时补齐。两组互不重叠，
所以只要有一种分配通过，两组的可行选择就能合并。没有分配通过
时，排除相应的连接与功率组合。若四座全部来自指定组，直接把
其余 27 座的越界文字固定为假。穷举核对了 307,200 个集合计数和
95,904 个最强连接查询。

固定四座全部来自指定组时，三个混合方向均在 4 秒内返回
`INFEASIBLE`。指定组只有一座越界的三个混合方向也全部关闭。
结合上一轮全上调和全下调的证明，恰好四座越界的更优方案必须在
指定组中有 **两座或三座** 越界，并同时包含上调和下调。

`--far-group-proof TOTAL DOWN GROUP RESULT` 会用完整分数区间
重建每个报告对应的分支。校验通过后三个计数写入禁止表；一个方向
的全部组内计数都排除时，合并为二维禁止项；最小总数下的全部
方向都排除时，提高全局越界下界。

固定目标分数时，已核对的 CP-SAT 上界也可排除分支。校验器要求
重建原优化模型，检查原生命令和响应，并验证响应中的上界严格
小于目标。全场四座越界、只有一座下调时，`F = 2` 的局部上界
是 216，`F = 3` 的局部上界是 215。因此 217 分模型可以整体
排除 `F_all = 4, D = 1`，并在这一总数上要求至少两座下调。

此外，在当前最小总数 `m` 上枚举仍保留的计数对。若某个计数
`X` 在该层至少为 `b`，其全局显然下界为 `a`，则有
`X + (b-a) * F_all >= b + (b-a) * m`。对上调、下调、组内和组外
四个计数及其两项和应用这个规则。仅当两项和的下界强于各项
下界相加时保留该组合。逐一核对了 20,455 个由禁止表保留的计数
赋值。

| 指定组中越界数 `F` | 下调 1 座 | 下调 2 座 | 下调 3 座 |
| ---: | --- | --- | --- |
| 1 | `INFEASIBLE`，78.841 秒 | `INFEASIBLE`，159.147 秒 | `INFEASIBLE`，158.552 秒 |
| 2 | `UNKNOWN`，上界 216，145.920 秒 | `UNKNOWN`，上界 217，145.764 秒 | `UNKNOWN`，上界 217，146.391 秒 |
| 3 | `UNKNOWN`，上界 215，125.534 秒 | `UNKNOWN`，上界 217，125.508 秒 | `UNKNOWN`，上界 217，125.725 秒 |
| 4 | `INFEASIBLE`，3.628 秒 | `INFEASIBLE`，3.305 秒 | `INFEASIBLE`，2.464 秒 |

优先复跑预处理后变量最少的未判定分支 `F = 3, D = 1`。原样
输入换成 6 个 worker 后，用 30.152 秒返回 `INFEASIBLE`。
随后复跑 `F = 2, D = 1`，用 97.911 秒返回 `INFEASIBLE`。
因此对全部 214–217 分，恰好四座越界时只剩
**`F ∈ {2, 3}` 且 `D ∈ {2, 3}`** 的四个分支。
先启动的整模复用的是 12 个分组搜索的六份不可行响应。
固定 217 分的模型随后还复用了两份局部上界。两次复跑的结果
可直接用于整个 214–217 分补集，最后一条生成命令核对了这一范围。

| 整模检查 | worker | CP-SAT 结果 | 进程墙钟秒 |
| --- | ---: | --- | ---: |
| `group-complement`，214–217 分 | 6 | `UNKNOWN`，上界 217 | 279.496 |
| `endpoint-217-group-bounds`，固定 217 分 | 6 | `UNKNOWN` | 153.552 |

最优值区间仍为 **[213, 217]**。16 次 CP-SAT 运行的进程墙钟合计
1781.890 秒，从试验目录创建到最后一次结果写入共 803.953 秒，
并行最多 12 个 worker。日志位于
`build/hard-instance-analysis/tower-mixed-groups`。12 个分组输入
和两份整模输入均由下列命令重建并逐字节核对。固定分数与上界相等时，
校验器拒绝使用该上界排除目标。

以下命令沿用上一节的 `generate`、`solve`、`scope`、`docs`、
`far` 和 `power_trials`。

```bash
trial=build/hard-instance-analysis/tower-mixed-groups-replay
paired=build/hard-instance-analysis/tower-paired-powers
mkdir -p "$trial"
group_profile='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"core" random_seed:11'
retry_profile='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"no_lp" subsolvers:"core" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" random_seed:12'
global_profile='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"default_lp" subsolvers:"quick_restart_no_lp" subsolvers:"lb_tree_search" random_seed:12'
endpoint_profile='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"core_default_lp" subsolvers:"no_lp" subsolvers:"quick_restart_no_lp" random_seed:12'
limits=(0 165 150 130 110)
pids=()
for f in 4 3 2 1; do
  for d in 1 3 2; do
    (
      name="four-g$f-d$d"
      generate "$name" --exact-far-towers 4 --far-down-count "$d" --required-far-count "$f"
      solve "$name" 3 "${limits[$f]}" "$group_profile"
    ) &
    pids+=("$!")
    if [ "${#pids[@]}" -eq 4 ]; then
      wait "${pids[0]}"
      pids=("${pids[@]:1}")
    fi
  done
done
for pid in "${pids[@]}"; do wait "$pid"; done

certificates=(--outside-far-count-proofs "$far/one-far-all50-run/result.json"
  "$paired/two-far-control-run/result.json" "$paired/far-exact-3-run/result.json"
  --far-required-window-proof "$power_trials/inside-27-capacity-run/result.json"
  --far-direction-proof 4 0 "$paired/four-far-down-0-run/result.json"
  --far-direction-proof 4 4 "$paired/four-far-down-4-run/result.json")
for f in 1 4; do
  for d in 1 2 3; do
    certificates+=(--far-group-proof 4 "$d" "$f" "$trial/four-g$f-d$d-run/result.json")
  done
done
generate group-complement "${certificates[@]}"
solve group-complement 6 284 "$global_profile" &
global_pid=$!
python3 "$docs/run_experiment.py" "$trial/four-g3-d1.pbtxt" "$trial/four-g3-d1-retry-run" \
  --workers 6 --seconds 283 --parameters="$retry_profile"
python3 "$docs/run_experiment.py" "$trial/four-g2-d1.pbtxt" "$trial/four-g2-d1-retry-run" \
  --workers 6 --seconds 105 --parameters="$retry_profile"

generate endpoint-217-group-bounds "${certificates[@]}" \
  --far-group-proof 4 1 2 "$trial/four-g2-d1-run/result.json" \
  --far-group-proof 4 1 3 "$trial/four-g3-d1-run/result.json" \
  --target-score 217 --feasibility-only
solve endpoint-217-group-bounds 6 157 "$endpoint_profile"
wait "$global_pid"
generate group-complement-with-downward-proof "${certificates[@]}" \
  --far-group-proof 4 1 2 "$trial/four-g2-d1-retry-run/result.json" \
  --far-group-proof 4 1 3 "$trial/four-g3-d1-retry-run/result.json"
```

### 超过 213 分至少需要五座基站越界

以已回验的 213 分功率向量为参考，偏离至少两档算作越界。上一节把恰好四座越界的情况缩小到四个分支。记 `F` 为指定 23 座中越界的座数，`D` 为全部 50 座中向下越界的座数，本节再记 `Q` 为指定组中向下越界的座数。固定 `F_all = 4` 后，两组中下调、上调的座数分别为 `(Q, F-Q)` 和 `(D-Q, 4-F-D+Q)`。四个数都非负，因此每组只需检查整数 `max(0, D-4+F) <= Q <= min(D,F)`。每个可能的功率向量恰好属于其中一行。

| 指定组越界数 F | 全场下调数 D | 指定组下调数 Q | CP-SAT 结果 | 进程秒 |
| ---: | ---: | ---: | --- | ---: |
| 2 | 2 | 0 | INFEASIBLE | 33.454 |
| 2 | 2 | 1 | INFEASIBLE | 31.410 |
| 2 | 2 | 2 | INFEASIBLE | 2.965 |
| 2 | 3 | 1 | INFEASIBLE | 40.307 |
| 2 | 3 | 2 | INFEASIBLE | 12.644 |
| 3 | 2 | 1 | INFEASIBLE | 23.023 |
| 3 | 2 | 2 | INFEASIBLE | 6.729 |
| 3 | 3 | 2 | INFEASIBLE | 14.305 |
| 3 | 3 | 3 | INFEASIBLE | 3.135 |

`--required-down-count` 把四个计数分别写成整数等式。对于一个候选连接和功率档，先从相应配额中扣除由最强信号比较强制越界的基站，再分别检查两组中剩余的上调、下调名额能否同时满足。四塔小模型中，573,440 个名额分配查询和 430,080 个候选连接查询均与直接枚举一致。

九个模型均在完整的 214–217 分区间求解，各用 4 个 worker，合计 **167.972 进程秒**。逐字节重建九个输入并核对命令、退出码、日志和原生响应后，所有四个父分支均被排除。结合前面已关闭的其余方向、组内座数和越界总数，**超过 213 分必有至少五座基站越界**。若缺少任一可取的 `Q`，生成器保留对应父分支。完整目标区间的补集模型和固定 217 分的判定模型均从原报告重建。

### 两组基站的窗口与五座越界的方向

放开指定的 23 座基站，将其余 27 座限制在参考功率上下各一档，并保留已证的计分、超载条件。该窗口用 4 个 worker、**7.482 秒**证为不可行。因此超过 213 分时，至少有一座越界塔来自其余 27 座。结合先前放开 27 座的不可行证明，任何改进都必须在两组中各有基站越界。这一结论对五座及以上的所有越界总数成立。

进一步按候选手机数选择放开的塔。27 座中，13 号和 46 号的候选手机数最少，分别为 24 和 31。先再放开 13 号，5.334 秒证为不可行；接着两座都放开，6.116 秒仍证为不可行。因此，每个改进方案既要在原指定的 23 座中至少改动一座，也要在**排除这 23 座以及 13、46 号后的 25 座**中至少改动一座，两组互不相交。把六座原超载塔全部加到可自由调整的范围，则暂时无法得出相同结论。

| 检查范围 | worker | CP-SAT 结果 | 进程秒 |
| --- | ---: | --- | ---: |
| 上一节已生成的 214–217 分补集，至少四座越界 | 4 | UNKNOWN，上界 217 | 205.538 |
| 恰好五座越界，所有方向 | 4 | UNKNOWN，上界 217 | 240.629 |
| 恰好五座越界，全部上调 | 4 | INFEASIBLE | 36.150 |
| 恰好五座越界，全部下调 | 4 | UNKNOWN，上界 217 | 140.335 |
| 至少五座越界，固定得分 217 的可行性模型 | 4 | UNKNOWN | 295.452 |
| 放开原来未超载的 44 座，仅约束原超载的 6 座在窗口内 | 4 | UNKNOWN，上界 217 | 55.450 |
| 放开指定 23 座和原超载的 6 座，其余 21 座在窗口内 | 4 | UNKNOWN，上界 217 | 37.526 |

因此，恰好五座越界时，至少有一座下调。固定 217 的一次运行只使用此前完整的四座分支证明。之后生成的 `combined-five.pbtxt` 保留整个 214–217 分区间，同时纳入新的方向和 25 座窗口证明。该合并输入已生成并核对约束，表中没有该输入的求解结果。

### 两个连接能否共用一对基站功率

给定两座基站 `t < u`，枚举两者功率域的笛卡尔积。对每个候选连接 `h → t`，保留本站满足最低功率且其整数信号大于等于 `u` 的组合。对 `j → u` 使用严格大于，以保留原模型的并列规则。两个集合不相交时，两部不同手机的这两项连接无法并存。多个连接的冲突集合相同，就用一个布尔量区分左右两组；同一侧的多个连接可以同时成立。

独立枚举与输出约束逐项比对，共识别 **512,965** 对不同手机的冲突，分布在 **757** 对基站上。选项 `--pair-conflicts` 新增 3,216 个变量和 9,118 条约束。将参考功率固定后，CP-SAT 用 1 个 worker、1.390 秒得到 213 分，解中的 50 个功率、各基站超载状态和逐手机得分均通过回验。

在全场功率自由、输入目标区间为 214–219 的同一优化模型上，用相同的 4 个 worker、随机种子和 295 秒求解器时限进行对照。两次均为 `UNKNOWN`，上界 219。加入冲突后，预处理结束的变量数从 6,606 增至 9,313，开始搜索的时间从 9.86 秒增至 11.87 秒。两次进程时间分别为 295.714 和 295.763 秒。这次对照没有观察到界的改善，后续分支通过独立选项启用这些约束。此前完整阈值模型已给出更紧的全局上界 217。

**全局可行值 213，已证全局上界 217。** 新窗口和计数都只排除了一部分 214–217 分的搜索空间。22 次本地 CP-SAT 运行的进程墙钟累计 **1790.851 秒**，并行峰值 **12 个 worker**。按命令与报告的文件时间对运行区间取并集，有求解进程的墙钟约 845.744 秒。两批运行中间有空档；本轮时间仅计新运行，历史证明和模型生成用时另计。原生命令、模型、日志和响应保存在 `build/hard-instance-analysis/tower-group-directions`。

复跑时沿用上一节的 `generate`、`solve` 和 `certificates`。先按上一节完成旧分支，将 `certificates` 中的报告路径指向该次运行的目录。以下命令逐项列出求解与核验的输入。求解参数中的 145 秒为外层时限，CP-SAT 内部时限为 140 秒。

```bash
mixed="$trial"
trial=build/hard-instance-analysis/tower-group-directions-replay
mkdir -p "$trial"
quota_profile='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"core" subsolvers:"no_lp" random_seed:13'
full_profile='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"core" subsolvers:"quick_restart" random_seed:13'
decision_profile='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"default_lp" subsolvers:"quick_restart_no_lp" random_seed:14'
proof=("${certificates[@]}"
  --far-group-proof 4 1 2 "$mixed/four-g2-d1-retry-run/result.json"
  --far-group-proof 4 1 3 "$mixed/four-g3-d1-retry-run/result.json")
python3 "$docs/run_experiment.py" "$mixed/group-complement-with-downward-proof.pbtxt" \
  "$trial/global-range-run" --workers 4 --seconds 210 --parameters="$full_profile"
for f in 2 3; do
  for d in 2 3; do
    children=()
    for ((q=0; q<=4; q++)); do
      if ((q > d || q > f || 4-f-d+q < 0)); then continue; fi
      name="f$f-d$d-q$q"
      generate "$name" --exact-far-towers 4 --far-down-count "$d" \
        --required-far-count "$f" --required-down-count "$q"
      solve "$name" 4 145 "$quota_profile"
      children+=(--child "$q" "$trial/$name-run/result.json")
      proof+=(--far-quota-proof 4 "$d" "$f" "$q" "$trial/$name-run/result.json")
    done
    python3 "$docs/tower_group_certificates.py" "$data" "$f" "$d" "${children[@]}"
  done
done

generate broad-five-full "${proof[@]}"
generate broad-five "${proof[@]}" --target-score 217 --feasibility-only
solve broad-five 4 300 "$decision_profile"
generate plain-five --exact-far-towers 5
solve plain-five 4 245 "$full_profile"
for d in 0 5; do
  generate "five-d$d" --exact-far-towers 5 --far-down-count "$d"
  solve "five-d$d" 4 145 "$full_profile"
done

window_model() {
  local name=$1
  shift
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name.pbtxt" \
    "${common[@]}" "${loss[@]}" "${gain[@]}" --capacity-counts \
    --inside-power-window --window-unrestricted "$@"
}
bad=(2 13 28 38 45 50)
good=()
for ((t=1; t<=50; t++)); do
  case " ${bad[*]} " in *" $t "*) continue;; esac
  good+=("$t")
done
window_model inside-required-23 "${required[@]}"
solve inside-required-23 4 108 "$full_profile"
window_model inside-good-44 "${good[@]}"
solve inside-good-44 4 60 "$full_profile"
window_model inside-required-and-bad "${required[@]}" "${bad[@]}"
solve inside-required-and-bad 4 42 "$full_profile"

window_model inside-required-plus-13 "${required[@]}" 13
solve inside-required-plus-13 4 18 "$full_profile"
window_model inside-required-plus-13-46 "${required[@]}" 13 46
solve inside-required-plus-13-46 4 13 "$full_profile"
generate combined-five "${proof[@]}" \
  --far-direction-proof 5 0 "$trial/five-d0-run/result.json" \
  --additional-window-proof "$trial/inside-required-plus-13-46-run/result.json" "${required[@]}" 13 46

pair_base=(--upper 219 --exact --balanced-load --handset-score --direct
  --forced-winners --reference "$ref" --capacity-counts)
for name in pair-control pair-global pair-reference; do
  extra=()
  lower=214
  if [[ $name != pair-control ]]; then extra+=(--pair-conflicts); fi
  if [[ $name == pair-reference ]]; then lower=213; fi
  python3 "$docs/tower_capacity_cuts.py" "$data" "$trial/$name.pbtxt" \
    "${pair_base[@]}" --lower "$lower" "${extra[@]}"
  if [[ $name == pair-reference ]]; then
    solve "$name" 1 25 'fix_variables_to_their_hinted_value:true'
  else
    solve "$name" 4 300 "$full_profile"
  fi
done
```

## L15-T48G30L15

- 原模型是 48 时段、30 台机组、15 个负荷的单母线机组组合。发电按
  机组计价，启停有离散费用，缺电按负荷计罚。原 FlatZinc 的历史长跑
  可行值为 26923110。6 个 worker 的 LP 对照在 360.266 秒返回
  `FEASIBLE`，可行值 **23093675**，下界 **21183515**。从输出数组
  回验了每台机组的初始状态、出力、爬坡、启停次数及各时段供需平衡。
  [原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2023/unit-commitment)
- 识别出 12 台可逐时独立分配的零成本机组。它们启停无成本、停机间隔
  为零、启动限额覆盖全部时段，爬坡限额覆盖全部出力变化。首时段保留
  初始状态，其余时段每台的整数出力域是连续的，因此只保留每时段的总
  出力，按容量可还原到各机组。其余 18 台单独建模。
- 用三种布尔量分别代表持续开机、启动和停机。每类转移都给出前后出力
  的上下界及差值的上下界。将对应的不等式按转移布尔量写成线性式，使
  爬坡约束在分数启停状态下也能参与推界。停机时间改为滑窗约束，每个
  时段的开机量与能阻止该时段开机的停机量之和至多为一。各参数一致且
  最多启动一次的机组按启动时段排序，保留一份对称排布。
- 同时段各负载的缺电量只通过总量影响供需约束。保留各负载原缺电上限，
  按单位罚价从低到高分配总缺电量，最小罚金为凸分段线性函数。每个
  不同罚价贡献一条支撑不等式，替代逐负载的 720 个缺电变量。回验时
  按罚价展开缺电量，再按原模型计算总成本。
- 穷举核对了 1,174 个可测试转移状态、512 条开关机序列在五种停机窗口
  下的等价性，以及 125 组缺电罚价函数。`unit_commitment_verify.py`
  可从原模型的 CP-SAT 解生成压缩模型提示与成本截止，也可将改写模型
  的输出还原为原始出力和缺电量并逐项复验。
- 同样用 6 个 worker，改写在 360.728 秒返回 `FEASIBLE`，可行值
  **23003760**、下界 22209679。使用原模型的 23093675 排布热启动后，
  6 个 worker 在 240.438 秒返回 `FEASIBLE`，可行值仍为 23003760，
  下界提高到 **22421823**。还原出的排布通过逐项计算及原 FlatZinc
  的 CP-SAT 固定解回验，后者用 1 个 worker、0.350 秒闭合固定模型
  的界。这三次日志分别在 `hulls`、`hulls-warm` 和 `fixed-original`。
- 以回验过的 23003760 和已证明下界 22421823 为端点重建目标域，
  保留了原问题的全部可能改进。CP-SAT 用 6 个 worker、**317.243 秒**
  返回 `OPTIMAL`，目标等于下界 **23003760**。将此解还原后，原 FlatZinc
  的固定解回验用 1 个 worker、0.400 秒重得相同目标。求解端点、整模证明
  和两次固定解回验合计使用 918.697 秒。保存的
  `unit_commitment_optimal_schedule.json` 包含该区间求解所用的原排布，
  重建的带提示模型与当次试验逐字节一致。日志在 `certified-range`
  和 `certified-original-check`。
- 独立搜索 `[22421823,22700000]`，6 个 worker 在 280.730 秒返回
  `INFEASIBLE`，单独排除了这段目标区间。日志在 `low-range`。
- `unit_commitment_balance_cuts.mzn` 将各台机组的出力上下界代入
  每小时的供需平衡，直接把开机量与缺电量相连。对每个最低出力门槛，
  相应开机量的整数上限为可用负荷除以该门槛后向下取整。得到 48 条
  非平凡计数约束，其中 8 条为至多一台。6 个 worker 的对照在整模
  闭合后主动结束，84.518 秒返回 `FEASIBLE`，目标回验为 23003760、
  下界 22421869。日志在 `balance-range`。

```sh
trial=build/hard-instance-analysis/unit-commitment
docs=ortools/sat/docs/hard_instances
data="$challenge/2023/unit-commitment/L15-T48G30L15.dzn"
original=datasets/selected-cp-sat-hard/fzn/L15-T48G30L15.fzn
sat_params='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart"'
mkdir -p "$trial"
python3 "$docs/run_experiment.py" "$original" "$trial/original-replay" \
  --workers 6 --seconds 365 --parameters="$sat_params"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/unit_hulls.fzn" "$docs/unit_commitment_hulls.mzn" "$data"
python3 "$docs/run_experiment.py" "$trial/unit_hulls.fzn" "$trial/hulls-replay" \
  --workers 6 --seconds 365 --parameters="$sat_params"
python3 "$docs/unit_commitment_verify.py" verify "$data" "$trial/unit_hulls.fzn" "$trial/hulls-replay/result.json"
python3 "$docs/unit_commitment_verify.py" warm "$data" "$trial/unit_hulls.fzn" \
  "$trial/original-replay/result.json" "$original" "$trial/unit_hulls_warm.fzn"
python3 "$docs/run_experiment.py" "$trial/unit_hulls_warm.fzn" "$trial/hulls-warm-replay" \
  --workers 6 --seconds 245 --parameters="$sat_params repair_hint:true hint_conflict_limit:20000"
python3 "$docs/unit_commitment_verify.py" verify "$data" "$trial/unit_hulls_warm.fzn" \
  "$trial/hulls-warm-replay/result.json" --original "$original" --fixed "$trial/unit_hulls_original_fixed.fzn"
python3 "$docs/run_experiment.py" "$trial/unit_hulls_original_fixed.fzn" "$trial/fixed-original-replay" \
  --workers 1 --seconds 90
```

以下命令重放已经核验过端点的目标区间，并能重复检查功率平衡推论。

```sh
for model in hulls balance_cuts; do
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
    --output-fzn-to-file "$trial/unit_$model.fzn" "$docs/unit_commitment_$model.mzn" "$data"
  python3 "$docs/unit_commitment_verify.py" seed "$data" "$trial/unit_$model.fzn" \
    "$docs/unit_commitment_optimal_schedule.json" "$trial/unit_${model}_seed.fzn"
done
python3 - "$trial" <<'PY'
import re, sys
from pathlib import Path
trial = Path(sys.argv[1])
for model, name, upper in [('hulls', 'certified', 23003760), ('hulls', 'low', 22700000),
                            ('balance_cuts', 'balance', 23003760)]:
    source = (trial / f'unit_{model}_seed.fzn').read_text()
    clipped, count = re.subn(r'^var 0\.\.2147483646(: objective\b)',
                             rf'var 22421823..{upper}\1', source, flags=re.M)
    assert count == 1
    (trial / f'{name}_range.fzn').write_text(clipped)
PY
hint_params='repair_hint:true hint_conflict_limit:20000'
python3 "$docs/run_experiment.py" "$trial/certified_range.fzn" "$trial/certified-range-replay" \
  --workers 6 --seconds 485 --parameters="$sat_params $hint_params"
python3 "$docs/unit_commitment_verify.py" verify "$data" "$trial/certified_range.fzn" \
  "$trial/certified-range-replay/result.json" --original "$original" \
  --fixed "$trial/unit_certified_original_fixed.fzn"
python3 "$docs/run_experiment.py" "$trial/unit_certified_original_fixed.fzn" "$trial/certified-check-replay" \
  --workers 1 --seconds 90
python3 "$docs/run_experiment.py" "$trial/low_range.fzn" "$trial/low-range-replay" \
  --workers 6 --seconds 305 \
  --parameters='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"objective_shaving_max_lp" repair_hint:true hint_conflict_limit:20000'
python3 "$docs/run_experiment.py" "$trial/balance_range.fzn" "$trial/balance-range-replay" \
  --workers 6 --seconds 305 --parameters="$sat_params $hint_params"
```

## sp97ar 与 sp98ic

- 两个模型都是带组约束的多重覆盖。`sp97ar` 有 14,101 个布尔列、
  549 条覆盖行和 1,212 个至多选一组，`sp98ic` 分别为 10,894、198 和
  627。每列恰好属于一个组。模型生成器验证了覆盖系数的符号、组系数和
  布尔变量域后才应用以下推论。
- 对覆盖需求 `b`，单列贡献可以截至 `b`。同组中若一个选项更便宜且每行
  贡献至少相同，就可以替换被支配的选项。在这两个原始模型中，已无可截断
  系数或被支配列。`sp97ar` 的组最大贡献推理另行发现两个必选组，并固定
  一个原列为 0。随机生成的 250 个小模型用穷举核对了改写前后的最优值。
- 对任一覆盖行，设组 `g` 的最大贡献为 `m < b`。其余组至少要覆盖
  `b - m`，所以可加入一条只含其余组、系数截至 `b - m` 的覆盖行。
  两例各测试 180 条这类约束。对 `sp97ar` 的原 LP 点检查发现，生成的
  单组候选中没有违反该点的约束。对 `sp98ic` 的原 LP 点筛出了两条，
  违反量约为 0.1601 和 0.0534。这个检查仅用于分析切割约束。
- 原两例的目标系数分别是 0.32 和 0.16 的整数倍。覆盖改写把目标除以
  对应单位，CP-SAT 的目标和界再乘回原单位。目标和解的回验以原 MPS 为准。
  `sp97ar` 的原模型和覆盖改写均用 6 个 worker，分别在 337.614 和
  347.798 秒主动结束并返回 `FEASIBLE`。原模型得到 672442964.48，
  下界 655587593.28。改写得到 673577740.48，下界 655684499.84。
  两份解都通过原 MPS 回验。日志目录为 `grouped-cover` 下的
  `sp97ar-control` 和 `sp97ar-grouped`。
- `sp97ar` 的另一项试验把目标精确拆成常数和非负代价。以分为单位，给
  每条覆盖行选择非负整数价格 `p[r]`，设 `d[j] = c[j] - sum(p[r]*a[r,j])`。
  把组内空选项的净成本记为 0，并记 `q[g]` 为包含它的组最小净成本。
  原成本等于 `sum(p[r]*b[r]) + sum(q[g])` 加各行超额量的带权和、
  各组选项的 `d[j] - q[g]` 之和。每个加项非负。价格取自辅助 LP 后
  量化，恒等式使用原始整数系数逐项构造。
- 以已回验的 672442964.48 作截止值，常数为 65256039016 分，剩余预算
  为 1988257432 分。单个非负项超过预算的选项可删除。这固定了 888 个
  原列，引入 1,469 个空选项和超额量辅助变量。首个试验的 CP-SAT 解保存
  在 `sp97ar_incumbent.csv`，改写时从原 MPS 重新回验，并重构完整提示。
  6 个 worker 用 360.626 秒返回 `FEASIBLE`，投影回原 MPS 后逐行复验
  得到 **662261338.88**。CP-SAT 在余量模型上的下界为 363032754 分，
  加回常数得到 656190717.70。用更低可行值重建模型后，固定的原列
  增至 3,165 个。6 个 worker 在 180.615 秒返回 `FEASIBLE`，仍得到
  662261338.88，下界提高到 **656326667.33**，差距为 5934671.55。
  日志在 `sp97ar-residual` 和 `sp97ar-tighter`。
- `sp98ic` 的原模型和覆盖改写均用 3 个 worker，分别用 300.686 和
  300.678 秒返回 `FEASIBLE`。原模型可行值 453635728.64、下界约
  446564170.14，改写可行值 453311390.24、下界 446506950.56。
  两份解均通过原 MPS 回验。用改写得到的 20 列可行解和相同的代价拆分
  方法，生成剩余预算 903382227 分的模型。常数为 44427756797 分，
  固定 3,950 个原列，引入 713 个辅助变量。参考解保存在
  `sp98ic_incumbent.csv`。6 个 worker 在 180.460 秒返回 `FEASIBLE`，
  原 MPS 回验得到 **450853247.20**。加回常数后的 CP-SAT 下界为
  **447042399.55**，差距为 3810847.65。日志在 `sp98ic-control`、
  `sp98ic-grouped` 和 `sp98ic-residual`。

```sh
trial=build/hard-instance-analysis/grouped-cover
docs=ortools/sat/docs/hard_instances
data=datasets/selected-cp-sat-hard/mps
mkdir -p "$trial"
sat_params='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart"'
for name in sp97ar sp98ic; do
  python3 "$docs/grouped_cover.py" "$data/$name.mps" "$trial/${name}_grouped.mps" --cuts 180
done
python3 "$docs/run_experiment.py" "$data/sp97ar.mps" "$trial/sp97ar-control-replay" \
  --workers 6 --seconds 485 --save-solution --parameters="$sat_params"
python3 "$docs/run_experiment.py" "$trial/sp97ar_grouped.mps" "$trial/sp97ar-grouped-replay" \
  --workers 6 --seconds 485 --save-solution --parameters="$sat_params"
build/bin/solve --solver=glop --num_threads=1 --time_limit=45s --input="$data/sp97ar.mps" \
  --dump_response="$trial/sp97ar-root-lp" --dump_format=json
python3 "$docs/grouped_cover.py" "$data/sp97ar.mps" "$trial/sp97ar_violated.mps" \
  --cuts 180 --lp-values "$trial/sp97ar-root-lp.json"
python3 "$docs/grouped_cover_residual.py" "$data/sp97ar.mps" "$trial/sp97ar-root-lp.json" \
  "$docs/sp97ar_incumbent.csv" "$trial/sp97ar_residual.mps" "$trial/sp97ar_residual.sol"
python3 "$docs/run_experiment.py" "$trial/sp97ar_residual.mps" "$trial/sp97ar-residual-replay" \
  --workers 6 --seconds 365 --save-solution --mps-hint "$trial/sp97ar_residual.sol" \
  --parameters="$sat_params"
awk -F, '$1 ~ /^x[0-9]+$/ {print}' "$trial/sp97ar-residual-replay/solution.csv" > "$trial/sp97ar_projected.csv"
python3 "$docs/grouped_cover.py" "$data/sp97ar.mps" "$trial/sp97ar_projected.csv" --verify-csv
python3 "$docs/grouped_cover.py" "$trial/sp97ar_residual.mps" \
  "$trial/sp97ar-residual-replay/solution.csv" --verify-csv
python3 "$docs/grouped_cover_residual.py" "$data/sp97ar.mps" "$trial/sp97ar-root-lp.json" \
  "$trial/sp97ar_projected.csv" "$trial/sp97ar_tighter.mps" "$trial/sp97ar_tighter.sol"
python3 "$docs/run_experiment.py" "$trial/sp97ar_tighter.mps" "$trial/sp97ar-tighter-replay" \
  --workers 6 --seconds 185 --save-solution --mps-hint "$trial/sp97ar_tighter.sol" --parameters="$sat_params"
sp98_params='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"lb_tree_search"'
python3 "$docs/run_experiment.py" "$data/sp98ic.mps" "$trial/sp98ic-control-replay" \
  --workers 3 --seconds 305 --save-solution --parameters="$sp98_params"
python3 "$docs/run_experiment.py" "$trial/sp98ic_grouped.mps" "$trial/sp98ic-grouped-replay" \
  --workers 3 --seconds 305 --save-solution --parameters="$sp98_params"
build/bin/solve --solver=glop --num_threads=1 --time_limit=45s --input="$data/sp98ic.mps" \
  --dump_response="$trial/sp98ic-root-lp" --dump_format=json
python3 "$docs/grouped_cover.py" "$data/sp98ic.mps" "$trial/sp98ic_lp_selected.mps" \
  --cuts 180 --lp-values "$trial/sp98ic-root-lp.json"
python3 "$docs/grouped_cover_residual.py" "$data/sp98ic.mps" "$trial/sp98ic-root-lp.json" \
  "$docs/sp98ic_incumbent.csv" "$trial/sp98ic_residual.mps" "$trial/sp98ic_residual.sol"
python3 "$docs/run_experiment.py" "$trial/sp98ic_residual.mps" "$trial/sp98ic-residual-replay" \
  --workers 6 --seconds 185 --save-solution --mps-hint "$trial/sp98ic_residual.sol" \
  --parameters="$sat_params"
awk -F, '$1 ~ /^x[0-9]+$/ {print}' "$trial/sp98ic-residual-replay/solution.csv" > "$trial/sp98ic_projected.csv"
python3 "$docs/grouped_cover.py" "$data/sp98ic.mps" "$trial/sp98ic_projected.csv" --verify-csv
python3 "$docs/grouped_cover.py" "$trial/sp98ic_residual.mps" \
  "$trial/sp98ic-residual-replay/solution.csv" --verify-csv
```

## seymour

- 单位成本集合覆盖。117 个单元素行固定了 117 列。剩余 4,827 行中有
  285 个双元素行，它们形成顶点覆盖子图。对 6 个非二分连通分量计算
  精确最小顶点覆盖下界，并找到 20 条奇环覆盖不等式。
  [MIPLIB 条目](https://miplib.zib.de/instance_details_seymour.html)
- 原模型 4 个 worker 用 1795.199 秒得到目标 423、下界 410。OR-Tools
  的 SCIP 入口用 4 个 worker、1796.194 秒得到同值解，下界约 416.745。
  两次均为 `FEASIBLE`。SCIP 日志在 `seymour-scip/seymour.mps.log`。
- 加入顶点覆盖及奇环不等式的 CP-SAT 对照返回 `UNKNOWN`，下界 413。
  包装器记录耗时为 389.633 秒，求解器记录为 1274.03 秒。
  日志在 `seymour-cover/run/cover_cuts.fzn.log`。

### 交替支配消元与原解核验

所有列成本均为 1。若某行的可选列集合包含另一行的全部选项，删去前者。
若一列覆盖的剩余行都能由另一列覆盖，则选取后者的成本不会更高。完全
等价的列按名称打破平局以保留代表。批量删除时沿支配关系最终能找到保留列，
因为每步都严格扩大覆盖集合或在相同集合内减小名称。每轮重新选择单元素行
要求的列，删去已覆盖行，再交替应用上述操作，直至不再变化。

| 轮次 | 累计选入 | 剩余行 | 本轮删除列 |
|---|---:|---:|---:|
| 1 | 117 | 4827 | 288 |
| 2 | 170 | 4367 | 22 |
| 3 | 178 | 4323 | 2 |
| 4 | 178 | 4323 | 0 |

保留 882 个布尔变量，每个剩余行对应一条正文字子句，目标偏移量为 178。
无提示运行 8 个 worker、90.221 秒，CP-SAT 返回 FEASIBLE，目标 423，
下界 414。将 [选中的 423 列](seymour_423.json) 映射回原 MPS，所有
4944 个覆盖行均通过核验。支配消元只保证存在具有所选代表形式的最优解。

另用 CP-SAT 对每个剩余行赋予非负整数权重，要求同一列上的总权重至多
10000。任何覆盖至少支付所有行权重之和除以 10000。对偶试验的可行权重和
为 2258463，加入偏移并向上取整后只给出下界 404。

### 从分数解分离奇数闭走不等式

把变量放大到 0..10000，要求每行总和至少 10000，先用 CP-SAT 找一个
分数引导解。对任意奇数条原覆盖行（允许重复）求和并除以二。变量非负，
所以把各系数向上取整仍是放松，左侧变为整数后右侧也可向上取整。
为选择这些行，在每个覆盖行 R 的两个不同列 u、v 之间建立边，代价为
该行松弛量加上除 u、v 外的列值之和。用奇偶两层图上的最短路寻找奇数
闭走，直接验证取整后的行确实切掉引导解再加入模型。本次共得到 416 条。
分数向量仅用于选择行，所有取整均基于原覆盖系数。

以 423 列方案作提示，8 个 worker 在 120.143 秒得到 **[415, 423]**，
状态 FEASIBLE。加割版本用 4 个 worker 在 95.290 秒得到 [414, 423]。
两次运行配置不同。尚需排除成本 415 至 422 的覆盖或找到更好的方案。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/seymour.mps
t=build/hard-instance-analysis/seymour-replay
mkdir -p "$t"
python3 "$docs/seymour_reduce.py" "$mps" "$t/reduced.pbtxt"
python3 "$docs/run_experiment.py" "$t/reduced.pbtxt" "$t/base" --workers 8 --seconds 95 \
  --parameters='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"core" subsolvers:"reduced_costs" subsolvers:"quick_restart" subsolvers:"lb_tree_search" random_seed:3'
python3 "$docs/seymour_reduce.py" "$mps" "$t/solution.json" --verify "$t/base/result.json"
python3 "$docs/seymour_reduce.py" "$mps" "$t/hinted.pbtxt" --hint "$docs/seymour_423.json"
python3 "$docs/run_experiment.py" "$t/hinted.pbtxt" "$t/tree" --workers 8 --seconds 125 \
  --parameters='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"reduced_costs" subsolvers:"quick_restart" random_seed:7'
python3 "$docs/seymour_cycles.py" "$mps" "$t/frac.pbtxt"
python3 "$docs/run_experiment.py" "$t/frac.pbtxt" "$t/guide" --workers 4 --seconds 16 \
  --parameters='num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"reduced_costs"'
python3 "$docs/seymour_cycles.py" "$mps" "$t/cycle.pbtxt" --response "$t/guide/response.txt" --hint "$docs/seymour_423.json"
python3 "$docs/run_experiment.py" "$t/cycle.pbtxt" "$t/cuts" --workers 4 --seconds 100 \
  --parameters='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" random_seed:7'
```

### 独立分量与最小交换

按列与行之间的关联，在支配消元后得到两个不共享变量的分量。18 列、
16 行的小分量由 CP-SAT 证明最优为 7。另一个分量有 864 列、4307 行，
已知解选了 238 列。目标可加，因此要严格改进 423，只须也必须找到一个
至多选 237 列的大分量覆盖。每个分量独立求解后，将两份选择与 178 列
固定选择取并集，并用原始 4944 行校验。8 个 worker 串行求解两个分量，
合计 354.836 秒。大分量返回 FEASIBLE，目标 238、下界 231。全局下界
为 178 + 7 + 231 = **416**，回验目标为 423，尚需判定 416 至 422。

以大分量已知覆盖 S 为基准，限定新增列数至多为 r。若存在改进，取其中
新增列数最少、在此条件下保留旧列最多的覆盖 T。可以补回旧列直到
|T| = 237，因此至多移除 r+1 列。对每个新增列 v 和每个旧列 u，存在
一条由 v 覆盖、没有被其他 T 中的列覆盖、且不含 u 的行。否则移除 v
并恢复 u 仍为改进解，且新增列数更少，产生矛盾。

为缩小模型，对每行只记录它在 S 中的所有覆盖列组成的集合。上述见证行
的集合必须全部被移除，并且不含 u。用共享布尔量表示某个集合全部被移除
的充分条件，单元素集合直接取该列选择变量的否定。仅当集合大小至多 r+1
时才需要生成它。对每个 v，要求至少一个这样的集合成立，并分别对可能
出现的 u 要求至少一个不含 u 的集合成立。保留原覆盖约束，并允许模型
忽略见证行是否也被其他新增列覆盖，故不可行结论可以传回原交换问题。

在 r=5 时，直接模型用 4 个 worker、55.173 秒返回 UNKNOWN。加入上述
条件后，4 个 worker、14.050 秒返回 INFEASIBLE。另在 300 个九列随机
集合系统的 4 种半径下穷举比较，1200 次判断一致，其中 885 次存在改进。
r=6 用 63.268 秒证明 INFEASIBLE，r=7 用 120.233 秒返回 UNKNOWN。
因此在消元后保留的代表列中，任何严格改进相对给定大分量覆盖都至少要
新增 7 列并撤掉 8 列。此局部证明不直接增加全局下界。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/seymour.mps
t=build/hard-instance-analysis/seymour-components
mkdir -p "$t"
python3 "$docs/seymour_components.py" "$mps" "$docs/seymour_423.json" "$t/parts" --seconds 360
for r in 5 6 7; do
  python3 "$docs/seymour_exchange.py" "$mps" "$docs/seymour_423.json" "$t/local$r.pbtxt" --radius "$r" --minimal
  python3 "$docs/run_experiment.py" "$t/local$r.pbtxt" "$t/run$r" --workers 4 --seconds 125 \
    --parameters='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"no_lp" subsolvers:"quick_restart"'
done
```

### Seymour 新增 7 列的分支证明

已排除新增至多 6 列的改进，因此若新增 7 列可以改进，恢复多撤的
旧列后仍有一个恰好撤 8 列的改进，且满足上述最小性条件。下文的
私有行指在原大分量覆盖 S 内恰好只有一个覆盖列的行。

1. 对单列或列对，合并其私有行，去掉 S 后按候选集合大小和位掩码
   排序，贪心选取互不相交的集合。选出 8 个就说明不能同时撤掉这些
   旧列，得到 2791 条单位或二元子句。贪心漏掉冲突只会减弱剪枝。
2. 将 238 个旧列按私有行数降序、列名字典序升序排列。从零编号，
   分支 (i,n) 固定前 ⌊238i/n⌋ 列保留，要求随后直到 ⌊238(i+1)/n⌋
   之前至少撤掉一列。每个解按第一个撤掉的位置唯一归属。
   n=16 的分支 5 至 15 覆盖位置 74 至 237。前五组拆成 n=238
   的分支 0 至 73，其中 39 个直接证伪，35 个需要进一步搜索。
3. 单列分支强制撤掉列 v。轮流指定 v 的一条私有行为首行，再按
   候选集合大小和列名贪心扩充互不相交的行集。若得到 k 行且其
   候选并集为 U，则 U 内至少新增 k 列，所以 U 外至多新增 7−k 列。
   这条约束仅在 v 确定被撤掉时使用。加入后 35 个分支中 29 个
   在 20 秒求解预算内证伪，余下位置为 7、8、12、15、19、36。

最后 6 个分支在 150 秒求解预算内全部证伪，最慢 50.783 秒。
复核了 11 个块和 74 个单列分支的原生 INFEASIBLE、退出码 20 和
重新生成的模型文件，逐字节一致，238 个位置各覆盖一次。85 个最终
分支墙钟之和 409.563 秒，不含建模和失败尝试，不能当作端到端时间。
并行时最多 12 个求解 worker。因此在消元后的大分量中，任何严格
改进必须至少新增 8 列并撤掉 9 列。全局界仍为 [416,423]。

下列 Bash 命令按分支复现。单列分支统一给足重试预算，实际第一轮只给
18 秒墙钟。脚本预留 5 秒给进程退出。使用新的输出目录，核对每个
最终分支的原生状态，任何 UNKNOWN 都不能计入证明。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/seymour.mps
out=build/hard-instance-analysis/seymour-seven
mkdir -p "$out"
seven_branch() {
  python3 "$docs/seymour_exchange.py" "$mps" "$docs/seymour_423.json" "$out/$1.pbtxt" \
    --radius 7 --minimal --exact --packing --largest-first --branch "$2" "$3" "${@:4}"
}
for i in $(seq 5 15); do
  seven_branch "block$i" "$i" 16
  python3 "$docs/run_experiment.py" "$out/block$i.pbtxt" "$out/block$i" --workers 2 --seconds 40 \
    --parameters='num_full_subsolvers:1 subsolvers:"quick_restart" cp_model_probing_level:1 random_seed:2'
done
for i in $(seq 0 73); do
  case "$i" in
    0|1|2|3|4|6|7|8|9|10|12|13|15|16|18|19|20|23|25|27|28|29|30|33|34|36|39|41|44|45|48|51|57|58|59)
      seven_branch "pin$i" "$i" 238 --pivot
      params='linearization_level:0 cp_model_probing_level:1 random_seed:2' ;;
    *)
      seven_branch "pin$i" "$i" 238
      params='linearization_level:0 cp_model_probing_level:1 search_branching:PORTFOLIO_WITH_QUICK_RESTART_SEARCH' ;;
  esac
  python3 "$docs/run_experiment.py" "$out/pin$i.pbtxt" "$out/pin$i" --workers 1 --seconds 155 --parameters="$params"
done
```

### Seymour 大分量的目标判定与局部覆盖不等式

若全局成本为 416，消元后存在一个成本 231 的大分量解。根据前面的
交换证明，在 626 个非种子列中至少要选 8 个，238 个种子列中最多
保留 223 个。给大分量原模型增加这两条计数限制和总数等于 231 的
约束，8 个 worker 用 415.209 秒返回 UNKNOWN。固定目标下的 231
来自模型本身，不能据此排除 416。

[行组分离脚本](seymour_rank.py) 使用前文放大 10000 倍的分数解，
按列名映射到大分量。取分数和至多 1.2 且没有值为 1 的列的行，
从每个这样的行开始，沿正值列扩展，优先选择新增分数质量最小的行，
每组最多 12 行。这些筛选只影响找哪些不等式。

对行组先禁止分数为零的列，其余列的代价为 1。用未覆盖行的位掩码做
动态规划，每步从第一条未覆盖行中选一列，消去它覆盖的所有行。
若最小代价 k 大于组内不同列的分数和，则逐个恢复被禁止的列 v。
计算用之前已恢复的列和原正值列覆盖所有不含 v 的行的最小代价 c，
令 v 的系数为 k−c。选 v 时其他列至少支付 c，不选时原不等式仍成立。
由归纳得到对任意整数覆盖都有效的加权和下界 k。这个推导与交换半径
无关。最后允许所有列，包括系数为零的列，重新计算最小代价核对 k。

本次生成 152 条不同约束，右端 2、3、4、5、6 分别有 65、43、35、
6、3 条，其中 10 条含大于 1 的系数。固定随机种子的 1400 组小例中，
对生成的 136 条约束枚举所有布尔赋值，核实整数最小值和分数违反量。
分数解可能随并行搜索而变化，复用同一份 response.txt 可固定分离结果。

加割模型 8 个 worker 用 445.678 秒返回 FEASIBLE，区间 [231,238]。
未加割的大分量模型 4 个 worker 用 900.172 秒返回 FEASIBLE，
在第 751.47 秒由 lb_tree_search 把下界推至 232。原生响应的
best_objective_bound 与 inner_objective_lower_bound 均为 232。
两组预算及 worker 配置不同，无法归因于割的优劣。

因此全局下界为 **178 + 7 + 232 = 417**，可排除 416。将返回的
238 列与小分量最优解 7 列、固定的 178 列合并后，回验原始 4944 行
全部覆盖。全局区间 **[417,423]**，仍需判定成本 417 至 422。

以下复用分量实验和分数引导实验的目录。每次运行使用独立输出目录。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/seymour.mps
t=build/hard-instance-analysis/seymour-components
guide=build/hard-instance-analysis/seymour-replay/guide/response.txt
python3 "$docs/seymour_rank_test.py"
python3 "$docs/seymour_rank.py" "$mps" "$docs/seymour_423.json" "$guide" "$t/rank.pbtxt"
python3 "$docs/run_experiment.py" "$t/rank.pbtxt" "$t/rank-run" --workers 8 --seconds 450 \
  --parameters='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"reduced_costs" subsolvers:"quick_restart" random_seed:7'
python3 "$docs/run_experiment.py" "$t/parts/part1.pbtxt" "$t/long-lb" --workers 4 --seconds 905 \
  --parameters='num_full_subsolvers:3 subsolvers:"objective_lb_search_max_lp" subsolvers:"lb_tree_search" subsolvers:"max_lp" random_seed:7'
```

### Seymour 新增 8 列的分支证明

全局实验沿用上面的 4 worker 配置，将墙钟上限改为 1750 秒。
第 1341.93 秒 objective_lb_search_max_lp 将大分量下界提到 232，
1745.685 秒结束时 FEASIBLE，目标 238。全局区间仍为 **[417,423]**。

已排除新增至多 7 列的改进。若新增 8 列可以改进，取保留旧列最多
的解，就得到新增 8 列、撤掉 9 列的最小交换，适用前面的见证行条件。
[批处理脚本](seymour_batch.py) 按私有行数降序、列名字典序升序
排列 238 个旧列，分支 i 保留位置小于 i 的所有列，强制撤掉位置 i。
每个可能的最小交换有唯一的首个撤列位置。基础模型包含 1590 条
由不相交私有行推出的冲突子句。

第一轮使用不相交私有行计数。对于 UNKNOWN 分支，设 P 是当前强制
撤掉的列的私有行集合，先从每行中移除种子列。依次取 Q=P 以及对每个
候选新列 v 取 Q={R∈P | v∉R}，忽略空集。令 U 为 Q 中各行的并集。
用上一节的位掩码动态规划，以单位代价精确计算覆盖 Q 至少要选 k 列。
由于所有能覆盖 Q 的列都在 U 内，U 外最多新增 8−k 列。删去含 v 的
行可能缩小 U 而保持 k 不变。该推导不要求 v 已选或未选。
例如分支 7 的 x1139 有 18 条私有行，贪心不相交计数为 1，精确值为 2。

统一计时复跑使用 8 个并行任务，每个 CP-SAT 进程 1 个 worker。
首轮 225 个 INFEASIBLE，13 个 UNKNOWN，后者为 2、4、7、8、12、13、
15、18、19、27、34、36、51 号。加强后全部 INFEASIBLE，最慢的是
12 号（x550），用时 274.812 秒。包含消元、建模、首轮和重试，总计
**462.405 秒**，仅涵盖半径 8。复核 251 份模型逐字节一致，每个位置
均有原生日志 INFEASIBLE 和退出码 20。故在保留的代表列中，大分量的
任何严格改进至少要新增 **9** 列、撤掉 **10** 列。该结论不提高全局下界。

独立诊断时还将 12 号分为不选和选 x786 两种情况。前者不可行。
后者必须覆盖私有行剩余的 {x478,x524,x525,x555}，分别强制选择其中
一列，四个子问题都不可行。它们允许重叠。统一计时复跑无须这次拆分。

```sh
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/seymour.mps
out=build/hard-instance-analysis/seymour-eight
python3 "$docs/seymour_batch.py" "$mps" "$docs/seymour_423.json" "$out" \
  --radius 8 --jobs 8 --limit 70 --retry 680 --seconds 1780
cat "$out/summary.json"
```

仅当已有所有更小半径的排除证明且 unresolved 为空时，才能认定该层
全部证伪。预算不足时未运行的位置也会保留在 unresolved 中。

### Seymour 六轮加割与全局证明

[多轮分离脚本](seymour_closure.py) 仅处理 864 列、4307 行的大分量。
每轮用 CP-SAT 在 0..10000 的整数网格求一个分数引导解，把前面所有
已生成的加权不等式右端同步放大 10000 倍。然后对原始大分量覆盖行
分别调用上文的奇数闭走分离与局部覆盖提升。每条新不等式必须切掉当轮
引导解，且不能切掉已知 238 列覆盖。局部提升逐条按原行组重新计算
加权最小覆盖值，奇数闭走用整系数求和后向上取整。引导解只决定选哪些
不等式，其目标值不作为整数下界。最终模型保留全部原始大分量覆盖行，
变量仍为布尔量，目标仍为所选列数。

| 轮次 | 引导解目标 | 新增不等式（去重后） | 累计 |
|---:|---:|---:|---:|
| 1 | 219.8468 | 564 | 564 |
| 2 | 225.6161 | 380 | 944 |
| 3 | 227.5575 | 295 | 1239 |
| 4 | 228.1721 | 214 | 1453 |
| 5 | 228.5493 | 140 | 1593 |
| 6 | 228.8278 | 115 | 1708 |

生成用时 85.179 秒，最多 4 个 worker。再用 3 个 worker 求解整数模型。
lb_tree_search 在 86.15、550.99、1248.74 秒分别将下界提高到 232、
233、234。整数求解用时 1595.244 秒，状态 FEASIBLE，目标 238，
best_objective_bound 和 inner_objective_lower_bound 均为 234。
加上生成时间共 1680.423 秒，复用之前的小分量结果。全局下界为
**178 + 7 + 234 = 419**。拼接固定列、两个分量的返回解得到 423 列，
逐行检查原始 4944 行全部覆盖。全局区间 **[419,423]**，尚未证明最优。
对照组使用相同子求解器、线程数、随机种子和未加割的 part1.pbtxt，
墙钟上限 1760 秒，在 1718.99 秒达到 233，1755.281 秒结束时区间
[233,238]。单次并行结果不能用作稳定加速比。

保存了[实际引导向量](seymour_guides.json)，按大分量列名字典序排列。
重放时重新校验向量、计算每条割，不依赖先前求解日志。重放文件与求解
输入逐字节相同，cover.pbtxt 的 SHA-256 为
`3abd53ae9dbbbdbbf914b539292735dbed03c5d76e3e93852119fb6eec002a37`。
去掉 --replay 可重新求引导解，并行运行可能生成不同的割。

### 对严格改进所需新增列数直接求下界

[距离模型](seymour_distance.py) 固定参照集合 S 为大分量的 238 列方案。
对每个成本上限 C 保留原大分量全部覆盖行，增加总列数至多 C，目标改为
最小化 S 外所选列数 d。不依赖先前的逐半径排除结果。若求得下界 L，
任一满足上限的解都至少新增 L 列，至少撤掉 238−C+L 列。此处的目标
是换入列数，不是全局成本。下表取原生响应中的 best_objective_bound，
并核对 inner_objective_lower_bound。运行状态 UNKNOWN 表示未判定
是否存在这样的解，不能单凭距离下界声称成本不可行。

| 全局成本上限 | C | 未加割 d 下界 | 加割 d 下界 | 至少撤掉（取最强界） |
|---:|---:|---:|---:|---:|
| 417 | 232 | 39 | 55 | 已由全局证明排除 |
| 418 | 233 | 32 | 47 | 已由全局证明排除 |
| 419 | 234 | 27 | 33 | 37 |
| 420 | 235 | 24 | 未测 | 27 |
| 421 | 236 | 19 | 未测 | 21 |
| 422 | 237 | 16 | 18 | 19 |

因此在消元保留的代表列中，任何严格改进必须至少新增 18 列并撤掉
19 列。若目标为 419，则至少新增 33 列并撤掉 37 列。试验时限不同，
各列仅记录已得到的界。

下列命令逐个复现独立实验。距离实验不是全局下界证明的前提。
全局实验复用已证明的 178 个固定列与小分量最优值 7。

```bash
docs=ortools/sat/docs/hard_instances
mps=datasets/selected-cp-sat-hard/mps/seymour.mps
t=build/hard-instance-analysis/seymour-six-rounds
python3 "$docs/seymour_closure_test.py"
python3 "$docs/seymour_rank_test.py"
python3 "$docs/seymour_closure.py" "$mps" "$docs/seymour_423.json" "$t" \
  --replay "$docs/seymour_guides.json"
params='num_full_subsolvers:2 subsolvers:"objective_lb_search_max_lp" subsolvers:"lb_tree_search" random_seed:7'
python3 "$docs/run_experiment.py" "$t/cover.pbtxt" "$t/solve" --workers 3 --seconds 1600 --parameters="$params"
distance_trial() {
  python3 "$docs/seymour_distance.py" "$mps" "$docs/seymour_423.json" "$t/$1.pbtxt" \
    --limit "$2" "${@:4}"
  python3 "$docs/run_experiment.py" "$t/$1.pbtxt" "$t/$1" --workers 2 --seconds "$3" --parameters="$params"
}
for c in 232 237; do distance_trial "plain$c" "$c" 365; done
for c in 233 234 235 236; do distance_trial "plain$c" "$c" 240; done
for c in 232 237; do distance_trial "cuts$c" "$c" 700 --closure "$t/cover.pbtxt"; done
distance_trial cuts233 233 510 --closure "$t/cover.pbtxt"
distance_trial cuts234 234 240 --closure "$t/cover.pbtxt"
```

## reblock115 与 reblock420

- 多周期矿区开采调度。布尔变量 `X[i,t]` 表示区块 `i` 截至周期 `t`
  已开采。逐期资源行使用 `X[i,t] - X[i,t-1]` 计算当期开采量。
  每个周期都约束同一组前置关系，两个实例分别有 368 和 5900 条前置弧。
  [reblock115 目录](https://miplib.zib.de/instance_details_reblock115.html)
  [reblock420 目录](https://miplib.zib.de/instance_details_reblock420.html)
- 将每种资源截至 `t` 的约束相加得到容量前缀。前置关系的传递闭包给出
  一个区块完成时必须同时完成的区块集合。若这个集合的资源需求超过
  `t` 的累计容量，则 `X[i,t] = 0`。若两个区块闭包的并集超出累计
  容量，则 `X[i,t] + X[j,t] <= 1`，共享前置区块只计一次。改写从
  `reblock115` 固定 106 个变量、添加 510 条双元覆盖不等式，从
  `reblock420` 固定 1385 个变量、添加 2631 条。两个模型的 18 条容量
  前缀均由原行求和，原目标的系数原样保留。
- `reblock115` 用相同的 4 个 worker 和 `max_lp` 对照，原模型在
  第 120 秒时的目标、下界约为 −36,751,369、−37,444,027。加入闭包
  不等式后，同一时点约为 −36,800,603、−37,078,294。原模型对照在
  212.575 秒主动结束，返回 `FEASIBLE`，下界约 −37,425,597。
- `reblock115` 也用 GLOP 松弛解选出 39 条三元覆盖不等式，逐条用
  整数资源量验证。加入后 GLOP 的目标从约 −37,654,209 提高到
  −37,622,566。CP-SAT 的第 120 秒下界为 −37,079,208，双元覆盖的
  对照在同一时点为 −37,078,294。三元变体在 333.333 秒主动结束，
  `FEASIBLE`，目标约 −36,798,093，下界约 −37,061,451。
- `reblock420` 原模型的 4-worker 默认长跑返回 `FEASIBLE`，目标
  −517792519.4177461、下界约 −590642238。双元覆盖加 `max_lp`
  用 4 个 worker、1595.679 秒返回 `OPTIMAL`，目标
  −517792519.4177461，下界 −517792519.4177476。原约束和目标都保留在
  输出 MPS 中，新增行及变量固定由原约束推出。
- `reblock115` 的双元覆盖长跑用 4 个 worker、1796.197 秒仍为
  `FEASIBLE`，目标 −36800603.23316175、下界 −36988862.54938404。
  CP-SAT 的绝对差距约 188259.32。原模型的默认长跑目标相同，
  下界约 −42827550.16。
- 容量覆盖也可以由三个以上区块的前置闭包并集推出。设 `C` 为一组
  无法在给定周期全部开采的区块。如果加入一个区块 `j` 后，`C` 中任意
  `|C|-1` 个区块都与 `j` 共同超出累计容量，则可在 `C` 的覆盖不等式
  左侧加入 `X[j,t]`。用 LP 点筛选候选，再根据原模型的整数资源需求和
  前置关系确定最晚适用周期。新增 74 条覆盖行，并独立检查了其中的
  267 个禁止子集。用相同的 4 个 worker 和 `max_lp`，第 120 秒时
  的下界约为 −37066815.7，双元覆盖的对照约为 −37078294.4。
  用 595.240 秒得到 `FEASIBLE`，回验原目标为 −36800603.2331617371863，
  CP-SAT 下界为 −37022407.40328456。对照在相近时间的下界约为
  −37029680.9，当时先前 1796.197 秒的 CP-SAT 下界仍较强。
  日志目录为 `reblock-closures/115-cp-sat-lifted`。
- 双元覆盖模型通过 OR-Tools 的 SCIP 入口进行对照，4 个 worker 返回
  `FEASIBLE`，目标 −36446087.82573549、下界 −37065316.93052816。
  配置的时间上限为 600 秒，SCIP 日志记录了约 1117 秒。
- `reblock_schedule.py` 将每个区块恢复为一个持续一周期的可选任务。
  开采时刻取 10 表示整个计划期内不采。通过 `X[i,t] = (start[i] <= t)`
  保留逐期资源行及双元覆盖。两个资源各添加一条原生可选
  `cumulative`。此变体用乘 `10^4` 后向下取整的目标权重，最小化值除以
  `10^4` 给出原目标的下界。可行解使用原始 MPS 系数另行回验。
  4 个 worker、595.246 秒返回 `FEASIBLE`，原始回验的目标为
  −36798093.4795342227653，折算的下界为 −37058674.4533。
- 双元覆盖模型的 HiGHS 日志在 550.1 秒记录了目标约 −36782205.77
  和下界约 −36954230.05。此时 HiGHS 返回限时警告，原来的 OR-Tools
  入口输出 `UNKNOWN_STATUS` 并丢弃了可行解。修复入口后，1 个 worker
  的限时回归试验在 12.47 秒返回 `FEASIBLE`，保留的目标和下界分别为
  −36446087.82573549 和 −37394480.80419914，导出的 1150 个列值都
  通过原 MPS 校验。对应日志在 `reblock-closures/115-highs-limit-replay`。
- 辅助实验用同一双元覆盖模型及已验证的 SCIP 解做热启动。HiGHS 使用
  2 个 worker、绝对和相对 gap 限值 0，600.1 秒返回 `FEASIBLE`。
  完整赋值按原 MPS 回算的目标是 −36793185.4300431262233，
  HiGHS 下界为 −36919255.57536486，仅作辅助对照。日志在
  `reblock-closures/115-highs-budget-replay`。
- 日志目录为 `reblock-closures`，原模型同配置对照在
  `115-maxlp-control`，双元覆盖试验在 `115-run` 和 `420-run`，
  三元覆盖试验在 `115-triples-run`。

```sh
trial=build/hard-instance-analysis/reblock-closures
docs=ortools/sat/docs/hard_instances
mkdir -p "$trial"
python3 "$docs/run_experiment.py" datasets/selected-cp-sat-hard/mps/reblock115.mps \
  "$trial/115-control-replay" --seconds 218 --workers 4 --parameters='extra_subsolvers:"max_lp"'
for model in reblock115 reblock420; do
  python3 "$docs/reblock_closures.py" "datasets/selected-cp-sat-hard/mps/$model.mps" \
    "$trial/${model}_strengthened.mps" --pairs
  python3 "$docs/run_experiment.py" "$trial/${model}_strengthened.mps" \
    "$trial/${model}-replay" --workers 4 --parameters='extra_subsolvers:"max_lp"'
done
build/bin/solve --solver=glop --num_threads=1 --time_limit=20s \
  --input="$trial/reblock115_strengthened.mps" --output_csv="$trial/115_lp.csv"
python3 "$docs/reblock_closures.py" datasets/selected-cp-sat-hard/mps/reblock115.mps \
  "$trial/reblock115_triples.mps" --pairs --lp-values "$trial/115_lp.csv"
python3 "$docs/run_experiment.py" "$trial/reblock115_triples.mps" \
  "$trial/115-triples-replay" --seconds 340 --workers 4 --parameters='extra_subsolvers:"max_lp"'
python3 "$docs/reblock_closures.py" datasets/selected-cp-sat-hard/mps/reblock115.mps \
  "$trial/reblock115_lifted.mps" --pairs --lp-values "$trial/115_lp.csv" --lifted-covers
python3 "$docs/run_experiment.py" "$trial/reblock115_lifted.mps" \
  "$trial/115-lifted-replay" --workers 4 --seconds 600 --save-solution \
  --parameters='extra_subsolvers:"max_lp"'
python3 "$docs/reblock_schedule.py" datasets/selected-cp-sat-hard/mps/reblock115.mps \
  "$trial/115-lifted-replay/solution.csv" --verify-csv
python3 "$docs/reblock_schedule.py" datasets/selected-cp-sat-hard/mps/reblock115.mps \
  "$trial/reblock115_native.mzn" --strengthened "$trial/115_native_strengthened.mps"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/reblock115_native.fzn" "$trial/reblock115_native.mzn"
python3 "$docs/run_experiment.py" "$trial/reblock115_native.fzn" "$trial/115-native-replay" \
  --workers 4 --seconds 600 \
  --parameters='extra_subsolvers:"max_lp" use_overload_checker_in_cumulative:true use_timetable_edge_finding_in_cumulative:true'
python3 "$docs/reblock_schedule.py" datasets/selected-cp-sat-hard/mps/reblock115.mps \
  "$trial/115-native-replay/reblock115_native.fzn.log" --verify
```

以下命令用于复现历史上的辅助后端对照。

```sh
trial=build/hard-instance-analysis/reblock-closures
docs=ortools/sat/docs/hard_instances
build/bin/solve --solver=scip --num_threads=4 --time_limit=600s \
  --input="$trial/reblock115_strengthened.mps" --sol_file="$trial/115-scip.sol"
build/bin/solve --solver=highs --time_limit=600s \
  --params='threads=2,mip_rel_gap=0,mip_abs_gap=0' \
  --input="$trial/reblock115_strengthened.mps" --sol_hint="$trial/115-scip.sol" \
  --output_csv="$trial/115-highs.csv"
python3 "$docs/reblock_schedule.py" datasets/selected-cp-sat-hard/mps/reblock115.mps \
  "$trial/115-highs.csv" --verify-csv
```

### reblock115 的精确目标截止

用已回验的 CP-SAT 排布热启动 74 条提升覆盖不等式的 MPS 模型。
6 个 worker、600.233 秒后返回 `FEASIBLE`。逐行回验原 MPS，目标为
−36800603.2331617371863。CP-SAT 的 MPS 下界提高到 −36935574.63203278，
比此前提高 53287.91735126，剩余差距为 134971.40（约 0.367%）。
该下界来自 MPS 的浮点目标回报。这次用 `max_lp`、
`lb_tree_search`、`objective_lb_search_max_lp` 和 `quick_restart`
组成组合。此前最好下界来自 4 个 worker 的双元覆盖长跑。

原始目标系数保留到 13 位小数。令 `c[b,s]` 为区块 `b` 在周期 `s`
开采时激活的全部原始目标项之和，未开采的成本为零。
将 `10^13 * c[b,s]` 唯一拆成 `10^9 * q[b,s] + r[b,s]`，
其中余数在 `[0, 10^9-1]` 内。相邻开采时刻的系数差乘对应的
`X[b,t]`，求和后保留选中时刻的成本。对所有区块的余数求和并进位，
于是原目标的整数高位等于 `sum(q) + carry`，低位为余数总和减去
`10^9 * carry`。严格改进等价于目标不大于已回验目标减 `10^-13`。
该截止写成高位不超过 `-368006032332`，并在高位取等时令低位
不超过 `382628136`。用 1 个 worker 固定全部开采时刻进行回验，
允许等于当前目标的模型在 0.247 秒返回 `OPTIMAL`，严格改进模型
在 0.185 秒返回 `INFEASIBLE`。

GLOP 只为提升覆盖模型的行提供候选价格。对 `A x <= b` 每行将
价格 `λ` 截在非正区间后，以十进制重算 `c-Aᵀλ` 和 `λᵀb`。
每个区块按准许的开采时刻求调整成本的最小值。将 `λᵀb` 加上这些
最小值得到 −37491212.2460482515463380。任意可行排布的原成本
等于该常量、各区块超出自身最小值的成本与非负的 `λᵀ(Ax-b)`
之和。保留前两项给出对所有可能改进解都有效的预算。逐块残差乘
`10^4` 向下取整，残差和不超过 `6906090128`，额外排除 10 个开采
时刻。生成器会从原模型重建提升覆盖 MPS 并逐字节核对，再回验传入
的可行解。将较早的原生模型整数下界 `-370586744533` 用作精确高位
的下界。逐个原始 MPS 列向下取整的总和不超过逐区块向下取整的总和，
后者又不超过原目标的整数高位。

另一条路径保留 MPS 几何结构和全部提升覆盖行。将每个区块开采时刻
的成本乘 `10^4` 后向下取整，用相邻时刻差重新生成整数目标及截止行
`ROUNDED_COST_LIMIT <= -368006032332`。对每个排布，这个目标
除以 `10^4` 是原目标的下界，误差小于 `115 / 10^4`。每个可行解
仍按原始系数回验。MPS 版本保留线性目标，精确原生版本保留进位和
低位截止，二者均由 CP-SAT 求解。逐块舍入的 MPS 用 6 个 worker、
360.275 秒返回 `FEASIBLE`，回验得到相同原目标。舍入模型的
CP-SAT 下界折回原单位是 −36966794.0202。日志中的目标与约束系数
转换误差均为零，缩放因子为 1。

完整的精确截止模型用 6 个 worker、480.278 秒返回 `UNKNOWN`，
高位下界仍为 `-370586744533`。再限制与当前排布不同的开采时刻数，
用同一个精确截止检查指定范围内是否存在改进。最多更改 4、6、8 个区块
时，6 个 worker 分别在 1.433、9.336、33.368 秒证明 `INFEASIBLE`。
任何更优排布至少要改变 9 个区块的开采时刻。最多更改 12 和 16 个区块
的检查分别在 85.214、80.157 秒返回 `UNKNOWN`，高位下界分别为
`-369218877002` 和 `-369755790572`，仅适用于各自范围。本例的
全局最优性仍待证明。各次限域检查均用 `max_lp`、`no_lp`、
`quick_restart` 和 `objective_lb_search_max_lp`。本轮 CP-SAT
求解累计墙钟为 1790.5 秒，并行最多使用 12 个 worker。

日志和结果位于 `reblock-cost-window`。`lifted-control` 为热启动
对照，`exact-window` 为完整精确截止，`exact-radius*` 为限制改动
区块数的检查，`rounded-lifted` 为逐块舍入 MPS。
早期把高位限制放在析取条件中的精确版本在 139.745 秒主动结束，
返回 `UNKNOWN`，日志在 `exact-priced`。

使用前一节生成的 `reblock115_lifted.mps`、`115_lp.csv` 和
`115-native/result.json`。下面的开采时刻取自
`115-cp-sat-lifted/solution.csv`，可独立恢复同一份热启动排布。
重放历史下界时可读取前一节 `115-native-replay` 的结果。

```sh
docs=ortools/sat/docs/hard_instances
previous=build/hard-instance-analysis/reblock-closures
trial=build/hard-instance-analysis/reblock-cost-window-replay
source=datasets/selected-cp-sat-hard/mps/reblock115.mps
incumbent="$trial/incumbent.csv"
lifted="$previous/reblock115_lifted.mps"
portfolio='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart"'
cumulative='use_overload_checker_in_cumulative:true use_timetable_edge_finding_in_cumulative:true'
mkdir -p "$trial"
PYTHONPATH="$docs" python3 - "$source" "$incumbent" <<'PY'
import csv
from pathlib import Path
import sys

from reblock_closures import read

starts = [
    5, 6, 7, 6, 5, 0, 6, 7, 7, 4, 6, 3, 4, 0, 2, 7, 8, 7, 6, 8,
    7, 6, 4, 7, 6, 4, 0, 7, 4, 0, 0, 2, 2, 0, 1, 9, 9, 6, 9, 9,
    6, 4, 9, 9, 6, 4, 2, 9, 9, 6, 4, 2, 2, 7, 4, 2, 2, 0, 3, 2,
    1, 0, 1, 0, 1, 8, 8, 8, 5, 8, 8, 5, 3, 8, 8, 5, 3, 1, 8, 8,
    5, 3, 1, 1, 3, 1, 1, 0, 1, 1, 0, 6, 7, 3, 7, 5, 3, 7, 5, 3,
    0, 5, 3, 0, 0, 3, 0, 2, 5, 2, 5, 3, 3, 0, 2,
]
_, columns, _ = read(Path(sys.argv[1]))
with open(sys.argv[2], 'w', newline='') as file:
    writer = csv.writer(file)
    for var in columns:
        _, block, period = var.split('_')
        writer.writerow((var, int(starts[int(block)] <= int(period))))
PY
python3 "$docs/reblock_schedule.py" "$source" "$incumbent" --verify-csv
awk -F, 'BEGIN {print "=obj= -36800603.2331617371863"} {sub(/\r$/, ""); print $1,$2}' \
  "$incumbent" > "$trial/incumbent.sol"
python3 "$docs/run_experiment.py" "$lifted" "$trial/lifted-control" \
  --seconds 605 --workers 6 --save-solution --mps-hint "$trial/incumbent.sol" \
  --parameters="$portfolio"
build/bin/solve --solver=glop --num_threads=1 --time_limit=45s --input="$lifted" \
  --dump_response="$trial/115_closure_lp" --dump_format=json
python3 "$docs/reblock_cost_window.py" "$source" "$lifted" "$previous/115_lp.csv" \
  "$incumbent" "$trial/reblock115_exact_window.mzn" \
  --prices "$trial/115_closure_lp.json" --strict
python3 "$docs/reblock_cost_window.py" "$source" "$lifted" "$previous/115_lp.csv" \
  "$incumbent" "$trial/reblock115_rounded.mps" --rounded-mps
lower=$(python3 - "$trial" "$previous" <<'PY'
import json
from pathlib import Path
import sys

trial, previous = map(Path, sys.argv[1:])
result = json.loads((previous / '115-native/result.json').read_text())
assert Path(result['instance']).resolve() == (previous / 'reblock115_native.fzn').resolve()
assert result['status'] == 'FEASIBLE' and result['returncode'] == 0
lower = int(result['bound'])
model = trial / 'reblock115_exact_window.mzn'
solve = 'solve minimize objective;'
model.write_text(model.read_text().replace(solve, f'constraint objective >= {lower};\n{solve}'))
print(lower)
PY
)
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/reblock115_exact_window.fzn" "$trial/reblock115_exact_window.mzn"
PYTHONPATH="$docs" python3 - "$trial" "$lower" "$incumbent" <<'PY'
import csv
from decimal import Decimal
from pathlib import Path
import sys

from doon_objective_ranges import OBJECTIVE_DOMAIN, with_domain
from reblock_closures import read

trial, incumbent = Path(sys.argv[1]), Path(sys.argv[3])
lower = int(sys.argv[2])
upper = -368006032332
flat = (trial / 'reblock115_exact_window.fzn').read_text()
domain = OBJECTIVE_DOMAIN.search(flat)
assert domain and int(domain[1]) <= lower <= upper <= int(domain[2])
(trial / 'reblock115_exact_typed.fzn').write_text(with_domain(flat, domain, lower, upper))
_, columns, _ = read(trial / 'reblock115_rounded.mps', allow_zero_fixing=True)
with incumbent.open() as file:
    assigned = list(csv.reader(file))
objective = sum(int(columns[var]['obj']) for var, value in assigned if Decimal(value))
with (trial / 'rounded_hint.sol').open('w') as hint:
    print(f'=obj= {objective}', file=hint)
    for var, value in assigned:
        print(var, value, file=hint)
PY
python3 "$docs/run_experiment.py" "$trial/reblock115_exact_typed.fzn" "$trial/exact-window" \
  --seconds 485 --workers 6 --parameters="$portfolio $cumulative"
python3 "$docs/run_experiment.py" "$trial/reblock115_rounded.mps" "$trial/rounded-lifted" \
  --seconds 365 --workers 6 --save-solution --mps-hint "$trial/rounded_hint.sol" \
  --parameters="$portfolio"
python3 "$docs/reblock_schedule.py" "$source" "$trial/rounded-lifted/solution.csv" --verify-csv
```

下面的命令继续使用上面的变量，检查开采时刻变动受限时是否存在改进。

```sh
portfolio='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"no_lp" subsolvers:"quick_restart" subsolvers:"objective_lb_search_max_lp"'
for radius in 4 6 8 12 16; do
  base="$trial/reblock115_radius$radius"
  python3 - "$trial/reblock115_exact_window.mzn" "$base.mzn" "$incumbent" "$radius" <<'PY'
import csv
from decimal import Decimal
from pathlib import Path
import sys

model, output, incumbent = map(Path, sys.argv[1:4])
radius = int(sys.argv[4])
starts = [10] * 115
with incumbent.open() as file:
    for var, value in csv.reader(file):
        if Decimal(value):
            _, block, period = var.split('_')
            b = int(block)
            starts[b] = min(starts[b], int(period))
changes = ', '.join(f'bool2int(start[{b}] != {s})' for b, s in enumerate(starts))
solve = 'solve minimize objective;'
output.write_text(model.read_text().replace(solve, f'constraint sum([{changes}]) <= {radius};\n{solve}'))
PY
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
    --output-fzn-to-file "$base.fzn" "$base.mzn"
  PYTHONPATH="$docs" python3 - "$base" "$lower" <<'PY'
from pathlib import Path
import sys

from doon_objective_ranges import OBJECTIVE_DOMAIN, with_domain

base = sys.argv[1]
flat = Path(f'{base}.fzn').read_text()
domain = OBJECTIVE_DOMAIN.search(flat)
lower, upper = int(sys.argv[2]), -368006032332
assert domain and int(domain[1]) <= lower <= upper <= int(domain[2])
Path(f'{base}_typed.fzn').write_text(with_domain(flat, domain, lower, upper))
PY
  case "$radius" in
    4) seconds=135 ;;
    12) seconds=90 ;;
    16) seconds=85 ;;
    *) seconds=55 ;;
  esac
  python3 "$docs/run_experiment.py" "$base"_typed.fzn "$trial/exact-radius$radius" \
    --seconds "$seconds" --workers 6 --parameters="$portfolio $cumulative"
done
```

### reblock115 的开采时刻与前置预算

令 `mine_on[b,t]` 表示区块恰好在 `t` 开采，时刻 10 代表不采。
每个区块恰选一个时刻，`mined[b,t] = mined[b,t-1] + mine_on[b,t]`。
每期资源行可直接用 `mine_on` 的非负系数求负载，仍保留前置关系、
原生 `cumulative` 和闭包覆盖。这个改写和原来的累计布尔量
可以互相还原。

原始系数表明，110 个区块的成本随开采时刻严格上升，5 个严格下降。
对前一组，任何更早的目标时刻要么已不早于其开采时刻，要么至少有一个
前置区块赶不上，要么加入该区块后会超出目标时刻的某项容量。
后一组对更晚的时刻检查后继区块，推迟到时刻 10 无需消耗容量。
任意全局最优排布都满足这些析取条件，因为一项可行的单区块移动
就能严格降低原目标。限制改动区块数时，还检查移动是否超出该范围，
因此范围内的最优排布也保留。当前排布有 467 个降低成本的单区块
移动候选，其中 355 个被前置关系阻挡、112 个被容量阻挡。
两种约束的析取式与小模型的 2,953 个可行排布逐项枚举结果一致。

在上节的定价预算里恢复前置行的非负松弛项。对于
`mined[b,t] <= mined[p,t]`，松弛为
`mined[p,t] - mined[b,t]`，其整数权重为该行非负价格乘
`10^4` 后向下取整。权重超过预算时，松弛必须为零。其余松弛
与各区块整数残差一起受上节的预算 `6906090128` 限制。
条件化区块的候选开采时刻 `s` 后，用传递前置关系将所有祖先限制
在 `s` 及以前、所有后继限制在 `s` 及以后。逐块累加剩余时刻中
最小的残差，再加上由这些时刻域强制为 1 的前置松弛代价。所得下界
超过预算时删去候选。重复到时刻域稳定。

796 条带正整数权重的前置行中有 15 条被固定为等式，均在周期 9。
在上一版排除的 10 个时刻之外，进一步排除 99 个时刻。109 个
被排除的时刻都是时刻 10，即目标不劣于当前排布的解必须开采这 109
个区块。仅区块 0、35、42、47、78、101 仍可能不采。它们的 64 种
期末组合中有 40 种满足期末前置关系。对每组固定期末取值并重算
区块残差和强制松弛的下界，有 28 种通过预算检查。
行生成时以原始十进制系数重算。用 70 个小模型枚举验证了
844 个满足预算的赋值都保留。MPS 版沿用原始列和逐区块舍入目标；
前置等式用已有方向与一条反向不等式表达，禁用时刻用累计变量之差
表达。已回验排布满足全部 125 条新增 MPS 行。

CP-SAT 的 `PropagateExactLpReason` 已能用整数行组合传播 LP
的界，`LbTreeSearch::ExploitReducedCosts` 也会检查分支文字下的
条件界。这里利用的额外信息是开采时刻、累计变量和传递前置关系
之间的对应，使一个候选时刻能同时限制多个区块的域。该计算在
建模脚本里用已回验目标作截止。

普通时刻编码与加入单区块移动条件的版本均用相同的热启动、整数目标
区间和四个子求解器。6 个 worker 分别在 420.253 和 420.241 秒后
返回 `FEASIBLE`，两者的目标和下界等于实验起始值
`-368006032383` 和 `-369667940202`（单位为原目标的 `10^-4`）。
两个排布回验后的原目标均为 −36800603.2331617371863。移动条件
在预处理后将变量数从 2,087 增至 3,705，在此预算内未推进全局界。

精确模型保留 13 位小数和严格改进截止。由于上一轮已排除至多改动 8 个
区块的改进，精确模型将改动区块数从 9 起算。其整数高位可以用逐区块
舍入模型的 CP-SAT 下界限制，因为先舍入再求和不超过精确高位。
允许更改 9 至 12 个区块的试验在 360.296 秒返回 `UNKNOWN`，
整数高位下界 −368720269254，折回原单位为 −36872026.9254。
上一轮同一区域的下界为 −36921887.7002，本轮提高 49860.7748。
因此在完整的严格改进模型中，若整数高位小于 `-368720269254`，
则必须改动至少 13 个区块。完整的单区块移动模型在 420.217 秒
返回 `UNKNOWN`，整数高位下界仍为 `-369667940202`。
加上前置松弛预算后，完整精确模型经预处理从 3,663 个变量减至
2,904 个，155.367 秒返回 `UNKNOWN`，仍保留同一下界。

期末省略分支复用上述条件界，并要求 6 个可不采区块中至少省略一个。
该分支保留了所有满足单区块移动条件的省略候选。完整模型若存在
严格改进，其全局最优排布一定满足单区块移动条件。该分支检查
这样的最优排布能否省略区块。135.385 秒返回 `UNKNOWN`，
整数高位下界为 `-369667940202`。

定价 MPS 将 CP-SAT 预处理后的变量从 1,025 个减至 877 个。
约束和目标的缩放误差均为零。300.250 秒返回 `FEASIBLE`，
原始回验目标为 −36800603.2331617371863，整数下界折回原单位
为 −36970893.9890。同样用 6 个 worker、同一热启动和组合的上一轮
逐块舍入 MPS，在第 300 秒的下界约为 −36977418.1；本轮在这个
时点提高约 6524。上一轮 360 秒的整数下界 −36966794.0202
仍较强，历史的全局 MPS 下界 −36935574.63203278 也仍未刷新。
全局最优性仍待证明。七次试验各用 6 个 worker，并行最多 12 个
worker，从首次启动到最后一次结束共 1142.3 秒。

重放使用上一节的 `previous`、`source` 和 `docs`，并将 `window`
指向 `build/hard-instance-analysis/reblock-cost-window`。该目录提供
`lifted-control/solution.csv`、`115_closure_lp.json`、
`rounded-lifted/result.json` 和 `rounded_hint.sol`。下列求解的原始
日志在 `build/hard-instance-analysis/reblock-events`。

```sh
docs=ortools/sat/docs/hard_instances
previous=build/hard-instance-analysis/reblock-closures
window=build/hard-instance-analysis/reblock-cost-window
trial=build/hard-instance-analysis/reblock-events-replay
source=datasets/selected-cp-sat-hard/mps/reblock115.mps
incumbent="$window/lifted-control/solution.csv"
prices="$window/115_closure_lp.json"
maxlp='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart"'
exact='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"no_lp" subsolvers:"quick_restart" subsolvers:"objective_lb_search_max_lp"'
cumulative='use_overload_checker_in_cumulative:true use_timetable_edge_finding_in_cumulative:true'
mkdir -p "$trial"
for variant in events single-move exact-global exact-radius12 exact-priced-precedence exact-omission; do
  portfolio=$maxlp
  case "$variant" in
    events) seconds=425; set -- --rounded-events --hint ;;
    single-move) seconds=425; set -- --rounded-events --hint --single-move ;;
    exact-global)
      seconds=425; portfolio=$exact
      set -- --strict --single-move --changes 9 115 --prices "$prices" ;;
    exact-radius12)
      seconds=365; portfolio=$exact
      set -- --strict --single-move --changes 9 12 --prices "$prices" ;;
    exact-priced-precedence)
      seconds=160; portfolio=$exact
      set -- --strict --single-move --changes 9 115 --prices "$prices" --priced-precedences ;;
    exact-omission)
      seconds=140; portfolio=$exact
      set -- --strict --single-move --changes 9 115 --prices "$prices" --priced-precedences ;;
  esac
  base="$trial/$variant"
  python3 "$docs/reblock_cost_window.py" "$source" "$previous/reblock115_lifted.mps" \
    "$previous/115_lp.csv" "$incumbent" "$base.mzn" --events "$@"
  if [ "$variant" = exact-omission ]; then
    python3 - "$base.mzn" "$trial/exact-radius12-run/result.json" <<'PY'
import json
from pathlib import Path
import sys

model = Path(sys.argv[1])
proof = json.loads(Path(sys.argv[2]).read_text())
assert Path(proof['instance']).resolve() == model.with_name('exact-radius12_typed.fzn').resolve()
assert proof['returncode'] == 0 and proof['status'] in ('UNKNOWN', 'FEASIBLE', 'OPTIMAL')
bound = int(proof['bound'])
optional = [0, 35, 42, 47, 78, 101]
terms = ', '.join(f'bool2int(not mined[{b},9])' for b in optional)
solve = 'solve minimize objective;'
constraints = f'constraint sum([{terms}]) >= 1;\nconstraint objective < {bound} -> changes >= 13;'
model.write_text(model.read_text().replace(solve, f'{constraints}\n{solve}'))
PY
  fi
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
    --output-fzn-to-file "$base.fzn" "$base.mzn"
  PYTHONPATH="$docs" python3 - "$base" "$window" <<'PY'
from decimal import Decimal
import json
from pathlib import Path
import sys

from doon_objective_ranges import OBJECTIVE_DOMAIN, with_domain

base, window = sys.argv[1], Path(sys.argv[2])
fzn = Path(f'{base}.fzn').read_text()
domain = OBJECTIVE_DOMAIN.search(fzn)
prior = json.loads((window / 'rounded-lifted/result.json').read_text())
assert Path(prior['instance']).resolve() == (window / 'reblock115_rounded.mps').resolve()
assert prior['status'] == 'FEASIBLE' and prior['returncode'] == 0
bound = Decimal(prior['bound'])
assert bound == bound.to_integral_value()
lower, upper = int(bound), -368006032332
assert domain and int(domain[1]) <= lower <= upper <= int(domain[2])
Path(f'{base}_typed.fzn').write_text(with_domain(fzn, domain, lower, upper))
PY
  python3 "$docs/run_experiment.py" "$base"_typed.fzn "$base-run" --workers 6 \
    --seconds "$seconds" --parameters="$portfolio $cumulative"
done
python3 "$docs/reblock_cost_window.py" "$source" "$previous/reblock115_lifted.mps" \
  "$previous/115_lp.csv" "$incumbent" "$trial/priced.mps" --rounded-mps \
  --prices "$prices" --priced-precedences
python3 "$docs/run_experiment.py" "$trial/priced.mps" "$trial/priced-mps-run" \
  --workers 6 --seconds 305 --mps-hint "$window/rounded_hint.sol" --save-solution \
  --parameters="$maxlp"
python3 "$docs/reblock_schedule.py" "$source" "$trial/priced-mps-run/solution.csv" --verify-csv
```

### reblock115 的期末分支与后继闭包

任意全局最优排布都必须开采全部 115 个区块。证明使用当前已回验的
原目标 −36800603.2331617371863 作为截止，并沿用上一节的定价预算。
先对 6 个可不采区块的期末状态枚举。64 种组合中有 24 种违反期末
前置关系。对其余组合，分别将区块的候选时刻限制为真实开采期或
不采，逐块取最小整数成本残差，再计入必然发生的前置松弛。
在布尔模型中直接表达这个下界，并要求选中预算排除的 12 种组合
之一。CP-SAT 用 1 个 worker、0.237 秒返回 `INFEASIBLE`。
保留全部日期变量、对同一个组合析取式求解的对照在 23.420 秒
返回 `UNKNOWN`。两份模型分别为 `excluded-projected.mzn` 和
`excluded.mzn`。

将其余 28 种组合按第一个不采的区块划分。第一个按区块编号判断。
全部开采对应一个独立分支。模型保留原 MPS 的约束、逐区块向下取整
的整数目标、定价预算，以及原目标截止推出的整数上界 −368006032332。
整数下界 −369667940202 来自上轮未分支的逐区块舍入模型。生成器
从原 MPS 重建该模型并与下界来源逐字节核对。独立检查了满足期末
前置关系的 40 种组合，验证了每种保留组合恰好落在一个分支。

| 分支 | 保留组合数 | CP-SAT 状态 | 墙钟秒 |
| --- | ---: | --- | ---: |
| 全部开采 | 1 | `FEASIBLE` | 240.226 |
| 第一个不采区块是 0 | 10 | `INFEASIBLE` | 7.034 |
| 第一个不采区块是 35 | 9 | `UNKNOWN` | 180.212 |
| 第一个不采区块是 42 | 1 | `INFEASIBLE` | 0.456 |
| 第一个不采区块是 47 | 4 | `INFEASIBLE` | 5.006 |
| 第一个不采区块是 78 | 2 | `INFEASIBLE` | 65.109 |
| 第一个不采区块是 101 | 1 | `INFEASIBLE` | 19.758 |

区块 35 无前置约束，在最后一个周期加入它会使原目标降低
13382.0193860236，并额外消耗两项资源 339 和 283。若省略区块 35
的排布是全局最优，最后一个周期必然无法加入它，否则就有严格改进。
据此只需检查两个互斥分支。第一支的资源 0 负载至少为 17662。
第二支的资源 0 负载至多为 17661，资源 1 负载至少为 16218。
CP-SAT 分别在 0.634 秒和 74.198 秒返回 `INFEASIBLE`。结合其他
省略分支，原问题的全局最优排布必须开采全部区块。

全部开采后，若区块 `b` 在周期 `t` 结束时还未开采，它和所有传递
后继都必须放进 `t` 之后的周期。将两个后继闭包取并集时，共享的
后继只计一次。容量不足时可推出一个区块的最晚时刻，或推出两个
区块至少有一个在指定周期内开采。比较两项资源的整数负载和后缀容量，
得到 76 条最晚时刻与 1923 条双元不等式。再将后续各期的容量行求和，
得到 18 条累计开采量下界。独立按原 MPS 核算了所有闭包超载，
已回验排布满足全部 2017 条新增约束。

两种 4-worker 全部开采模型均复现原始可行目标。加后继闭包后，
预处理变量从 804 个减到 785 个。无后继闭包的模型在第 240 秒
下界约为 −36935579，后继闭包模型同时间点约为 −36945520。
后继闭包模型在 380.259 秒返回 `FEASIBLE`，整数下界折回原单位为
−36939381.0125。本轮这组新增约束未推进最强下界。

将全部开采对照的整数下界 −369355789773 安全带入同一模型，再用
8 个 worker 运行 730.220 秒，返回 `FEASIBLE`，整数下界为
−369138578463。日志记录的约束与目标缩放误差均为零。逐区块舍入
目标除以 `10^4` 不超过原目标，加之全局最优排布必须开采所有区块，
因此 **−36913857.8463** 是原问题的全局下界，比此前提高
21716.78573278。按原 MPS 回验的可行值为 −36800603.2331617371863，
剩余差距 113254.61（约 0.308%）。全局最优目标仍待证明。
本轮 13 次 CP-SAT 求解累计墙钟为 1726.769 秒，并行最多 12 个 worker。

日志和结果位于 `build/hard-instance-analysis/reblock-terminal`。
使用前文的 lifted 筛选点、已回验排布及未分支整数下界。

```sh
docs=ortools/sat/docs/hard_instances
previous=build/hard-instance-analysis/reblock-closures
window=build/hard-instance-analysis/reblock-cost-window
trial=build/hard-instance-analysis/reblock-terminal-replay
source=datasets/selected-cp-sat-hard/mps/reblock115.mps
portfolio='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp"'
python3 "$docs/reblock_terminal.py" "$source" "$previous/115_lp.csv" \
  "$window/lifted-control/solution.csv" "$window/115_closure_lp.json" \
  "$window/rounded-lifted/result.json" "$trial/models" --insertion-splits 35 --reverse-covers
for name in excluded excluded-projected; do
  minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
    --output-fzn-to-file "$trial/$name.fzn" "$trial/models/$name.mzn"
done
python3 "$docs/run_experiment.py" "$trial/excluded.fzn" "$trial/excluded-run" \
  --workers 1 --seconds 30 --parameters='linearization_level:2'
python3 "$docs/run_experiment.py" "$trial/excluded-projected.fzn" "$trial/excluded-projected-run" \
  --workers 1 --seconds 20
for block in 0 35 42 47 78 101; do
  python3 "$docs/run_experiment.py" "$trial/models/omit-$block.mps" "$trial/omit-$block-run" \
    --workers 4 --seconds 185 --save-solution --parameters="$portfolio"
done
for resource in 0 1; do
  branch="omit-35-blocked-$resource"
  python3 "$docs/run_experiment.py" "$trial/models/$branch.mps" "$trial/$branch-run" \
    --workers 4 --seconds 245 --save-solution --parameters="$portfolio"
done
python3 "$docs/run_experiment.py" "$trial/models/all-mined.mps" "$trial/all-mined-run" \
  --workers 4 --seconds 245 --save-solution --mps-hint "$window/rounded_hint.sol" \
  --parameters="$portfolio"
python3 "$docs/run_experiment.py" "$trial/models/all-mined-reverse.mps" \
  "$trial/all-mined-reverse-run" --workers 4 --seconds 385 --save-solution \
  --mps-hint "$window/rounded_hint.sol" --parameters="$portfolio"
PYTHONPATH="$docs" python3 - "$trial" <<'PY'
from pathlib import Path
import re
import sys

from reblock_terminal import verified_bound

trial = Path(sys.argv[1])
source = trial / 'models/all-mined.mps'
bound = verified_bound(source, trial / 'all-mined-run/result.json')
model = source.read_text()
old = re.search(r'^    rhs TERMINAL_OBJECTIVE_LOWER (\d+)$', model, re.M)
assert old and bound >= -int(old[1])
(trial / 'all-mined-tight.mps').write_text(model[:old.start(1)] + str(-bound) + model[old.end(1):])
PY
python3 "$docs/run_experiment.py" "$trial/all-mined-tight.mps" "$trial/all-mined-tight-run" \
  --workers 8 --seconds 735 --save-solution --mps-hint "$window/rounded_hint.sol" \
  --parameters='num_full_subsolvers:6 subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"max_lp" subsolvers:"quick_restart" subsolvers:"probing_max_lp" subsolvers:"no_lp"'
for name in all-mined all-mined-reverse all-mined-tight; do
  python3 "$docs/reblock_schedule.py" "$source" "$trial/$name-run/solution.csv" --verify-csv
done
```

### reblock115 的首期开采分支与整数目标域

证明范围取全部开采模型。沿用较早 CP-SAT 证明的整数下界
−369138578463，将逐区块舍入目标的整数上界设为 −368600000000，
检查对应原目标约 −36860000 的区域。若该整数区间全部不可行，
原目标下界至少为 `-36859999.9999`。若一个分支限时仍未关闭，
则取各未关闭分支的最小下界，再与区间外的界合并。

区块 29 和 103 在当前排布都于首期开采。两者分别要求首期开采
6 个区块，闭包没有交集。若两者都在首期，12 个区块已占用资源
15431 和 11798，相应容量为 18000 和 16500。按两个累计布尔量
`X_29_0`、`X_103_0` 的取值得到 00、01、10、11 四个互斥分支。
独立枚举了这四种赋值，验证每种赋值恰对应一个 MPS 分支。

四支使用相同的 4 个 worker 和 240 秒求解预算，均返回 `UNKNOWN`，
约束及目标缩放误差均为零。合并后下界为 −36913857.3307，推进
0.5156，瓶颈是 29 不在首期、103 在首期的分支。

| 首期状态 | 原单位下界 | 墙钟秒 |
| --- | ---: | ---: |
| 00 | −36913373.5328 | 240.208 |
| 01 | −36913857.3307 | 240.265 |
| 10 | −36912468.3666 | 240.247 |
| 11 | −36903313.2190 | 240.223 |

在全局最优排布里，若某区块移到首期能严格降低原成本，且前置区块
已在首期、两项资源余量都足够，那么该区块必已在首期。从任意一对
假定的资源余量下界开始，选出自身需求都不超过该下界、提前到首期
可严格降低成本的区块。反复加入所有前置区块已被强制在首期的候选，
直到集合稳定。若这个集合的负载超过该余量下可用的容量，则
不可能同时拥有这两个余量下界。

| 假定的首期资源余量下界 | 被强制提前的区块数 | 强制负载 |
| --- | ---: | --- |
| (964, 728) | 30 | (17186, 10170) |
| (984, 723) | 30 | (17230, 10165) |
| (1030, 672) | 30 | (17276, 9994) |
| (1115, 647) | 29 | (17048, 9060) |
| (1152, 629) | 29 | (17368, 9037) |
| (1168, 624) | 29 | (17656, 8936) |
| (1252, 552) | 28 | (16849, 8290) |

例如第一个组合使资源 0 负载至多 17036，和强制负载 17186 矛盾。
`frontier-check.pbtxt` 在同一个首期模型中用选择文字测试上述七种组合，
直接编码每种组合下的前置蕴含和资源上界。CP-SAT 用 1 个 worker、
2.270 秒返回 `INFEASIBLE`。

同时生成原生 `CpModelProto` 对照。逐项核对了 1150 个变量、
5502 条约束的整数系数、变量域及行界。将 MPS 中和目标系数相同的
上下界两行移入 `objective.domain`。这个模型在 CP-SAT 搜索初始
就记录了指定的整数上下界。另一个原生模型用 14 个重化布尔量
表达两项容量阈值，并加入七个首期析取约束。两者均保留
原始约束和上一轮的定价预算。

| 原生模型 | CP-SAT 状态 | 原单位下界 | 墙钟秒 |
| --- | --- | ---: | ---: |
| 仅设置整数目标域 | `UNKNOWN` | −36911410.4261 | 360.734 |
| 加入首期余量约束 | `UNKNOWN` | −36913834.7808 | 360.718 |
| 余量约束及整数上界 −369115000000 | `UNKNOWN` | −36913857.8463 | 102.879 |

三次原生试验均使用 4 个 worker。首期余量约束在本对照中增加了
预处理后的变量数（805 到 816），下界推进量较小。仅设置整数目标
域的试验得到本轮最强下界 **−36911410.4261**。对于区间内的投影
目标，CP-SAT 返回该下界；区间外的投影目标至少为 −36859999.9999，
因此这个界也适用于原问题。较前一轮提高 2447.4202，原 MPS 回验
的可行值仍为 −36800603.2331617371863，剩余差距 110807.19
（约 0.301%），全局最优性仍待证明。8 次 CP-SAT 求解累计墙钟
1787.544 秒，并行最多 12 个 worker。

日志和结果在 `build/hard-instance-analysis/reblock-prefix`。重放
使用上一节的 `all-mined-tight.mps` 和对应的 CP-SAT 结果。
对于原生入口，`sat_runner` 以退出码 20 表示 `INFEASIBLE`、
10 表示找到解，`response.txt` 保留 CP-SAT 的结果。

```sh
docs=ortools/sat/docs/hard_instances
terminal=build/hard-instance-analysis/reblock-terminal
trial=build/hard-instance-analysis/reblock-prefix-replay
source=datasets/selected-cp-sat-hard/mps/reblock115.mps
portfolio='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp"'
python3 "$docs/reblock_prefix.py" "$source" "$terminal/all-mined-tight.mps" \
  "$terminal/all-mined-tight-run/result.json" "$trial/models" --upper -368600000000 --anchors 29 103
for branch in 00 01 10 11; do
  python3 "$docs/run_experiment.py" "$trial/models/prefix-$branch.mps" "$trial/prefix-$branch-run" \
    --workers 4 --seconds 245 --save-solution --parameters="$portfolio"
done
PYTHONPATH="$docs" python3 - "$trial" <<'PY'
from decimal import Decimal
from pathlib import Path
import sys

from reblock_prefix import combine_prefix_bounds

trial = Path(sys.argv[1])
print(Decimal(combine_prefix_bounds(trial / 'models', trial)) / 10000)
PY
for name in native native-stationary; do
  python3 "$docs/run_experiment.py" "$trial/models/$name.pbtxt" "$trial/$name-run" \
    --workers 4 --seconds 365 --parameters="$portfolio"
done
python3 "$docs/run_experiment.py" "$trial/models/frontier-check.pbtxt" "$trial/frontier-check-run" \
  --workers 1 --seconds 20
python3 "$docs/reblock_prefix.py" "$source" "$terminal/all-mined-tight.mps" \
  "$terminal/all-mined-tight-run/result.json" "$trial/narrow" --upper -369115000000 --anchors 29 103
python3 "$docs/run_experiment.py" "$trial/narrow/native-stationary.pbtxt" "$trial/native-narrow-run" \
  --workers 4 --seconds 105 --parameters="$portfolio"
```

### reblock115 的选期编码与原生调度

在全部开采的排布中，比较累计布尔量和直接选择开采期两种表达。逐字节重建上一轮
原生模型，核对 `response.txt` 后继承整数下界 −369114104261。
使用原单位约 −36860000 的目标截止继续检查首期 `01` 分支，
即区块 29 不在首期、103 在首期。

用 `D[b,s]` 表示区块 `b` 恰在 `s` 开采，每块恰选一个可行时刻，
并用 `X[b,t] = sum(s <= t)(D[b,s])` 代回任意 MPS 行。
因此同一区块在一行中的所有系数，按选中时刻取对应后缀和。
从每块的系数中减去最小值，并将常数移到行界，得到非负系数。
当系数与上界均为 1 时，直接写成原生 `at_most_one`。
目标也使用相同代换，常数放在原生 `objective.offset`，
目标域同步减去该常数。两种模型各用 61 个时刻向量独立核验
约束真值与整数目标。

| 目标截止约 −36860000 的模型 | 4 个 worker 的墙钟秒 | CP-SAT 状态 | 原单位下界 |
| --- | ---: | --- | ---: |
| 累计布尔量，`01` | 440.673 | `UNKNOWN` | −36911295.3218 |
| 直接选期，`01` | 421.854 | `UNKNOWN` | −36911410.4261 |
| 直接选期，全部首期状态 | 422.091 | `UNKNOWN` | −36911410.4261 |

直接选期的完整模型有 1044 个选期文字、3164 条 `at_most_one`。
加 `01` 后有 1034 个选期文字、3081 条 `at_most_one`。
累计布尔量只使这个分支的下界推进了 115.1043。
全局求解使用覆盖全部首期状态的模型。

后续对照放宽目标上界并载入同一个已回验的排布。为选期模型恢复
`start[b] = sum(s)(s * D[b,s])`，用单位时长区间添加两条原生
`cumulative` 与开始时刻的前置关系。原有整数行保留。
将所有变量固定为该提示，CP-SAT 用 1 个 worker、4.759 秒返回
`OPTIMAL`，逐区块舍入的目标为 −368006032383，与累计模型一致。
原始 MPS 回验目标为 −36800603.2331617371863。

两组热启动试验各用 6 个 worker。累计模型和带原生调度约束的选期
模型分别在 213.271 和 213.255 秒返回 `FEASIBLE`，都通过原 MPS
回验，也都只保留了继承的全局下界 −36911410.4261。六次求解累计
1715.903 秒，并行最多 12 个 worker。

日志和结果在 `build/hard-instance-analysis/reblock-dates`。
运行以下命令可重建所测原生模型和固定解回验。

```sh
docs=ortools/sat/docs/hard_instances
root=build/hard-instance-analysis
trial="$root/reblock-dates-replay"
source=datasets/selected-cp-sat-hard/mps/reblock115.mps
incumbent="$root/reblock-terminal/all-mined-tight-run/solution.csv"
portfolio='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp"'
python3 "$docs/reblock_dates.py" "$root/reblock-terminal/all-mined-tight.mps" \
  "$root/reblock-prefix/generated/target.mps" "$root/reblock-prefix/native-run/result.json" \
  "$trial/models" --upper -368600000000
python3 "$docs/run_experiment.py" "$trial/models/native-01.pbtxt" "$trial/native-01-run" \
  --workers 4 --seconds 445 --parameters="$portfolio"
for name in dates dates-01; do
  python3 "$docs/run_experiment.py" "$trial/models/$name.pbtxt" "$trial/$name-run" \
    --workers 4 --seconds 425 --parameters="$portfolio"
done
python3 "$docs/reblock_schedule.py" "$source" "$incumbent" --verify-csv
python3 "$docs/reblock_dates.py" "$root/reblock-terminal/all-mined-tight.mps" \
  "$root/reblock-prefix/generated/target.mps" "$root/reblock-prefix/native-run/result.json" \
  "$trial/wide" --upper -368006032332 --scheduling --hint "$incumbent"
python3 "$docs/run_experiment.py" "$trial/wide/dates-cumulative.pbtxt" "$trial/fixed-run" \
  --workers 1 --seconds 15 --parameters='fix_variables_to_their_hinted_value:true'
wide='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" use_timetable_edge_finding_in_cumulative:true use_overload_checker_in_cumulative:true'
for name in native dates-cumulative; do
  python3 "$docs/run_experiment.py" "$trial/wide/$name.pbtxt" "$trial/$name-wide-run" \
    --workers 6 --seconds 245 --parameters="$wide"
done
PYTHONPATH="$docs" python3 - "$source" "$trial" <<'PY'
import json
from pathlib import Path
import sys

from reblock_dates import verify_native_solution

source, trial = map(Path, sys.argv[1:])
for name in ('native', 'dates-cumulative'):
    run = trial / f'{name}-wide-run'
    result = json.loads((run / 'result.json').read_text())
    if result['status'] in ('FEASIBLE', 'OPTIMAL'):
        verify_native_solution(source, Path(result['instance']), run / result['response'])
PY
```

### reblock115 的折现目标分解

原目标各期的列系数接近共享同一组折现比例。以首期系数绝对值最大的
区块为基准，将各期比例乘 `10^4` 后取整，得到权重
`[10000, 8668, 7513, 6512, 5645, 4893, 4241, 3676, 3186, 20732]`。
将区块首期系数取整为 `v[b]`，记原有逐区块舍入整数目标的列系数
为 `q[b,t]`。定义 `P[t] = sum(b)(v[b] * X[b,t])`，并保留
整数残差系数 `r[b,t] = q[b,t] - v[b] * w[t]`。目标重写为
`sum(t)(w[t] * P[t]) + R`，其中 `R = sum(b,t)(r[b,t] * X[b,t])`。
展开后的每个系数及目标上下界均与原来的整数模型逐项相同。
在后继闭包推导的最晚日期内，按区块取残差极值再求和，得到
`R` 的域 `[-3860149,876530]`，折回原目标单位为
`[-386.0149,87.6530]`。

第 `t` 个前缀子问题只保留该时点的累计布尔量、前置关系、容量
前缀、容量后缀下界及相应闭包覆盖。先前推导的最早和最晚开采期
给出单个布尔量的边界。任一完整的全部开采排布在此时点都满足这些
约束，因此求最小 `P[t]` 得到原模型有效的下界。最后一期全采，
`P[9] = -8970032`。另外九个子问题均由 CP-SAT 返回 `OPTIMAL`。

| 前缀 `t` | 最小 `P[t]` | 墙钟秒 |
| --- | ---: | ---: |
| 0 | −767178 | 0.354 |
| 1 | −1578475 | 0.356 |
| 2 | −2401466 | 0.303 |
| 3 | −3273121 | 0.182 |
| 4 | −4118055 | 0.264 |
| 5 | −4972557 | 0.262 |
| 6 | −5879283 | 0.190 |
| 7 | −6907979 | 0.137 |
| 8 | −8163849 | 0.137 |

将这些最小值独立加权再加 `R` 的下界，只得到 −37059627.768。
完整模型使用它们限制各 `P[t]` 的域，并保留原全部开采约束和
已有整数目标域。固定原热启动排布后，CP-SAT 用 0.132 秒返回
`OPTIMAL`，整数目标仍为 −368006032383。

以原生直接目标为对照，另测试了两种独立改动。第一种保留精确目标
分解，`P[t]` 仅使用由单变量域求和得到的活动范围。第二种保留
直接目标，将阶段性证明的 `P[t]` 下界作为原布尔量上的线性行。
四种模型使用同一个已回验热启动，日志在
`build/hard-instance-analysis/reblock-discount`。

| 6-worker 模型 | 约第 180 秒的原单位下界 | 最终原单位下界 | 墙钟秒 |
| --- | ---: | ---: | ---: |
| 直接目标 | −36911358.4 | −36910649.8269 | 430.191 |
| 仅精确分解 | −36911410.4 | −36911410.4069 | 180.222 |
| 仅加单期前缀界 | −36896312.6 | −36896312.6384 | 180.235 |
| 精确分解和单期前缀界 | −36871980.2 | −36868915.9333 | 430.193 |

四组均返回 `FEASIBLE`，原目标逐行回验得到同一个可行值
−36800603.2331617371863。前缀界和目标分解合用时，压入
`objective` 的 11 个整数在预处理后保留 10 个。单独分解的
下界几乎未推进，单独前缀界已有收益，合用在同时间点推进更大。
合用模型的全局下界比本轮起点提高 42494.4928。

```sh
docs=ortools/sat/docs/hard_instances
root=build/hard-instance-analysis
trial="$root/reblock-discount-replay"
source=datasets/selected-cp-sat-hard/mps/reblock115.mps
wide="$root/reblock-dates/wide"
incumbent="$root/reblock-terminal/all-mined-tight-run/solution.csv"
profile='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp"'
python3 "$docs/reblock_discount.py" "$source" "$wide/target.mps" "$trial/models"
for t in 0 1 2 3 4 5 6 7 8; do
  python3 "$docs/run_experiment.py" "$trial/models/prefix-$t.pbtxt" "$trial/prefix-$t-run" \
    --workers 4 --seconds 45 --parameters="$profile"
done
python3 "$docs/reblock_discount.py" "$source" "$wide/target.mps" "$trial/factor.pbtxt" \
  --logs "$trial" --hint "$incumbent"
python3 "$docs/run_experiment.py" "$trial/factor.pbtxt" "$trial/fixed-run" \
  --workers 1 --seconds 15 --parameters='fix_variables_to_their_hinted_value:true'
full='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart"'
python3 "$docs/run_experiment.py" "$wide/native.pbtxt" "$trial/native-run" \
  --workers 6 --seconds 435 --parameters="$full"
python3 "$docs/run_experiment.py" "$trial/factor.pbtxt" "$trial/factor-run" \
  --workers 6 --seconds 435 --parameters="$full"
python3 "$docs/reblock_discount.py" "$source" "$wide/target.mps" "$trial/factor-box.pbtxt" \
  --logs "$trial" --hint "$incumbent" --box-bounds
python3 "$docs/reblock_discount.py" "$source" "$wide/target.mps" "$trial/native-prefix.pbtxt" \
  --logs "$trial" --hint "$incumbent" --prefix-cuts
for model in factor-box native-prefix; do
  python3 "$docs/run_experiment.py" "$trial/$model.pbtxt" "$trial/$model-run" \
    --workers 6 --seconds 185 --parameters="$full"
done
PYTHONPATH="$docs" python3 - "$source" "$trial" <<'PY'
import json
from pathlib import Path
import sys

from reblock_dates import verify_native_solution

source, trial = map(Path, sys.argv[1:])
for name in ('native', 'factor', 'factor-box', 'native-prefix'):
    run = trial / f'{name}-run'
    result = json.loads((run / 'result.json').read_text())
    if result['status'] in ('FEASIBLE', 'OPTIMAL'):
        verify_native_solution(source, Path(result['instance']), run / result['response'])
PY
```

#### 相邻前缀的联合界

为两个相邻前缀保留可同时用到的原约束，包括两期之间的累计单调
关系和实际逐期容量。同时最小化 `w[t] * P[t] + w[t+1] * P[t+1]`，
所得界适用于任何完整的全部开采排布。八个子问题在 5.187 秒累计
墙钟内均返回 `OPTIMAL`。每个子问题使用 4 个 worker，并行最多
12 个 worker。前两组达到单期最小值之和，其余六组给出更强的约束。

| 相邻前缀 | 联合整数下界 | 比单期界求和提高的原单位值 |
| --- | ---: | ---: |
| 0–1 | −21354001300 | 0 |
| 1–2 | −31724435358 | 0 |
| 2–3 | −39322847564 | 3393.0446 |
| 3–4 | −44543532267 | 1745.2160 |
| 4–5 | −47464994316 | 11214.7560 |
| 5–6 | −49121923724 | 14283.6880 |
| 6–7 | −50143977359 | 18379.2648 |
| 7–8 | −51006876884 | 39687.6834 |

六条联合界写为 `P[t]` 和 `P[t+1]` 上的二元线性约束。逐字核对
其余模型与原折现分解模型相同，并从同一模型的 CP-SAT 结果继承
整数目标下界 −368689159333。继续使用已回验的排布供热启动。
12 个 worker 在 449.889 秒返回 `OPTIMAL`，整数目标和下界均为
**−368006032383**。解经原 MPS 回验为 −36800603.2331617371863。
与单期分解对照相比，这组也更换了 worker 数和初始目标域。
以下命令沿用上段变量。

```sh
python3 "$docs/reblock_discount.py" "$source" "$wide/target.mps" "$trial/windows" --windows
for t in 0 1 2 3 4 5 6 7; do
  python3 "$docs/run_experiment.py" "$trial/windows/window-$t.pbtxt" "$trial/window-$t-run" \
    --workers 4 --seconds 12 --parameters="$profile"
done
python3 "$docs/reblock_discount.py" "$source" "$wide/target.mps" "$trial/factor-windows.pbtxt" \
  --logs "$trial" --window-logs "$trial" --hint "$incumbent"
PYTHONPATH="$docs" python3 - "$trial" <<'PY'
from pathlib import Path
import sys

from reblock_discount import tighten_window_model

trial = Path(sys.argv[1])
tighten_window_model(trial / 'factor-windows.pbtxt', trial / 'factor-windows-tight.pbtxt',
                     trial / 'factor.pbtxt', trial / 'factor-run/result.json')
PY
python3 "$docs/run_experiment.py" "$trial/factor-windows-tight.pbtxt" "$trial/factor-windows-run" \
  --workers 12 --seconds 505 \
  --parameters='num_full_subsolvers:7 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"probing_max_lp" subsolvers:"no_lp" subsolvers:"default_lp"'
```

#### 原始小数目标的严格检查

逐块向下取整的整数目标 `Q` 已证明最优。`Q / 10^4` 是原目标的
下界，因此原目标区间已缩到
`[-36800603.2383, -36800603.2331617371863]`，宽度只有
0.0051382628137。任何严格更优排布的 `Q` 必须落在
`[-368006032383, -368006032332]`，共 52 个整数。

按原 MPS 的 13 位小数重算每个区块在每个开采时刻的精确成本，
校验整数系数确实是逐块向下取整。将该成本写成
`10^9 * q[b,s] + e[b,s]`，其中 `e[b,s]` 在 `[0, 10^9-1]`。
令 `delta = Q - (-368006032383)`，则严格改进等价于
`10^9 * delta + sum(b)(e[b,s_b]) <= 51382628136`。
每个时刻的余数用累计布尔量的相邻系数差表示，`delta` 的域为
`0..51`。生成前逐项验证分解目标能展开为原逐块取整系数。
逐块取可行时刻内的最小余数并求和，得到总余数至少
13573969815。用此界可将严格改进的 `delta` 上界降到 37，
同时得到原问题下界 −36800603.2369426030185。

固定已回验的完整赋值，允许等于当前原目标时，1 个 worker 用
0.128 秒返回 `OPTIMAL`；要求严格改进时，0.204 秒返回
`INFEASIBLE`。解除固定后，用 12 个 worker 的严格改进检查
在 110.169 秒返回 `UNKNOWN`。截至此处，折现分解组的全部
CP-SAT 试验累计 1788.735 秒，并行最多 12 个 worker。

继续检查时，复用先前 `exact-radius8` 对同一原目标截止的
不可行结果。生成器核对参考排布、MiniZinc 中的严格截止与
至多改动 8 个区块的约束。严格更优排布必须至少改动 9 个区块；
若参考开采期为 `s`，用 `X[b,s] - X[b,s-1]`（首期仅有第一项）
标记日期相同，并限制这些标记的和最多为 106。
带此条件的整体检查在 600.263 秒返回 `UNKNOWN`。

```sh
older="$root/reblock-cost-window"
search='num_full_subsolvers:7 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" subsolvers:"probing_max_lp" subsolvers:"no_lp" subsolvers:"default_lp"'
python3 "$docs/reblock_exact_tail.py" "$source" "$wide/target.mps" \
  "$trial/factor-windows-run/result.json" "$incumbent" "$trial/exact" \
  --reference "$older/lifted-control/solution.csv" --radius-proof "$older/exact-radius8/result.json"
for name in inclusive-fixed strict-fixed; do
  python3 "$docs/run_experiment.py" "$trial/exact/$name.pbtxt" "$trial/$name-run" \
    --workers 1 --seconds 15 --parameters='fix_variables_to_their_hinted_value:true'
done
python3 "$docs/run_experiment.py" "$trial/exact/strict.pbtxt" "$trial/exact-tail-run" \
  --workers 12 --seconds 115 --parameters="$search"
python3 "$docs/run_experiment.py" "$trial/exact/strict-distance.pbtxt" "$trial/exact-tail-distance-run" \
  --workers 12 --seconds 605 --parameters="$search"
```

随后用 `Z = 10^9 * delta + sum(b)(e[b,s_b])` 作目标，
将目标域的上界设为 51382628136，分别检查 `delta = 0` 与
`1 <= delta <= 37`。两者覆盖了余数下界推出的全部严格改进范围。
若尚有分支未关闭，取各分支的 `Z` 下界与当前原目标对应的
`Z = 51382628137` 中的最小值，加回 `10^9 * Q_min` 后除以
`10^13`，得到原问题的精确十进制下界。

```sh
python3 "$docs/reblock_exact_tail.py" "$source" "$wide/target.mps" \
  "$trial/factor-windows-run/result.json" "$incumbent" "$trial/split" \
  --reference "$older/lifted-control/solution.csv" --radius-proof "$older/exact-radius8/result.json" \
  --split-residual
for name in exact-zero exact-positive; do
  python3 "$docs/run_experiment.py" "$trial/split/$name.pbtxt" "$trial/$name-run" \
    --workers 6 --seconds 505 --parameters="$full"
done
PYTHONPATH="$docs" python3 - "$trial" <<'PY'
from pathlib import Path
import sys

from reblock_exact_tail import combined_exact_lower

trial = Path(sys.argv[1])
print(combined_exact_lower(trial / 'split', trial))
PY
```

两支同时运行，各用 6 个 worker。结果中的整数下界从各自的
`CpSolverResponse.best_objective_bound` 复核。包含前述整体检查的
三次运行累计 1600.706 秒。

| `delta` 范围 | CP-SAT 状态 | `Z` 下界 | 墙钟秒 |
| --- | --- | ---: | ---: |
| 0 | `UNKNOWN` | 42771314768 | 500.218 |
| 1 至 37 | `UNKNOWN` | 44159441715 | 500.225 |

合并下界为 **−36800603.2340228685232**，已回验可行解为
**−36800603.2331617371863**，差距 **0.0008611313369**。
区间两端四舍五入至两位小数均为 **−36800603.23**。

#### 以已知排布为基准的整数下界

取上面已在原 MPS 回验的排布作参考，记区块 `b` 的参考开采期为
`s_b`，其原始十进制成本为 `c_b(s_b)`。对任一全部开采排布 `t`，
整数函数

```text
D(t) = sum_b floor(10000 * (c_b(t_b) - c_b(s_b)))
C(t) >= C(s) + D(t) / 10000
```

在参考排布上恰有 `D(s) = 0`。若存在原目标严格更低的全部开采排布，
则它必有 `D(t) <= -1`，即使原目标只改善了最后一位小数。这样可以
用普通整数目标搜索，同时保留证明原始精度所需的不等式。

设 `q_b(t) = floor(10000 * c_b(t))`，用 `e_b(t)` 表示剩下的
九位余数。相对成本的取整等于 `q_b(t) - q_b(s_b)`，再减去
`e_b(t) < e_b(s_b)` 的指示量。将这些 0/1 修正写成累计变量
相邻日期的差，合并进原折现模型的残差行，保留已证明的前缀界。
模型目标为 `Q(s) + D(t)`。115 个区块中有 98 个在某个开采期可产生
修正，残差变量的下界相应降低 98。生成器逐一核对 1150 个
区块日期的相对成本；固定参考排布，1 个 worker 在 0.228 秒返回
`OPTIMAL`，目标为 −368006032383。

```sh
python3 "$docs/reblock_exact_tail.py" "$source" "$wide/target.mps" \
  "$trial/factor-windows-tight.pbtxt" "$incumbent" "$trial/centered.pbtxt" --centered
python3 "$docs/run_experiment.py" "$trial/centered.pbtxt" "$trial/centered-run" \
  --workers 12 --seconds 1205 --parameters="$search"
```

完整搜索用 12 个 worker，661.346 秒返回 `OPTIMAL`。读回 CP-SAT
响应，目标和整数下界均为 −368006032383，即 `min D = 0`。
将完整赋值按原 MPS 的变量域、所有约束和原始十进制系数逐行回算，
得到 **−36800603.2331617371863**。前文的期末分支已证明全局最优排布
必须全部开采。因此这是原目标的全局最优值，精确差距为零。

#### 原始 MPS 的独立重跑

入口 [reblock115_proof.py](reblock115_proof.py) 从原始 MPS 重新构造
前置闭包和容量覆盖。GLOP 提供选择覆盖的点及行价格，覆盖是否合法用
整数资源量检查，定价预算用原始十进制系数重算。CP-SAT 负责寻找
可行排布、排除期末分支、求前缀界和最终的整数目标。初始粗下界来自
各区块候选日期最低成本之和，包含不采的零成本。脚本为每个仍可省略的
区块生成分支，不需要先前留下的求解日志和整数下界。

第一次冷启动采用一组 4-worker 搜索。它在 150.154 秒内给出的排布
回验为 −36788946.5008031851863。9 个期末省略分支全部不可行。
以这份排布为基准，最终整数模型用 900.629 秒返回 `OPTIMAL`，
投影下界折回 −36800603.2354031851863；这次搜索找到的解回验为
−36800603.2331617371863。该次独立运行共 1223.518 秒，原目标
还差 0.0022414480000。基准排布的选择会影响整数目标能否直接
证明新找到的解最优。

另一次以已知排布重跑时，7 个省略分支全部不可行。最终模型返回
`FEASIBLE`，回验得到相同排布，原单位下界为 −36881717.5868617371863。
该次运行开始至记录落盘相隔约 1342 秒，包装器单调时钟仅计约
350 秒。入口现在同时检查日历时间与单调时钟，取较长者计入总预算。

```sh
python3 ortools/sat/docs/hard_instances/reblock115_proof.py \
  datasets/selected-cp-sat-hard/mps/reblock115.mps \
  build/hard-instance-analysis/reblock115-independent-replay
```

默认同时运行三个随机种子，每组 4 个 worker，逐一回验完整排布后
选择原始得分最低者。后续各阶段依次运行，最终搜索最多使用 12 个
worker，全部步骤共享 1800 秒。可用 `--reference` 传入
[已验证开采日期](reblock115_dates.json) 单独复现热启动证明流程。

三个种子的冷启动运行中，种子 2 在 150.270 秒结束时导出的排布
回验为 −36800603.2331617371863，另两组各得到
−36788946.5008031851863。7 个省略区块的分支均返回
`INFEASIBLE`，9 个单期和 8 个相邻两期前缀子问题均返回
`OPTIMAL`。最终相对成本模型用 12 个 worker、669.432 秒
返回 `OPTIMAL`，目标和下界都为 −368006032383。整条流程从原始
MPS 到原目标回验共 **1009.999 秒**。原始最优目标为
**−36800603.2331617371863**。日志位于 `reblock115-cold-portfolio`。

## neos-2746589-doon

- 原模型含 50,704 个布尔选择、224 个整数时刻及 8 个连续汇总列。
  112 个无上界的整数变量只在小于等于行中以系数 −1 出现，可取足够大
  后消去。四个无界连续列用于汇报，另外四个有下界的连续列将汇总行化为
  整数覆盖约束。共消去 2580 行。目标乘 10 后可用整数精确表达。
  [MIPLIB 条目](https://miplib.zib.de/instance_details_neos-2746589-doon.html)
- 原模型加入 `max_lp` 后得到可行值 2008.2、下界 2006.1。包装器、
  求解器分别记录 190.458 和 1116.3 秒。随附的 `doon_incumbent.csv`
  记录该解的非零值，`doon_clocks.py` 按原 MPS 回验全部变量域、
  31,530 条约束及目标。用这个解热启动原模型，6 个 worker 在
  246.60 秒得到下界 2006.5，此次对照约 370 秒主动结束。
- `10000*x + f(t) <= b` 等价于无条件的 `f(t) <= b` 加上被 `x`
  触发的 `f(t) <= b-10000`。在原 `ExactlyOne` 中对相同 `f(t)` 的
  触发量聚合，可得到 40 条择一不等式。测试是否存在小于 2008.2
  的解时，4 个 worker 返回 `UNKNOWN`。外层耗时 53.384 秒，求解器
  记录 976.701 秒。日志在 `doon/native-better`。
- 将 GLOP 对偶乘子及原系数以十进制重算，得到有效下界约 1985.75。
  每个列值偏离其约化成本最优端点的贡献非负，向下取整后可列出一个
  仅对目标不大于 2008.2 的解成立的整数预算。加入该预算和整数时刻
  的版本，6 个 worker 用 114.781 秒主动结束，状态 `UNKNOWN`，
  原目标下界 1992。日志在 `doon/residual-optimize`。
- 剩余 112 个时刻只参与一元阈值。用 12,256 个布尔量表达 `t <= k`，
  并在同一时刻的相邻阈值之间加单调蕴含。任意与时刻域一致的单调链
  都可还原出时刻。布尔版本复用可行解和整数预算，4 个 worker 下
  的预处理后变量数为 37,512，原模型 6-worker 对照为 60,044。
  布尔版本在 76.20 秒推到 2006.5，185.95 秒推到 2006.6，在
  680.06 秒达到 2007.2。896.429 秒结束，返回 `FEASIBLE`，目标
  2008.2、下界 2007.2。日志在 `doon/order-optimize`。
  在相同布尔模型中直接检查整数目标不超过 20081 的可行性，4 个
  worker、316.639 秒返回 `UNKNOWN`，日志在 `doon/order-better`。
- 已回验可行值为 2008.2，CP-SAT 下界为 2007.2，目标乘 10 后改进空间
  恰为 `[20072,20081]`。将它划分为 `[20072,20074]`、`[20075,20077]`
  和 `[20078,20081]`，保留最小化目标，分别用 4 个 CP-SAT worker
  搜索。若三段都被证明不可行，原目标的最优值即为 2008.2。三段均
  返回 `UNKNOWN`，耗时分别为 860.953、329.531（主动结束）和
  861.003 秒。低区间先后排除 20072 和 20073，最终下界 20074，
  其余区间的下界维持在区间起点。合并原模型下界与三段结果后，原目标
  下界升至 **2007.4**，与已回验的 2008.2 相差 **0.8**。日志在
  `doon/cp-sat-objective-split`。
- 校验三个分段模型只改动了目标域且覆盖完整区间后，将已证明的下界
  带回整模，显式保留 `[20074,20082]`。6 个 worker 重得 2008.2；
  720.059 秒触发外层时间保护，日志没有报告更紧的下界。
  日志在 `doon/sat-lower-replay/solve`。
- 对原模型的整数等式做模 2 消元，秩为 16101。目标取模后的 17,948
  个项仍剩 17,289 个，无法推出固定的目标奇偶性。本轮保留原整数目标。
- 移去覆盖和计数汇总行后，原模型剩下两个独立部分。用 LP 乘子将
  汇总条件的代价分摊到两个部分，整数化后的局部目标最小值分别为
  4,478,399 和 1,000,694，CP-SAT 均返回 `OPTIMAL`。加上公共项
  14,498,991 再除以 10,000，得到全局下界 1997.8084。将局部目标
  下界分别加回原 MPS 作为有效不等式。2 个 worker、约 450.3 秒返回
  `FEASIBLE`，目标 2008.2、下界 2006.1。局部优化日志在
  `doon/components`，加回原模型的日志在 `doon/component-optimize`。
- 在可行值 2008.2 截止下，两部分的修正目标和最多为
  `20082000 - 14498991`。使用另一部分已由 CP-SAT 证明的最小值，
  可推出第一个部分的目标不超过 4582315、第二个部分不超过 1104610。
  把原目标截止值、两个子问题下界和这两个上界同时加入原 MPS。
  `doon_components.py` 从原 MPS 重建子问题并逐字节核对，确保复用的
  下界证书对应同一分解。6 个 worker 在 360.744 秒返回 `FEASIBLE`，
  原 MPS 的全部约束和目标回验通过，目标为 2008.2。本次下界为 2006.3，
  全局下界仍取目标分段给出的 2007.4。日志目录为 `doon/sat-component-upper`。
- 在 448 个择一组上检查时刻阈值。如果一组选项中的若干选择都要求
  `t <= k`，这些选择和 `t > k` 一起至多取一个。反向阈值同理。把
  各组中更强的阈值沿单调链归并到共同阈值，从原模型推导出 40 条
  互斥约束。CP-SAT 预处理后的互斥约束数从 237 增到 257。在同样的
  `[20074,20082]` 目标区间内，两次均用 6 个 worker。原版对照在
  373.044 秒主动结束，改写在 601.670 秒结束，均返回 `FEASIBLE`，
  可行值 2008.2、下界 2007.4。`doon_order_solution.py` 从输出的布尔
  选择恢复受限时刻、无上界时刻和汇报变量，对两份解分别回验了全部原
  MPS 约束。日志在 `threshold-cliques-control` 和 `threshold-cliques`。
- 把改写的整数目标域固定为 `{20074}`，关闭原可行解提示并用含探测
  worker 的组合检查该点。6 个 worker、242.969 秒返回 `UNKNOWN`，
  目标 2007.4 仍待判定。日志在 `exact-20074`。
- 共享计数行 `R0177` 要求两个部分合计 36 个选择。已回验解中两部分
  分别贡献 8 和 28。将第一部分的贡献划为 `[0,7]`、`{8}`、`[9,36]`，
  第二部分取对应补数。按严格改进截止值 2008.1 给各部分的修正成本
  加上界 4581315 和 1103610，再分别最小化修正成本。六次均用 1 个
  worker。第二部分在三段均证明最小成本 1000694，耗时 21.061 至
  43.454 秒。第一部分三段均在约 180.5 秒返回 `UNKNOWN`，其下界低于
  已有的局部最优值 4478399。用已有的局部下界兜底后，三段合并的原
  目标下界取 0.1 网格得到 1997.9。这项分解未改进全局下界 2007.4。
  `doon_component_counts.py` 核对局部模型和已存证书，并验证分段覆盖
  及局部模型的哈希。日志目录为 `doon/count-R0177`。

```sh
trial=build/hard-instance-analysis/doon
docs=ortools/sat/docs/hard_instances
model_file=datasets/selected-cp-sat-hard/mps/neos-2746589-doon.mps
mkdir -p "$trial"
build/bin/solve --solver=glop --num_threads=1 --time_limit=120s --input="$model_file" \
  --dump_response="$trial/root-lp" --dump_format=json
python3 "$docs/doon_clocks.py" "$model_file" "$trial/doon_orders.mzn" \
  --incumbent "$docs/doon_incumbent.csv" --order-only --dual "$trial/root-lp.json"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/doon_orders.fzn" "$trial/doon_orders.mzn"
python3 "$docs/run_experiment.py" "$trial/doon_orders.fzn" "$trial/order-replay" \
  --workers 4 --seconds 900 --parameters='extra_subsolvers:"max_lp" cp_model_probing_level:1'
split_dir="$trial/cp-sat-objective-split-replay"
python3 "$docs/doon_objective_ranges.py" "$trial/doon_orders.fzn" \
  "$trial/order-replay/result.json" "$split_dir" --parts 3
for fzn in "$split_dir"/doon_*.fzn; do
  python3 "$docs/run_experiment.py" "$fzn" "$split_dir/run_${fzn##*/}" \
    --workers 4 --seconds 865 \
    --parameters='num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" cp_model_probing_level:1 use_optimization_hints:false' &
done
wait
parts="$trial/components-replay"
python3 "$docs/doon_components.py" split "$model_file" "$trial/root-lp.json" "$parts"
for i in 1 2; do
  python3 "$docs/run_experiment.py" "$parts/doon_component$i.mps" "$parts/run$i" \
    --workers 1 --seconds 300 --parameters='linearization_level:2'
done
python3 "$docs/doon_components.py" add-bounds "$model_file" "$parts" "$trial/doon_components.mps"
joined=$(python3 "$docs/doon_objective_ranges.py" "$trial/doon_orders.fzn" \
  "$trial/order-replay/result.json" "$trial/sat-lower-replay/checked" --parts 1 --include-incumbent \
  --branch-results "$split_dir"/run_*/result.json)
python3 "$docs/run_experiment.py" "$joined" \
  "$trial/sat-lower-replay/reproduction" --workers 6 --seconds 720 \
  --parameters='num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"objective_shaving_max_lp" subsolvers:"core" cp_model_probing_level:1'
python3 "$docs/doon_components.py" add-bounds "$model_file" "$parts" "$trial/doon_component_caps.mps" \
  --dual "$trial/root-lp.json" --incumbent "$docs/doon_incumbent.csv"
awk -F, 'BEGIN { print "=obj= 2008.2" } { print $1, $2 }' "$docs/doon_incumbent.csv" > "$trial/doon_incumbent.sol"
python3 "$docs/run_experiment.py" "$trial/doon_component_caps.mps" "$trial/sat-caps-replay" \
  --workers 6 --seconds 365 --save-solution --mps-hint "$trial/doon_incumbent.sol" \
  --parameters='extra_subsolvers:"max_lp" cp_model_probing_level:1'
```

```sh
sat_params='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp" subsolvers:"quick_restart" cp_model_probing_level:1'
python3 "$docs/run_experiment.py" "$joined" "$trial/threshold-control-replay" \
  --workers 6 --seconds 605 --parameters="$sat_params"
python3 "$docs/doon_clocks.py" "$model_file" "$trial/doon_threshold_cliques.mzn" \
  --incumbent "$docs/doon_incumbent.csv" --dual "$trial/root-lp.json" --order-only --grouped-thresholds
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/doon_threshold_cliques.fzn" "$trial/doon_threshold_cliques.mzn"
PYTHONPATH="$docs" python3 - "$trial" "$joined" <<'PY'
from pathlib import Path
import sys
from doon_objective_ranges import OBJECTIVE_DOMAIN, with_domain
trial = Path(sys.argv[1])
source = (trial / 'doon_threshold_cliques.fzn').read_text()
certified = OBJECTIVE_DOMAIN.search(Path(sys.argv[2]).read_text())
lo, hi = map(int, certified.groups())
declaration = OBJECTIVE_DOMAIN.search(source)
(trial / 'doon_threshold_cliques_range.fzn').write_text(with_domain(source, declaration, lo, hi))
(trial / 'doon_exact_low.fzn').write_text(with_domain(source, declaration, lo, lo))
PY
python3 "$docs/run_experiment.py" "$trial/doon_threshold_cliques_range.fzn" "$trial/cliques-replay" \
  --workers 6 --seconds 605 --parameters="$sat_params"
python3 "$docs/doon_order_solution.py" "$model_file" \
  "$trial/cliques-replay/doon_threshold_cliques_range.fzn.log" "$trial/cliques-replay/original.csv"
python3 "$docs/run_experiment.py" "$trial/doon_exact_low.fzn" "$trial/single-cost-replay" \
  --workers 6 --seconds 245 \
  --parameters='num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"no_lp" subsolvers:"quick_restart" subsolvers:"probing" cp_model_probing_level:1 use_optimization_hints:false'
count_trial="$trial/count-R0177-replay"
python3 "$docs/doon_component_counts.py" build "$model_file" "$trial/root-lp.json" \
  "$docs/doon_incumbent.csv" "$parts" R0177 "$count_trial"
for mps in "$count_trial"/*.mps; do
  python3 "$docs/run_experiment.py" "$mps" "${mps%.mps}" --workers 1 --seconds 185 \
    --parameters='linearization_level:2 cp_model_probing_level:1' &
done
wait
python3 "$docs/doon_component_counts.py" summarize "$count_trial"
```

## rail02

- 原 MPS 是轨道分配问题，有 270,869 个二元变量、93,088 条等式及
  2,703 条不等式。39,084 条等式是两列相等，41 条等式的右端非零。
  只去掉不等式时，行列图仍是一个连通分量。
  [MIPLIB 条目](https://miplib.zib.de/instance_details_rail02.html)
- 原模型在长跑中停在预处理。将 CP-SAT 的 presolve 迭代数限为 1，
  关闭探测并加入 `max_lp` 后，4 个 worker 约 4.8 秒给出第一个下界，
  38.31 秒将下界收紧到 −365.175384，最终 `UNKNOWN`。外层耗时
  190.572 秒，求解器记录 1115.76 秒。日志在 `rail02/limited-presolve`。
- OR-Tools 的 SCIP 入口用 2 个 worker 返回 `MPSOLVER_NOT_SOLVED`，
  未访问搜索节点。配置的时间上限为 550 秒，SCIP 日志记录约 985 秒。
  日志在 `rail02/scip`。
- HiGHS 对照用 2 个 worker，内部计时 240.03 秒、入口计时 254.8 秒，
  返回 `MPSOLVER_NOT_SOLVED`。在根节点执行了 257,915 次 LP 迭代，
  没有找到可行解。日志在 `rail02/highs`。

```sh
trial=build/hard-instance-analysis/rail02
python3 ortools/sat/docs/hard_instances/run_experiment.py \
  datasets/selected-cp-sat-hard/mps/rail02.mps "$trial/presolve-replay" \
  --workers 4 --seconds 600 --save-solution \
  --parameters='cp_model_probing_level:0 max_presolve_iterations:1 extra_subsolvers:"max_lp"'
```

## supportcase6

- 原 MPS 有 130,051 个二元变量、一个非负整数和 771 条等式。原模型
  的 CP-SAT 长跑没有开始搜索。MPS 中的第 `c770` 行将 715 个二元
  变量的和记为 `I130051(1)`，这些变量的目标系数均至少为 10,000。
  其他目标系数均非负。[MIPLIB 条目](https://miplib.zib.de/instance_details_supportcase6.html)
- 原模型的 GLOP 对偶值重算后给出 45090.73216346308 的下界。将
  约化成本大于 4000 的列暂置为零，留下 53,117 列。这个模型的
  2-worker CP-SAT 在 295.620 秒返回 `FEASIBLE`，目标
  51929.18263338294。1-worker SCIP 在 240.8 秒得到另一份可行解，
  按原 MPS 的列值、771 条等式和成本回验为 51963.2362424107700625。
- 单独最小化 `I130051(1)` 的 LP 对偶证书给出下界大于 4.29752。
  整数解至少选 5 个昂贵列，选 6 个的目标至少为 60000。因已有
  51963.2362424107700625 的可行解，只需优化恰好选 5 个的分支。
  将每个昂贵列的成本减 10000，并从等式中代入计数 5。此后的模型
  目标加回 50000 即为原 MPS 目标。
- 固定计数后的 GLOP 对偶证书下界为 1891.35271483046927840。对
  任一被删列，其约化成本超过 72，使选中该列的原目标严格大于
  51963.35271483046927840。该值高于回验的可行值，留下的
  64,199 列包含原最优解。4 个 worker、23.852 秒返回 `OPTIMAL`，
  目标和下界均为 1906.477370251783。导出列值，重建计数为 5，检查
  全部原等式及变量域，原目标精确为 **51906.4773702517833695**。
- 另用纯整数目标验证这份解。任一更优解至少要放弃当前 37 个已选列中的一个，
  因为增加列的成本非负。将净成本逐项放大 `10^8` 向下取整，任何
  更优解的整数目标都小于等于 190647737025。4 个 worker、38.255 秒
  证明竞争解的最小整数目标是 190674228197。该次缩放因子为 1、误差
  为 0，整数界排除了原目标中的任何严格改进。相同整数模型复跑用时
  40.257 秒，得到同一界。
- 将相同的整数截止值写入约束、改为可行性问题的对照，在 4 个 worker、
  295.620 秒后返回 `UNKNOWN`。日志在 `audit-run`，对应 `audit --feasibility`。
- 日志目录为 `supportcase6-reduced-cost`，CP-SAT 的两个优化结果在
  `window4000-run` 和 `count5-reduced-run`，整数证明在
  `integer-contender-run`。GLOP 生成对偶值，脚本
  用输入 MPS 的十进制系数重算下界和删列阈值。SCIP 仅用于提供回验
  的可行解，最终优化由 CP-SAT 完成。复跑时可直接回验随附的稀疏
  可行解 `supportcase6_incumbent.csv`，省去生成该解的前三条命令。

```sh
trial=build/hard-instance-analysis/supportcase6-reduced-cost
docs=ortools/sat/docs/hard_instances
model_file=datasets/selected-cp-sat-hard/mps/supportcase6.mps
script="$docs/supportcase6_restrict.py"
mkdir -p "$trial"
build/bin/solve --solver=glop --num_threads=1 --time_limit=90s --input="$model_file" \
  --dump_response="$trial/lp" --dump_format=json
python3 "$script" restrict "$model_file" "$trial/lp.json" \
  "$trial/supportcase6_window4000.mps" --window 4000
build/bin/solve --solver=scip --num_threads=1 --time_limit=240s \
  --input="$trial/supportcase6_window4000.mps" --output_csv="$trial/scip_restricted.csv"
python3 "$script" verify "$model_file" "$docs/supportcase6_incumbent.csv"
python3 "$script" count-model "$model_file" "$trial/count_certifiable.mps"
build/bin/solve --solver=glop --num_threads=1 --time_limit=30s \
  --input="$trial/count_certifiable.mps" --dump_response="$trial/count" --dump_format=json
python3 "$script" certify "$trial/count_certifiable.mps" "$trial/count.json"
python3 "$script" count-model "$model_file" "$trial/count5_net.mps" --fixed-count 5
build/bin/solve --solver=glop --num_threads=1 --time_limit=30s \
  --input="$trial/count5_net.mps" --dump_response="$trial/count5" --dump_format=json
# Window 72 is sufficient for the verified 51963.2362424107700625 incumbent.
python3 "$script" restrict "$trial/count5_net.mps" "$trial/count5.json" \
  "$trial/supportcase6_count5_reduced.mps" --window 72
python3 "$docs/run_experiment.py" "$trial/supportcase6_count5_reduced.mps" "$trial/count5-replay" \
  --workers 4 --seconds 900 --save-solution \
  --parameters='extra_subsolvers:"max_lp" cp_model_probing_level:1 mip_wanted_precision:1e-9 absolute_gap_limit:0'
python3 "$script" verify "$model_file" "$trial/count5-replay/solution.csv"
python3 "$script" audit "$trial/supportcase6_count5_reduced.mps" \
  "$trial/count5-replay/solution.csv" "$trial/supportcase6_contender.mps"
python3 "$docs/run_experiment.py" "$trial/supportcase6_contender.mps" "$trial/contender-replay" \
  --workers 4 --seconds 300 \
  --parameters='extra_subsolvers:"max_lp" cp_model_probing_level:1 absolute_gap_limit:0 only_solve_ip:true'
```

## 1HZ5.12p.19aa.usingEref_self

- 输入是一个加权 CSP。12 个变量各有 198 个初始取值，目标由 12 个
  一元表和 66 个二元表的费用求和。原始二元表合计 2,587,464 组元组。
  初筛返回 `UNKNOWN`，原模型的长跑得到目标 3384、下界 3250。
  [原模型与数据](https://github.com/MiniZinc/mzn-challenge/tree/7639931e89b6b8bba48ef129d52fba866bc36702/2025/proteindesign12)
- 初次预处理把二元表行列最小值投影到一元表，再按可行值 3382
  过滤取值和二元元组。过滤后保留 500,664 组二元元组，该试验返回
  `FEASIBLE`，目标 3382、下界 3359。包装器耗时为 1245.345 秒，
  求解器记录为 2128.59 秒。日志在 `wcsp-reduction/filtered-run/filtered.fzn.log`。
- `wcsp_cost_diffusion.cc` 精确重分配一元成本和各相邻二元表的行
  最小值。每次重分配保持任意原赋值的总成本，再从各表抽出公共最小值。
  由剩余成本的非负性计算单值和二元组的条件下界，删除不能达到已核验
  可行值 3382 的候选。常数下界升到 3379，二元表只保留 31,825 组
  元组。全部算术采用放大 64 倍的整数，回写模型的目标仍为原始成本。
- 预处理复现用时 2.190 秒。CP-SAT 用 4 个 worker，首跑 1.093 秒，
  复跑 1.253 秒，均返回 `OPTIMAL`，目标和界都是 3382。将最终赋值映射
  回输入域，逐个重新计算 12 个一元成本和 66 个二元成本，总和为 3382。
  日志在 `wcsp-reduction/diffused-run/diffused.fzn.log` 及 `wcsp-reduction/replay/reproduced.fzn.log`。

```sh
trial=build/hard-instance-analysis/wcsp-reduction
docs=ortools/sat/docs/hard_instances
data="$challenge/2025/proteindesign12/1HZ5.12p.19aa.usingEref_self.dzn"
mkdir -p "$trial"
c++ -std=c++20 -O3 "$docs/wcsp_cost_diffusion.cc" -o "$trial/wcsp_cost_diffusion"
"$trial/wcsp_cost_diffusion" "$data" "$trial/reduced.mzn" "$trial/value_mapping.txt"
minizinc --solver com.google.ortools.sat --compile --no-output-ozn \
  --output-fzn-to-file "$trial/reduced.fzn" "$trial/reduced.mzn"
python3 "$docs/run_experiment.py" "$trial/reduced.fzn" "$trial/cost-diffusion-replay" \
  --workers 4 --parameters='extra_subsolvers:"max_lp" cp_model_probing_level:1'
python3 "$docs/wcsp_verify.py" "$data" "$trial/value_mapping.txt" \
  "$trial/cost-diffusion-replay/reduced.fzn.log"
```
