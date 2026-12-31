# 复用轨道，减少稳定子构造的开销

基于 [8c930038cd](https://github.com/heliotrope21/or-tools/commit/8c930038cd50e2f78e5fd16c0c1cb43d741a5258) 的 OR-Tools 本地后续实验。沿用 CP-SAT 原生检测、默认关闭的两个独立开关及固定 FZN。根据 [Issue #2](https://github.com/heliotrope21/or-tools/issues/2) 对结构固定的反馈，单独比较稳定子、行列和组合模式。所有数字均来自本机 OR-Tools。

**建议保留轨道复用，暂时维持 AUTO 2.0 的选择条件及默认关闭设置。** 34 个触发模型上的结构处理累计耗时减少 55.6%。完整求解的时间变化很小。直接扩大结构固定的使用范围，会再次遇到目标和界退化。

## 机制和边界

[稳定子构造](../../../ortools/sat/symmetry_util.cc)先按原顺序检查含重复项的支撑长度。调用方已计算出当前生成元的轨道。轨道向量长度不超过总支撑项数时，按变量索引扫描所有非单点轨道，就能得到与原来排序去重相同的支撑集。稀疏输入仍在支撑集上排序。每轮都在新生成元上重算轨道。

设支撑并集大小为 n，生成元数为 k，主元轨道长度为 m。原实现构造完整代表置换表需要 n × k × m 的像预算。现在超过 262144 时可以在分配表前走相同的回退路径。恰好等于限额时仍允许继续，生成元数的上限仍为 64。没有增加固定规则或调整 AUTO 阈值。

[诊断](results/structural/diagnostics.csv)中的 `auto_steps` 统计所选计划实际调用稳定子构造的次数，`auto_limited` 给出受像数或生成元预算限制的轮次，从 1 开始。短横线表示没有受限轮次，空白表示未观测。仅保留安全子群仍可继续固定。受限计数包括原有回退，无法单凭计数认定某轮提前退出。独立重试使用 `auto_retry_steps` 和 `auto_retry_limited`。选中的重试在最终计划中只计一次，是否写入以实际固定为准。旧 JSONL 中的 `fallback` 仅对应早期 G 补丁发出的策略重试事件，与这里的构造预算无关。

## 新旧版本对照

[原始配对](results/replay/pairs.csv) · [耗时汇总](results/replay/metrics.csv) · [构建指纹](results/replay/config.json)

本地保存上次构建的库和运行器，重新编译后交替运行两个版本。两份运行器可执行文件的 SHA-256 相同，核心库不同。关闭诊断，单 worker 串行，0.5 dt，60 秒上限。S 取[原始结构筛查](../results/structural/screen/results.jsonl)里所有实际提交稳定子固定的 34 例，每例种子 1。E 取 AUTO 2.0 命中的两个 MPS，各用种子 4 到 11。

| 模式和样本 | 配对 | 结构处理毫秒，旧 → 新 | 端到端秒，旧 → 新 |
|---|---:|---:|---:|
| S，34 例合计 | 34 | 111.981 → 49.741 | 18.321 → 18.172 |
| E，graph20-20-1rand 中位数 | 8 | 1.347 → 0.427 | 0.2307 → 0.2313 |
| E，neos-933966 中位数 | 8 | 4.414 → 2.452 | 0.4747 → 0.4755 |

50 对的模型指纹、每轮固定数、预处理后规模、状态、目标、界、确定性时间、冲突、分支和 LP 迭代均匹配。没有记录全部被固定变量的编号或逐节点搜索轨迹。结构处理时间覆盖整条结构规则，包含候选收集和固定，不能视作完整对称检测或求解耗时。

## 六组结构固定对照

[9 例清单](structural.txt) · [逐例比较](results/structural/pairs.csv) · [汇总](results/structural/metrics.csv) · [所有相对退化](results/structural/regressions.csv)

固定集中 AUTO 2.0 实际触发的全部 7 例，加上 cod105 和额外的团队分配 FZN 风险样本。这是定向复测。关掉 Lex，单 worker，种子 1–3，2 dt，上限 60 秒，四个并发任务。下表每组 27 次，按每个模型和种子配对。改善和退化按状态、可行目标、有效界中任一项改变统计，允许同一对同时改善和退化。

| 模式 | 实际触发模型 | 已证明 | 相对 A 改善 | 相对 A 退化 | 冲突合计 |
|---|---:|---:|---:|---:|---:|
| A 默认 | 0 | 12 | — | — | 137622 |
| S 稳定子 | 9 | 12 | 6 | 5 | 178678 |
| R 行列固定 | 3 | 12 | 4 | 5 | 165236 |
| J 组合 | 9 | 12 | 5 | 5 | 165815 |
| D AUTO 1.0 | 7 | 12 | 2 | 2 | 138234 |
| E AUTO 2.0 | 7 | 12 | 3 | 0 | 178688 |

- graph20 的目标均为 −9。E 和 S 的下界为 −21，R 和 J 为 −22，A 和 D 为 −37。E 对 A 的三个改善全来自这个模型，同时冲突合计从 41686 增加到 82135。
- cod105 在 S、R、J 三组中下界均由 −13 退到 −18。D 和 E 保留原生传播，界保持 −13。此预算内未找到可行解。
- 最大化样本 team-assignment-data3_5_31 中，R 在种子 2 丢失首解。D 在种子 1 的上界变差，种子 2 的可行目标变差。E 保留默认处理，三个种子的目标与上界都复现 A。相对 D，E 在种子 1 和 3 也放弃了部分改进，仍有两对退化。
- E 实际触发的 7 个模型里有 5 个发生预算受限。种子 1 的 46 次稳定子构造中有 29 次受限。graph20 用 7 次受限构造完成 8 轮共 260 个固定。最后一轮无需再构造稳定子。受限次数多本身不足以决定是否放弃固定。

## 固定集回归

[逐版本比较](results/orbit_screen/versions.csv) · [A/F 统计](results/orbit_screen/metrics.csv) · [触发详情](results/orbit_screen/diagnostics.csv) · [119 项原生测试](results/structural/tests.log)

沿用 CP-SAT2027 的 100 个固定 FZN 和 98 个 MPS，沿用原筛查规则排除两个密码分析模型。A 为默认，F 为同时启用 Adaptive Lex 2.0 与 AUTO 2.0。单 worker，种子 1，0.5 dt，上限 60 秒，六任务并发。两组 396 次的模型指纹、固定数量及所核验的搜索统计与原 symmetry 2.0 归档全部匹配。

F 命中 4 个 Lex、7 个结构固定模型，相对 A 的证明数从 29 增到 31。两个 no-ip 新增不可行证明，graph20 和 neos-933966 改善下界。这四项改善在原 2.0 中已经存在。65 对有解目标相同，118 对均缺失。有效界有 158 对相同、2 对改善、23 对均缺失。未观察到状态、目标或界退化。两组端到端 SGM（平移 1 秒）分别为 1.05815 和 1.05803 秒。仅比较共同证明的 29 对，分别为 0.28218 和 0.28376 秒。短预算结果不能保证长时间或并行搜索下没有退化。

## 复现

从仓库根目录运行。按[编译说明](reproduce.md)分别构建原 8c930038cd 和当前工作树，使用独立构建目录。以下 `old` 和 `new` 指向各自的构建目录，需包含运行器、生成的 holdout_runner.cc 及动态库。保留两版各自的动态库加载路径。归档在 macOS 上使用 DYLD_LIBRARY_PATH 指向对应的 lib 目录。

```bash
set -eu
p=experiments/satsuma_ref/symmetry_v2
out="$(mktemp -d)"
python3 -B "$p/run_v2.py" --build "$new" --list "$p/structural.txt" \
  --arms ASRJDE --seeds 1,2,3 --dt 2 --jobs 4 --out "$out/structural"
python3 -B "$p/replay_stabilizer.py" --base "$old" --build "$new" --out "$out/replay"
python3 -B "$p/run_v2.py" --build "$new" --arms AF --jobs 6 --out "$out/orbit_screen"
python3 -B "$p/validate_orbits.py" --out "$out" --base "$old" --build "$new"
```

核验已保存的结果只需运行 `python3 -B experiments/satsuma_ref/symmetry_v2/validate_orbits.py`。它会检查新归档的构建指纹、旧库与原始筛查的关联、对照组完整性、固定输入哈希和跨批次解与界的一致性。
