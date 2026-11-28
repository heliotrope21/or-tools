# CP-SAT 难例逐例记录

算例来自本地 `datasets/selected-cp-sat-hard`。每个试验最多 12 个
worker 和 1800 秒总墙钟时间。初筛使用 OR-Tools `777f666402`、
8 个 worker、20 秒求解预算。FlatZinc 使用自由搜索，MPS 通过
`solve --solver=sat`。目标值和界来自本次求解日志。算例的公开参考值
只用于比较。未完成的算例保留其实际状态与界。

本地日志目录为 `build/hard-instance-analysis`。逐例结果表记录在
[`screening.json`](screening.json)。后续尝试及其命令记录在相应小节。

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
  求解约 1.50 秒，返回 `OPTIMAL`，目标和界均为 0。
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
