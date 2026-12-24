"""Check and summarize a CP-SAT symmetry matrix. Uses only the standard library."""

import argparse
import csv
import json
import math
from collections import defaultdict
from pathlib import Path


CORE = ("Baseline", "NoSym", "Ref", "RefNoSym")
MODES = CORE + ("Fix", "Lex")
WITNESS = {"FEASIBLE", "OPTIMAL"}
PROVED = {"INFEASIBLE", "OPTIMAL"}
STATS = ("wall", "solve_s", "dtime", "conflicts", "rss_mib", "ref_s",
         "builtin_s", "parse_s", "convert_s", "vars", "cts", "gens", "fixes",
         "lex", "aux")
IDENTITY = ("sha256", "proto_sha256", "vars", "cts", "sense")
STATUS = {"OPTIMAL": "O", "INFEASIBLE": "I", "FEASIBLE": "F", "UNKNOWN": "U"}


def load(path):
    groups = defaultdict(dict)
    models = {}
    with path.open(encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            r = json.loads(line)
            key = r["file"], r["seed"]
            mode = r["mode"]
            label = f"line {line_no}, {key}, {mode}"
            if mode not in MODES or mode in groups[key]:
                raise ValueError(f"{label}: unknown or duplicate mode")
            if r["sense"] not in ("min", "max", "sat") or r["status"] not in STATUS:
                raise ValueError(f"{label}: invalid sense/status {r['sense']}/{r['status']}")
            if not r["sha256"] or not r["proto_sha256"]:
                raise ValueError(f"{label}: missing hash")
            identity = tuple(r[f] for f in IDENTITY)
            if models.setdefault(r["file"], identity) != identity:
                raise ValueError(f"{label}: inconsistent original model {IDENTITY}")
            for name in STATS + ("objective", "bound"):
                value = r[name]
                if name not in STATS and value is None:
                    continue
                if not math.isfinite(value) or (name in STATS and value < 0):
                    raise ValueError(f"{label}: invalid {name}={value}")
            if r["status"] in WITNESS:
                if r["checked"] is not True:
                    raise ValueError(f"{label}: original witness check failed")
                if r["sense"] != "sat" and r["objective"] is None:
                    raise ValueError(f"{label}: missing incumbent")
            groups[key][mode] = r
    if not groups:
        raise ValueError("empty matrix")
    config = json.loads(path.with_name("config.json").read_text())
    expected = {(file, seed) for file in config["files"] for seed in config["seeds"]}
    if expected != set(groups):
        raise ValueError("file/seed roster differs from config.json")
    for key, runs in groups.items():
        if set(runs) != set(config["modes"]):
            raise ValueError(f"{key}: modes differ from config.json")
        for mode, r in runs.items():
            if config["workers"] and r["workers"] != config["workers"]:
                raise ValueError(f"{key}: unexpected worker count")
            disabled = mode in ("NoSym", "RefNoSym")
            if r["symmetry_level"] != (0 if disabled else 2):
                raise ValueError(f"{key}: unexpected symmetry level")
            if disabled and (r["builtin_s"] or r["builtin_gens"]):
                raise ValueError(f"{key}: unexpected native symmetry activity")
            if mode in ("Baseline", "NoSym") and r["reason"] != "off":
                raise ValueError(f"{key}: unexpected side pass")
    seeds = sorted({seed for _, seed in groups})
    for file in models:
        for seed in seeds:
            missing = set(CORE) - groups.get((file, seed), {}).keys()
            if missing:
                raise ValueError(f"{file}, seed {seed}: missing {sorted(missing)}")
    return groups


def cmp(a, b):
    # Avoid any relative tolerance that could hide a unit change at large scale.
    return 0 if abs(a - b) <= 1e-7 else (1 if a > b else -1)


def objective(r):
    if r["sense"] != "sat" and r["status"] in WITNESS:
        return r["objective"]
    return None


def bound(r):
    if r["sense"] != "sat" and r["status"] != "INFEASIBLE":
        return r["bound"]
    return None


def contradictions(groups):
    """Test every mode and seed against all others, including its own bound."""
    by_file = defaultdict(list)
    for (file, _), runs in groups.items():
        by_file[file].extend(runs.values())
    issues = {}
    for file, rows in by_file.items():
        if any(r["status"] == "INFEASIBLE" for r in rows) and any(
                r["status"] in WITNESS for r in rows):
            issues[file] = "不可行结论与已验证的可行解冲突"
        sign = 1 if rows[0]["sense"] == "min" else -1
        values = [sign * objective(r) for r in rows if objective(r) is not None]
        if not values:
            continue
        best = min(values)
        if any(cmp(sign * objective(r), best) > 0 for r in rows
               if r["status"] == "OPTIMAL"):
            issues[file] = "已报最优值劣于已验证的解"
        if any(cmp(sign * bound(r), best) > 0 for r in rows if bound(r) is not None):
            issues[file] = "已报界越过已验证的解"
    return issues


def change(base, new, direction):
    if base is None:
        return "na" if new is None else "gained"
    if new is None:
        return "lost"
    return ("better", "equal", "worse")[1 + direction * cmp(new, base)]


def pair(a, b, issue):
    direction = -1 if a["sense"] == "max" else 1
    primal = change(objective(a), objective(b), direction)
    dual = change(bound(a), bound(b), -direction)
    same = a["status"] == b["status"]
    p = dict(file=a["file"], seed=a["seed"], sense=a["sense"],
             base=a["mode"], candidate=b["mode"], status_diff=int(not same),
             both_proved=int(same and a["status"] in PROVED and not issue),
             objective_change=primal, bound_change=dual, file_issue=issue,
             gate_ok=int(same and not issue and primal not in ("lost", "worse")
                         and dual not in ("lost", "worse")))
    for side, r in (("base", a), ("candidate", b)):
        p[side + "_objective"] = objective(r)
        p[side + "_bound"] = bound(r)
        for field in ("status", "wall", "solve_s", "dtime", "conflicts", "rss_mib",
                      "builtin_s", "ref_s", "gens", "fixes", "lex", "aux", "reason"):
            p[side + "_" + field] = r[field]
    return p


def sgm(values):
    return math.expm1(math.fsum(math.log1p(v) for v in values) / len(values))


def result(r):
    status = STATUS[r["status"]]
    if r["sense"] == "sat" or status == "I":
        return status

    def fmt(v):
        return "—" if v is None else str(v).removesuffix(".0")

    return f"{status} {fmt(objective(r))}/{fmt(bound(r))}"


def paired_sgm(ps, metric):
    if not ps:
        return "—"
    return " / ".join(f"{sgm([p[side + '_' + metric] for p in ps]):.5g}"
                      for side in ("base", "candidate"))


def summary(groups, issues, pairs):
    seeds = sorted({seed for _, seed in groups})
    files = sorted({file for file, _ in groups})
    rows = [r for runs in groups.values() for r in runs.values()]
    checks = sum(r["status"] in WITNESS for r in rows)
    passed = not issues and all(p["gate_ok"] for p in pairs
                                if p["candidate"] in ("Ref", "RefNoSym"))
    lines = [
        "# CP-SAT 对称性实验",
        "",
        f"**Ref 与 RefNoSym 的严格验收{'通过' if passed else '未通过'}。** "
        f"{len(files)} 个模型，种子 {', '.join(map(str, seeds))}，共 {len(rows)} 次运行。"
        f"四组记录完整。每个算例的输入文件哈希、旁路前的模型哈希、规模和方向均在各次运行间一致。"
        f"已复核 {checks} 个可行解。跨模式及种子的结论冲突涉及 {len(issues)} 个模型。",
        *[f"\n- `{file}` {why}" for file, why in issues.items()],
        "",
        "## 同一模型、同一种子的对照",
        "",
        "严格验收要求状态逐字一致，已有可行目标和有效界均不丢失或变差，且不存在结论冲突。"
        "最小化比较更小的解和更大的界，最大化反向。数值绝对容差为 1e-7。"
        "双方都缺失的指标不参与数值比较。状态变化含限时差异及改进，不能直接视为数学矛盾。"
        "两端都未决也无法证明等价。NoSym、Fix、Lex 只作对照。",
        "",
        "| 对照 → 候选 | 配对 | 状态不同 | 解变差 / 丢失 | 界变差 / 丢失 | 未通过 | 双方已证 | 已证墙钟 SGM (s) | 已证确定性 SGM |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for a, b in dict.fromkeys((p["base"], p["candidate"]) for p in pairs):
        ps = [p for p in pairs if (p["base"], p["candidate"]) == (a, b)]
        proved = [p for p in ps if p["both_proved"]]
        counts = [" / ".join(str(sum(p[field] == value for p in ps))
                             for value in ("worse", "lost"))
                  for field in ("objective_change", "bound_change")]
        lines.append(f"| {a} → {b} | {len(ps)} | {sum(p['status_diff'] for p in ps)} "
                     f"| {counts[0]} | {counts[1]} | {sum(not p['gate_ok'] for p in ps)} "
                     f"| {len(proved)} | {paired_sgm(proved, 'wall')} "
                     f"| {paired_sgm(proved, 'dtime')} |")
    lines.extend([
        "",
        "## 运行成本",
        "",
        "SGM 使用 exp(mean(log(1+x)))−1，墙钟平移 1 秒，确定性时间平移 1 单位。"
        "下表包含限时运行，四个主组使用相同样本。上表只对双方均 O 或均 I 且无冲突的配对计算 SGM，按对照 / 候选显示。"
        "限时运行较短不代表更快完成。墙钟覆盖进程全程，确定性时间和冲突来自 CP-SAT 响应。"
        "旁路时间含整个处理过程，内置时间仅为原生日志中的检测时间。RSS 为各次峰值的最大值。"
        "生效次数按至少一次固定或字典序约束计。",
        "",
        "| 模式 | 次数 | O / I / F / U | 生效 | 墙钟 SGM (s) | 求解 SGM (s) | 确定性 SGM | 冲突总数 | 旁路合计 (s) | 内置检测合计 (s) | RSS (MiB) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for mode in MODES:
        runs = [r for r in rows if r["mode"] == mode]
        if not runs:
            continue
        counts = " / ".join(str(sum(r["status"] == s for r in runs)) for s in STATUS)
        active = sum(bool(r["fixes"] or r["lex"]) for r in runs)
        gm = " | ".join(f"{sgm([r[k] for r in runs]):.5g}"
                        for k in ("wall", "solve_s", "dtime"))
        lines.append(f"| {mode} | {len(runs)} | {counts} | {active} | {gm} "
                     f"| {sum(r['conflicts'] for r in runs)} | {sum(r['ref_s'] for r in runs):.5g} "
                     f"| {sum(r['builtin_s'] for r in runs):.5g} "
                     f"| {max(r['rss_mib'] for r in runs):.1f} |")
    lines.extend([
        "",
        f"## 逐例结果，种子 {seeds[0]}",
        "",
        "采用 Baseline 的原始 CP 变量数、约束数及解析、转换耗时。O 表示 OPTIMAL，"
        "纯可行模型中表示找到解。I 表示 INFEASIBLE，F 表示 FEASIBLE，U 表示 UNKNOWN。"
        "优化项按状态、当前解 / 界显示。破折号表示缺失或不适用。其余种子和诊断见 [pairs.csv](pairs.csv)。",
        "",
        "| 文件 | 方向 | 变量 / 约束 | 解析 / 转换 (ms) | Baseline | NoSym | Ref | RefNoSym |",
        "|---|---|---:|---:|---|---|---|---|",
    ])
    for file in files:
        runs = groups[file, seeds[0]]
        r = runs["Baseline"]
        cells = " | ".join(result(runs[m]) for m in CORE)
        lines.append(f"| `{file}` | {r['sense']} | {r['vars']} / {r['cts']} "
                     f"| {1000*r['parse_s']:.3g} / {1000*r['convert_s']:.3g} | {cells} |")
    lines.extend([
        "",
        "## 旁路覆盖与成本",
        "",
        "按模型汇总 Ref，耗时是跨种子的算术平均值。生成元列为旁路保留的数量，"
        "星号表示达到预算或截断。固定数包括置真与置假。原生生成元按 Baseline / Ref "
        "的首个种子显示，累加日志中多轮检测，可能重复。固定身份的变量仍可参与搜索。",
        "",
        "| 文件 | 固定身份 | 生成元 | 固定数 | lex 条数 | 辅助量 | 旁路 ms | 原生生成元 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for file in files:
        refs = [groups[file, s]["Ref"] for s in seeds]
        r = refs[0]
        base = groups[file, seeds[0]]["Baseline"]
        ms = 1000 * sum(x["ref_s"] for x in refs) / len(refs)
        limited = "＊" if r["limited"] else ""
        lines.append(f"| `{file}` | {r['pinned']} | {r['gens']}{limited} | "
                     f"{r['fixes']} | {r['lex']} | {r['aux']} | {ms:.3f} | "
                     f"{base['builtin_gens']} / {r['builtin_gens']} |")
    return "\n".join(lines) + "\n", passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--strict", action="store_true", help="exit 1 on Ref gate failures")
    args = parser.parse_args()
    path = args.directory
    try:
        groups = load(path / "results.jsonl")
    except (KeyError, TypeError, ValueError, OSError) as e:
        parser.error(str(e))
    issues = contradictions(groups)
    comparisons = (("Baseline", "NoSym"), ("Baseline", "Ref"),
                   ("NoSym", "RefNoSym"), ("Baseline", "RefNoSym"),
                   ("Baseline", "Fix"), ("Baseline", "Lex"))
    pairs = [pair(runs[a], runs[b], issues.get(file, ""))
             for (file, _), runs in sorted(groups.items())
             for a, b in comparisons if b in runs]
    report, passed = summary(groups, issues, pairs)
    with (path / "pairs.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=pairs[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(pairs)
    (path / "summary.md").write_text(report, encoding="utf-8")
    return 2 if issues else int(args.strict and not passed)


if __name__ == "__main__":
    raise SystemExit(main())
