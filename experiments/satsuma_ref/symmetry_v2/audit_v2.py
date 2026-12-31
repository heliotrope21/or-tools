"""Verify a single paired run directory and export triggers and quality changes."""
import argparse
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
import re
import sys

from run_v2 import (HERE, MANIFEST, MASK, binaries, cases, check_model, check_row,
                    modes, sources, verified_path)
sys.path.insert(0, str(HERE.parent / "holdout"))
from report import outcomes, read, summarize
from adaptive_report import PROVEN, STATUSES, sgm

# Test minus reference. Direct comparisons against A supplement the factorial
# contrasts. Include L/M when requested to separate changes in the two modes.
PAIRS = ("BA", "CA", "DA", "EA", "FA", "LA", "MA", "CB", "ED", "FC", "FE",
         "FL", "FM", "ML", "MC", "LB", "LD", "SA", "RA", "JA", "SE", "RE", "JE")
KEYS = ("suite", "family", "name", "seed", "arm", "sense")
COUNTERS = ("native_lex", "stab_fixed", "matrix_fixed", "native_s", "structural_s",
            "builtin_s", "builtin_dt", "builtin_gens", "conflicts", "branches", "lp_iterations")


def save(path, rows, template=None):
    fields = dict.fromkeys(k for row in rows for k in row) or template or ["comparison", "name"]
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fields), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def diagnostics(row):
    d = {k: row[k] for k in KEYS}
    for ev in row["events"]:
        tag, _, body = ev.partition(" ")
        prefix = {"[SymDiag]": "sym", "[LexDiag]": "lex", "[AutoDiag]": "auto",
                  "[AdaptiveLex]": "prefix"}.get(tag)
        if prefix:
            for key, value in re.findall(r"(\w+)=([^\s]+)", body):
                d[f"{prefix}_{key}"] = value
    for k in ("lex_reason", "auto_reason"):
        # Absent logs do not prove that a candidate failed any particular gate.
        d.setdefault(k, "unobserved")
    # The historical [StabilizerFallback] event was a policy retry, not a
    # bound on the Schreier construction. Only new diagnostics report steps.
    for prefix in ("auto_", "auto_retry_"):
        if prefix + "steps" not in d:
            continue
        steps = int(d[prefix + "steps"])
        raw = d[prefix + "limited"]
        limited = [] if raw == "-" else list(map(int, raw.split(",")))
        if (not 0 <= steps <= 7 or sorted(set(limited)) != limited
                or any(i < 1 or i > steps for i in limited)):
            raise ValueError(f"Invalid stabilizer steps: {d}")
        d[prefix + "limited_count"] = len(limited)
    if "auto_steps" in d:
        if (int(d["auto_rounds"]) < int(d["auto_steps"])
                or (d["auto_reason"] == "commit") != bool(row["stab_fixed"] + row["matrix_fixed"])
                or (d.get("auto_selected") == "1" and any(
                    d["auto_" + k] != d["auto_retry_" + k] for k in ("steps", "limited")))):
            raise ValueError(f"Inconsistent selected plan: {d}")
    d.update(lex_commit=int(row["native_lex"] > 0),
             auto_commit=int(row["stab_fixed"] + row["matrix_fixed"] > 0))
    d["active"] = int(d["lex_commit"] or d["auto_commit"])
    for key in ("native_lex", "stab_fixed", "matrix_fixed", "status", "objective", "bound"):
        d[key] = row[key]
    return d


def groups(data, key):
    index = defaultdict(list)
    for r in data:
        for family in ("all", r["family"]):
            index[r["suite"], family, r[key]].append(r)
    return sorted(index.items())


def arm_stats(key, batch):
    suite, family, arm = key
    by_status = Counter(r["status"] for r in batch)
    out = dict(suite=suite, family=family, arm=arm, runs=len(batch),
               models=len({r["name"] for r in batch}),
               proven=sum(by_status[s] for s in PROVEN), peak_mib=max(r["rss_mib"] for r in batch),
               checked=sum(r["checked"] for r in batch))
    out.update({s: by_status[s] for s in STATUSES})
    for k in ("active", "lex_commit", "auto_commit"):
        out[k + "_runs"] = sum(r[k] for r in batch)
        out[k + "_models"] = len({r["name"] for r in batch if r[k]})
    out.update({k: sum(r[k] for r in batch) for k in COUNTERS})
    for k in ("parse_s", "convert_s", "wall_s", "solve_s", "dtime"):
        out[k + "_sgm"] = sgm(r[k] for r in batch)
    return out


def paired_stats(key, batch):
    overall = summarize(key, batch)
    overall["active_models"] = len({p["name"] for p in batch if p["test_active"]})
    overall["newly_active_models"] = len({p["name"] for p in batch
                                          if p["test_active"] and not p["base_active"]})
    overall.pop("fallback")
    for k in ("wall_s", "solve_s", "dtime"):
        # Ratios are limited to paired proofs, excluding budget stops.
        base, test = [overall[f"{which}_{k}_matched_sgm"] for which in ("base", "test")]
        overall[f"{k}_proof_ratio"] = base / test if test else None
    return overall


def audit(out, historical=False, build=None):
    cfg = json.loads((out / "config.json").read_text())
    arms, seeds = cfg["arms"], cfg["seeds"]
    if (not arms or not seeds or not set(arms) <= MASK.keys() or len(set(arms)) != len(arms)
            or len(set(seeds)) != len(seeds) or not all(type(s) is int and 0 <= s < 2**31 for s in seeds)
            or cfg["modes"] != {a: modes(a) for a in arms} or cfg["manifest"] != MANIFEST
            or cfg["workers"] != 1 or cfg["jobs"] < 1
            or not all(math.isfinite(cfg[k]) and cfg[k] > 0 for k in ("dt", "seconds"))):
        raise ValueError("Invalid protocol")
    if not historical and cfg["sources"] != sources():
        raise ValueError("Source fingerprints changed. Use --historical for archived runs")
    if build is not None and cfg["binaries"] != binaries(build):
        raise ValueError("Binary fingerprints changed")
    for source in ("sources", "binaries"):
        if not cfg[source] or any(not re.fullmatch("[0-9a-f]{64}", s) for s in cfg[source].values()):
            raise ValueError(f"Invalid {source} fingerprints")
    if historical:
        print("Historical audit. Source fingerprints are recorded but not compared to this checkout.")
    entries = cases(cfg["models"])
    by_name = defaultdict(list)
    for r in read(out / "results.jsonl"):
        by_name[r["name"]].append(r)
    if set(by_name) != set(cfg["models"]):
        raise ValueError("Wrong roster or missing results")
    expected = {(s, a) for s in seeds for a in arms}
    rows, diag, pairs = [], [], []
    reasons = Counter()
    for e in entries:
        name = e["name"]
        verified_path(e)
        batch = by_name[name]
        index = {(r["seed"], r["arm"]): r for r in batch}
        if len(index) != len(batch) or set(index) != expected:
            raise ValueError(f"Missing or duplicate results for {name}")
        check_model(name, batch)
        for r in batch:
            check_row(r, e, cfg)
            d = diagnostics(r)
            diag.append(d)
            for tag in ("lex", "auto"):
                reasons[r["arm"], tag, d[f"{tag}_reason"]] += 1
            for key in ("active", "lex_commit", "auto_commit"):
                r[key] = d[key]
            rows.append(r)
        for seed in seeds:
            for test, ref in PAIRS:
                if test not in arms or ref not in arms:
                    continue
                a, b = index[seed, ref], index[seed, test]
                p = outcomes(a, b)
                p["sense"] = a["sense"]
                for tag, r in (("base", a), ("test", b)):
                    for key in ("active", "native_lex", "matrix_fixed", "branches", "native_s"):
                        p[f"{tag}_{key}"] = r[key]
                pairs.append(p)
    arm_rows = [arm_stats(k, v) for k, v in groups(rows, "arm")]
    metrics = [paired_stats(k, v) for k, v in groups(pairs, "comparison")]
    save(out / "arms.csv", arm_rows)
    save(out / "metrics.csv", metrics)
    save(out / "diagnostics.csv", diag)
    save(out / "reasons.csv", [dict(arm=a, feature=f, reason=v, runs=n)
                               for (a, f, v), n in sorted(reasons.items())])
    save(out / "runs.csv", [{k: r[k] for k in (*KEYS, "vars", "cts", "status", "objective",
        "bound", "checked", "active", "parse_s", "convert_s", "wall_s", "solve_s", "dtime",
        "first_solution_s", "first_lp_bound", "pre_vars", "pre_cts", "rss_mib", *COUNTERS)}
        for r in rows])
    save(out / "pairs.csv", pairs)
    save(out / "regressions.csv", [p for p in pairs if p["regression"]], pairs[0] if pairs else None)
    print(cfg["suite"], len(entries), "models,", len(rows), "runs,", len(pairs), "comparisons")
    for r in arm_rows:
        if r["family"] == "all":
            print(r["arm"], r["proven"], "proofs,", r["lex_commit_models"], "lex models,",
                  r["auto_commit_models"], "structural models")
    for r in metrics:
        if r["family"] == "all":
            print(r["comparison"], "better", r["improvement"], "regressions", r["regression"],
                  "equal search", r["identical_search"], "matched proofs", r["matched"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--build", type=Path, help="Check the compiled runner and library fingerprints")
    ap.add_argument("--historical", action="store_true", help="Audit a previously frozen source version")
    args = ap.parse_args()
    audit(args.out, args.historical, args.build)
