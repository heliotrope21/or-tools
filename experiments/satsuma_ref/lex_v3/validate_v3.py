"""Audit all native V3 arms, including unchanged AUTO selection and past controls."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from bench_v3 import (DESIGN, HERE, NEW, binaries, check_model, fingerprint, inputs,
                      protocol, verified_path, verify)
from audit_v2 import arm_stats, diagnostics, read, save
from native_report import SEARCH, pair, summary

PREVIOUS = HERE.parent / "symmetry_v2/results/orbit_screen/results.jsonl"
EXTRA = ("proto_sha256", "sha256", "checked", "pre_vars", "pre_cts",
         "native_lex", "stab_fixed", "matrix_fixed", "rounds_detail")
PAIRS = ("CA", "EA", "FA", "GA", "HA", "IA", "KA", "HF", "KF", "KH", "GC",
         "IC", "IG", "FC", "HG", "KI")
FIELDS = ("suite", "name", "seed", "arm", "sense", "status", "objective", "bound",
          "checked", "vars", "cts", "pre_vars", "pre_cts", "native_lex", "stab_fixed",
          "matrix_fixed", "native_s", "structural_s", "builtin_s", "parse_s", "convert_s",
          "wall_s", "solve_s", "dtime", "conflicts", "branches", "lp_iterations", "rss_mib")
AUTO = ("stab_fixed", "matrix_fixed", "rounds_detail", "matrix_axes")


def compare_runs(a, b):
    return [k for k in (*SEARCH, *EXTRA) if a[k] != b[k]]


def check_auto(a, b):
    def decisions(r):
        return [x for x in r["events"] if x.startswith("[AutoDiag]")]
    if any(a[k] != b[k] for k in AUTO) or decisions(a) != decisions(b):
        raise ValueError(f"AUTO decision changed for {a['name']} {a['arm']} {b['arm']}")


def validate(folder, suites, build):
    prior = {(r["name"], r["arm"]): r for r in read(PREVIOUS)}
    batches = defaultdict(list)
    details, triggers, pairs, metrics, controls, arm_rows = [], [], [], [], [], []
    expected = binaries(build) if build else None
    for suite in suites:
        entries = inputs(suite)
        data = folder / suite
        cfg = json.loads((data / "config.json").read_text())
        if expected is None:
            expected = cfg["binaries"]
        if (any(cfg[k] != v for k, v in protocol(suite, entries).items())
                or cfg["binaries"] != expected or cfg["sources"] != fingerprint()
                or cfg["jobs"] < 1 or (suite == "proof" and cfg["jobs"] != 1)):
            raise ValueError(f"Unexpected protocol or build in {suite}")
        runs = read(data / "results.jsonl")
        by_key = {(r["name"], r["seed"], r["arm"]): r for r in runs}
        if (len(runs) != len(by_key) or set(by_key) != {
                (e["name"], seed, a) for e in entries for seed in cfg["seeds"] for a in cfg["modes"]}):
            raise ValueError(f"Incomplete or duplicate rows in {suite}")
        grouped = defaultdict(list)
        tests = defaultdict(list)
        for e in entries:
            name = e["name"]
            verified_path(e)
            for seed in cfg["seeds"]:
                arms = {a: by_key[name, seed, a] for a in cfg["modes"]}
                for a, r in arms.items():
                    verify(r, e, cfg)
                    batches[name].append(r)
                    details.append(dict({k: r[k] for k in FIELDS}, limit_dt=cfg["dt"],
                                        overshoot_dt=max(0, r["dtime"] - cfg["dt"])))
                    diag = diagnostics(r)
                    r.update({k: diag[k] for k in ("active", "lex_commit", "auto_commit")})
                    if cfg["trace"]:
                        triggers.append(diag)
                        if r["native_lex"] and r["sense"] != "sat":
                            if (diag.get("lex_kind") != "integer" or diag["sym_native"] != "0"
                                    or diag["sym_cols"] != "2" or diag["sym_rows"] != diag["sym_ints"]
                                    or r["native_lex"] != 1):
                                raise ValueError(f"Unexpected objective activation {name}")
                        if diag.get("lex_kind") == "residual" and (
                                r["sense"] != "sat" or int(diag["sym_propagation"]) < 1
                                or diag["sym_propagation"] != diag["sym_native"]):
                            raise ValueError(f"Missing native propagation in {name}")
                    for label in ("all", name):
                        grouped[label, a].append(r)
                for a in ("H", "K"):
                    if a in arms:
                        check_auto(arms["F"], arms[a])
                if suite == "screen":
                    # V3 only changes satisfaction. With-objective must match
                    # V3 on every satisfaction case. Verify the old controls
                    # against 9ae3b3cce8 independently of any speed claim.
                    for a in ("A", "F"):
                        diff = compare_runs(prior[name, a], arms[a])
                        if diff:
                            raise ValueError(f"Historical drift: {name} {a} {diff}")
                    if arms["A"]["sense"] == "sat":
                        same = compare_runs(arms["H"], arms["K"])
                    else:
                        same = compare_runs(arms["F"], arms["H"])
                    if same:
                        raise ValueError(f"Mode leaked across model types: {name} {same}")
                    old, new = arms["F"], arms["K"]
                    if old["native_lex"] and compare_runs(old, new):
                        raise ValueError(f"Changed V2 activation on {name}")
                    changes = compare_runs(old, new)
                    if changes and not new["native_lex"]:
                        raise ValueError(f"Unexplained change: {name} {changes}")
                    controls.append(dict(name=name, prior_A=1, prior_F=1, same_auto=1,
                                         old_lex=old["native_lex"], new_lex=new["native_lex"],
                                         differences=",".join(changes)))
                if suite == "focus":
                    for base, combo in (("C", "F"), ("G", "H"), ("I", "K")):
                        ref = arms[base] if arms[combo]["native_lex"] else arms["E"]
                        if compare_runs(ref, arms[combo]):
                            raise ValueError(f"Non-isolated result {name} {combo}")
                for test, base in PAIRS:
                    if test not in arms or base not in arms:
                        continue
                    a, b = arms[base], arms[test]
                    p = pair(suite, a, b)
                    label = test + "-" + base
                    row = dict(suite=suite, name=name, seed=seed, comparison=label, sense=a["sense"])
                    row.update({k: p[k] for k in ("status", "objective", "bound", "regression",
                                                 "improvement", "identical_search")})
                    for side, r in (("base", a), ("test", b)):
                        for k in ("status", "objective", "bound", "native_lex", "conflicts",
                                  "branches", "dtime", "wall_s", "solve_s", "native_s"):
                            row[f"{side}_{k}"] = r[k]
                    pairs.append(row)
                    for group in ("all", name):
                        tests[group, label].append(p)
        for arm in cfg["modes"]:
            batch = grouped["all", arm]
            stats = arm_stats((suite, "all", arm), batch)
            stats["overshoot_10pct"] = sum(r["dtime"] > 1.1 * cfg["dt"] for r in batch)
            stats["wall_limit_hits"] = sum(r["solve_s"] >= cfg["seconds"] for r in batch)
            arm_rows.append(stats)
        for (group, label), batch in sorted(tests.items()):
            if group != "all" and group not in NEW and suite not in ("proof", "repeat", "long"):
                continue
            values = grouped[group, label[0]]
            m = summary(suite, group, label, values, batch)
            # V2's guard count formula does not apply to Boolean weighted keys.
            m.pop("native_aux")
            m["test_branches"] = sum(r["branches"] for r in values)
            m["base_branches"] = sum(p["base_branches"] for p in batch)
            m["base_conflicts"] = sum(p["base_conflicts"] for p in batch)
            metrics.append(m)
            if group == "all":
                print(suite, label, len(batch), "better", m["improvement"],
                      "regressions", m["regression"], "matched", m["matched_proofs"])
        print(suite, len(entries), "models", len(runs), "runs")
    for name, batch in batches.items():
        check_model(name, batch)
    save(folder / "runs.csv", details)
    save(folder / "arms.csv", arm_rows)
    save(folder / "pairs.csv", pairs)
    save(folder / "metrics.csv", metrics)
    save(folder / "regressions.csv", [r for r in pairs if r["regression"]], pairs[0])
    save(folder / "diagnostics.csv", triggers)
    save(folder / "controls.csv", controls)
    print("Verified", len(details), "runs and", len(controls), "historical controls per arm")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path)
    ap.add_argument("--suites", nargs="+", choices=DESIGN, default=list(DESIGN))
    args = ap.parse_args()
    validate(args.out, args.suites, args.build)
