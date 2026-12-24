"""Validate structural symmetry experiments and export runs, pairs and metrics."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from statistics import mean

from adaptive_report import PROVEN, STATUSES, compare, csv_file, sgm
from native_report import OUTCOMES, SEARCH, check_model, check_row as check_native, pair, summary
from run import HERE, MANIFEST
from structural_bench import ARMS, MODES, SUITES, plan, roster, sources

COUNTS = ("stab_rounds", "stab_fixed", "matrix_count", "matrix_rows",
          "matrix_cols", "matrix_fixed", "matrix_axes")
INTEGRALS = ("pdi_s", "gap_integral")
OPTIONAL = ("first_solution_s", "root_lp_s", "first_lp_bound", *INTEGRALS, "pre_vars", "pre_cts")
SWITCHES = ("stabilizer_mode", "row_column_mode", "adaptive_mode")
EXTRA = (*SWITCHES, *COUNTS, "rounds_detail", "structural_s", "pdi_scaled", *OPTIONAL)


def check_row(r, sha, workers):
    mode = r["mode"]
    # Auto requests the same native lex option and guards as Hybrid. Validate
    # the other three switches independently, retaining the real label in CSV.
    check_native(dict(r, mode="Hybrid") if mode == "Auto" else r, sha, workers)
    switches = (mode in ("Stabilizer", "Combined", "Auto"),
                mode in ("RowColumn", "Combined", "Auto"), mode == "Auto")
    if (any(r[k] is not v for k, v in zip(SWITCHES, switches)) or
            any(type(r[k]) is not int or r[k] < 0 for k in COUNTS) or
            not math.isfinite(r["structural_s"]) or r["structural_s"] < 0 or
            any(r[k] is not None and (not math.isfinite(r[k]) or
                (k != "first_lp_bound" and r[k] < 0)) for k in OPTIONAL) or
            (not switches[0] and (r["stab_rounds"] or r["stab_fixed"])) or
            r["matrix_axes"] > 2 or bool(r["matrix_axes"]) != bool(r["matrix_count"]) or
            (not switches[1] and (r["matrix_count"] or r["matrix_fixed"]))):
        raise ValueError(f"Invalid structural statistics {r['file']} {mode} seed={r['seed']}")
    rounds = [int(x) for x in r["rounds_detail"].split(",") if x]
    if len(rounds) != r["stab_rounds"] or sum(rounds) != r["stab_fixed"] or min(rounds, default=0) < 0:
        raise ValueError(f"Inconsistent fixing rounds {r['file']} {mode} seed={r['seed']}")
    if ((r["first_lp_bound"] is None) != (r["root_lp_s"] is None) or
            (r["root_lp_s"] is not None and
             (workers != 1 or r["sense"] == "sat" or r["root_lp_s"] > r["solve_s"] + .01)) or
            (r["first_solution_s"] is not None and
             (not r["checked"] or r["first_solution_s"] > r["solve_s"] + 1e-5)) or
            (r["pdi_s"] is not None and
             (r["sense"] == "sat" or r["pdi_s"] > r["solve_s"] + 1e-5 or
              (not r["checked"] and abs(r["pdi_s"] - r["solve_s"]) > 1e-5)))):
        raise ValueError(f"Inconsistent timing {r['file']} {mode} seed={r['seed']}")


def compare_rows(suite, base, row):
    failed = "error" in row or "error" in base
    if failed:
        # Do not turn a missing process result into a solver status.
        p = dict(suite=suite, file=row["file"], seed=row["seed"], mode=row["mode"])
        for prefix, r in (("base", base), ("test", row)):
            for k in ("status", "objective", "bound", "wall_s"):
                p[f"{prefix}_{k}"] = r.get(k)
    else:
        p = pair(suite, base, row)
        p["first_lp_bound"] = ("na" if row["sense"] == "sat" else
                               compare(base, row, "first_lp_bound"))
        for k in INTEGRALS:
            # Both integrals are minimized for either objective direction.
            p[k] = ("na" if row["sense"] == "sat" else
                    compare({"sense": "min", "objective": base[k]}, {"objective": row[k]}, "objective"))
        p["matched_proof"] = int(base["status"] in PROVEN and base["status"] == row["status"])
    p.update(arm=ARMS[row["mode"]], failure=int(failed),
             base_error=base.get("error"), test_error=row.get("error"))
    for prefix, r in (("base", base), ("test", row)):
        for k in EXTRA:
            p[f"{prefix}_{k}"] = r.get(k)
    return p


def metrics(suite, name, label, attempts, comparisons):
    rows = [r for r in attempts if "error" not in r]
    pairs = [p for p in comparisons if not p["failure"]]
    if rows:
        # Includes shift-1 geometric means for all runs and, separately,
        # speedups on exactly matched OPTIMAL or INFEASIBLE pairs only.
        m = summary(suite, name, label, rows, pairs)
    else:
        m = dict(suite=suite, file=name, mode=label, n=0, **dict.fromkeys(STATUSES, 0))
    m.update(arm=ARMS[label], attempted=len(attempts), failures=len(attempts) - len(rows),
             paired=len(pairs), failed_pairs=len(comparisons) - len(pairs),
             proven=sum(r["status"] in PROVEN for r in rows),
             active=sum(bool(r["native_lex"] or r["stab_fixed"] or r["matrix_fixed"])
                        for r in rows),
             lex_active=sum(bool(r["native_lex"]) for r in rows),
             stab_active=sum(bool(r["stab_fixed"]) for r in rows),
             matrix_detected=sum(bool(r["matrix_count"]) for r in rows),
             dual_axis=sum(r["matrix_axes"] == 2 for r in rows),
             matrix_active=sum(bool(r["matrix_fixed"]) for r in rows))
    for k in (*COUNTS, "structural_s"):
        if k == "matrix_axes":
            continue
        m[k] = sum(r[k] for r in rows)
    m["ambiguous_zero"] = sum(r["sense"] != "sat" and r["status"] == "UNKNOWN" and
                              r["raw_bound"] == 0 and not r["branches"] for r in rows)
    for scaled, label in ((False, "integer"), (True, "scaled")):
        observed = [p for p in pairs if p["base_pdi_scaled"] == p["test_pdi_scaled"] == scaled
                    and p["base_pdi_s"] is not None and p["test_pdi_s"] is not None]
        m[f"pdi_{label}_paired"] = len(observed)
        for side in ("base", "test"):
            m[f"pdi_{label}_{side}_s"] = sum(p[f"{side}_pdi_s"] for p in observed) if observed else None
    m["stab_rounds_max"] = max((r["stab_rounds"] for r in rows), default=0)
    per_round = [0] * m["stab_rounds_max"]
    for r in rows:
        for i, value in enumerate(x for x in r["rounds_detail"].split(",") if x):
            per_round[i] += int(value)
    m["rounds_detail"] = ",".join(map(str, per_round))
    # Report observation counts explicitly. Unknown LP bounds are never 0,
    # and bounds in different models may use different units and directions.
    for k in OPTIONAL:
        values = [r[k] for r in rows if r[k] is not None and
                  (k not in (*INTEGRALS, "first_lp_bound") or r["sense"] != "sat")]
        m[f"{k}_n"] = len(values)
        if k in INTEGRALS:
            m[k] = sum(values) if values else None
        if k in (*INTEGRALS, "first_lp_bound"):
            counts = Counter(p[k] for p in pairs)
            for outcome in OUTCOMES:
                m[f"{k}_{outcome}"] = counts[outcome] if pairs else None
        if k == "first_lp_bound":
            m[f"{k}_mean"] = mean(values) if values and name != "all" else None
        else:
            m[f"{k}_mean"] = mean(values) if values else None
            m[f"{k}_sgm"] = sgm(values) if values else None
    return m


def write_csv(path, rows):
    # A failed invocation has no CP-SAT result. Leave those columns empty
    # even if the very first record in a suite happens to be a failure.
    columns = dict.fromkeys(k for r in rows for k in r)
    csv_file(path, [columns | r for r in rows])


def validate(root, suites=SUITES, prior=None):
    entries, current = roster(), sources()
    builds, versions = set(), set()
    models = defaultdict(list)
    runs_csv, pairs_csv, metrics_csv = [], [], []
    failed = 0
    for suite in suites:
        d = root / suite
        cfg = json.loads((d / "config.json").read_text())
        modes, seeds, workers, dt, seconds = plan(suite, entries, cfg["extra"])
        if (cfg["suite"] != suite or cfg["manifest"] != MANIFEST or
                cfg["sources"] != current or cfg["jobs"] < 1 or
                (cfg["modes"], cfg["seeds"], cfg["workers"], cfg["dt"], cfg["seconds"]) !=
                (modes, seeds, workers, dt, seconds)):
            raise ValueError(f"Unexpected configuration or source change in {suite}")
        builds.add((cfg["binary"], cfg["core"], cfg["commit"]))
        records = [json.loads(line) for filename in ("results.jsonl", "failures.jsonl")
                   for line in (d / filename).read_text().splitlines()]
        runs = {(r["file"], r["seed"], r["mode"]): r for r in records}
        expected = {(f, seed, m) for f in modes for seed in seeds for m in MODES}
        if len(records) != len(runs) or runs.keys() != expected:
            raise ValueError(f"Incomplete or duplicated run in {suite}")
        if prior is not None and suite == "screen":
            old = {(r["file"], r["seed"], r["mode"]): r
                   for r in map(json.loads, prior.read_text().splitlines())
                   if r["mode"] in ("Baseline", "Hybrid")}
            if old.keys() != {k for k in runs if k[2] in ("Baseline", "Hybrid")}:
                raise ValueError("Historical roster differs")
            for key, row in old.items():
                if any(row[k] != runs[key][k] for k in (*SEARCH, "proto_sha256", "sha256")):
                    raise ValueError(f"Historical search drift {key}")
            print("Previous Baseline and Hybrid screen verified", len(old), "runs")
        groups, paired = defaultdict(list), defaultdict(list)
        for name, seed, label in sorted(runs, key=lambda k: (*k[:2], ARMS[k[2]])):
            r = runs[name, seed, label]
            sha = entries[name]["sha256"]
            if "error" in r:
                if r["sha256"] != sha or "status" in r:
                    raise ValueError(f"Invalid failure record {suite} {name} {label}")
                failed += 1
            else:
                check_row(r, sha, workers)
                versions.add(r["version"])
                models[name].append(r)
            runs_csv.append(dict(suite=suite, arm=ARMS[label], failure=int("error" in r), **r))
            keys = ["all"] if suite == "screen" else ["all", Path(name).stem]
            for key in keys:
                groups[key, label].append(r)
            if label != "Baseline":
                p = compare_rows(suite, runs[name, seed, "Baseline"], r)
                pairs_csv.append(p)
                for key in keys:
                    paired[key, label].append(p)
        for name in sorted({key[0] for key in groups}):
            for label in MODES:
                metrics_csv.append(metrics(suite, name, label, groups[name, label], paired[name, label]))
        print(suite, len(records), "attempts")
    if len(builds) != 1 or len(versions) > 1:
        raise ValueError("Different builds")
    for name, rows in models.items():
        check_model(name, rows)
    write_csv(root / "runs.csv", runs_csv)
    write_csv(root / "pairs.csv", pairs_csv)
    write_csv(root / "metrics.csv", metrics_csv)
    for m in metrics_csv:
        if m["file"] == "all":
            print(m["suite"], m["arm"], m["mode"], "n", m["n"], "failures", m["failures"],
                  "active", m["active"], "proven", m["proven"], "matched", m.get("matched_proofs"),
                  "regressions", m.get("regression"), "improvements", m.get("improvement"))
    print("Validated", len(models), "models,", failed, "failed runs")
    return failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE / "results/structural")
    parser.add_argument("--suites", nargs="+", choices=SUITES, default=SUITES)
    parser.add_argument("--prior", type=Path, help="Five-arm native screen results.jsonl")
    args = parser.parse_args()
    if len(set(args.suites)) != len(args.suites):
        parser.error("Duplicate suite")
    if validate(args.root, args.suites, args.prior):
        raise SystemExit(1)
