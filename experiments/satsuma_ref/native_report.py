"""Validate native symmetry runs and write paired results and group metrics."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path

from adaptive_report import PROVEN, STATUSES, compare, csv_file, sgm
from native_bench import MODES, SUITES, plan, roster, sources
from run import HERE, MANIFEST, digest

SEARCH = ("status", "objective", "bound", "raw_bound", "conflicts", "branches",
          "lp_iterations", "dtime")
TIMES = ("wall_s", "solve_s", "dtime")
TOTALS = ("conflicts", "branches", "lp_iterations", "parse_s", "convert_s",
          "builtin_s", "builtin_dt", "builtin_gens", "ref_s", "detect_s",
          "native_s", "native_lex", "lex", "aux")
OUTCOMES = ("better", "same", "worse", "gained", "lost", "missing", "na")
RANK = {"UNKNOWN": 0, "FEASIBLE": 1, "OPTIMAL": 2, "INFEASIBLE": 2}


def check_row(r, sha, workers):
    status, mode = r["status"], r["mode"]
    sat = r["sense"] == "sat"
    checked = status in ("FEASIBLE", "OPTIMAL")
    # Match the runner's distinction between an effective dual bound and the
    # default zero returned before the solver has reported any search.
    has_bound = (not sat and status != "INFEASIBLE" and
                 (checked or r["raw_bound"] != 0 or r["branches"] > 0))
    if (r["sha256"] != sha or len(r["proto_sha256"]) != 64 or
            status not in STATUSES or r["sense"] not in ("min", "max", "sat") or
            r["checked"] != checked or r["workers"] != workers or
            r["symmetry_level"] != (4 if mode == "Level4" else 2) or
            r["adaptive_lex"] != {"NativeLex": 1, "Hybrid": 2}.get(mode, 0) or
            (r["objective"] is not None) != (checked and not sat) or
            r["bound"] != (r["raw_bound"] if has_bound else None) or
            any(not math.isfinite(r[k]) or r[k] < 0 for k in (*TIMES, *TOTALS, "rss_mib")) or
            any(r[k] is not None and not math.isfinite(r[k]) for k in ("objective", "raw_bound"))):
        raise ValueError(f"Invalid run {r['file']} {mode} seed={r['seed']}")
    if (r["fixes"] or r["aux"] != 2 * r["lex"] or
            (r["lex"] and (not sat or mode != "Adaptive" or not r["reordered"])) or
            (r["native_lex"] and (not sat or mode not in ("NativeLex", "Hybrid")))):
        raise ValueError(f"Unexpected lex activation {r['file']} {mode} seed={r['seed']}")


def check_model(name, rows):
    # Compare all modes, seeds and budgets against the best verified witness.
    keys = {(r["proto_sha256"], r["vars"], r["cts"], r["sense"]) for r in rows}
    feasible = [r for r in rows if r["checked"]]
    if len(keys) != 1 or (feasible and any(r["status"] == "INFEASIBLE" for r in rows)):
        raise ValueError(f"Inconsistent model or proof {name}")
    if feasible and rows[0]["sense"] != "sat":
        direction = 1 if rows[0]["sense"] == "min" else -1
        best = min(direction * r["objective"] for r in feasible)
        for r in rows:
            if ((r["bound"] is not None and direction * r["bound"] > best + 1e-7)
                    or (r["status"] == "OPTIMAL" and direction * r["objective"] > best + 1e-7)):
                raise ValueError(f"Bound/solution conflict {name} {r['mode']} seed={r['seed']}")


def pair(suite, base, r):
    delta = RANK[r["status"]] - RANK[base["status"]]
    status = "same" if not delta else ("better" if delta > 0 else "worse")
    objective, bound = ("na", "na") if r["sense"] == "sat" else (
        compare(base, r, "objective"), compare(base, r, "bound"))
    changes = {status, objective, bound}
    regression = bool(changes & {"worse", "lost"})
    # Two UNKNOWNs may have no incumbent or bound. They are not evidence
    # of matching solutions, even if their raw solver counters coincide.
    strict = status == "same" and r["status"] != "UNKNOWN" and not regression
    p = dict(suite=suite, file=r["file"], seed=r["seed"], mode=r["mode"],
             sense=r["sense"], vars=r["vars"], cts=r["cts"], reason=r["reason"],
             lex=r["lex"], native_lex=r["native_lex"], aux=r["aux"],
             native_aux=2 * r["native_lex"],
             status=status, objective=objective, bound=bound,
             same_status=int(not delta), strict=int(strict),
             regression=int(regression), improvement=int(bool(changes & {"better", "gained"})),
             solved_delta=int(r["status"] in PROVEN) - int(base["status"] in PROVEN),
             identical_search=int(all(r[k] == base[k] for k in SEARCH)))
    for prefix, row in (("base", base), ("test", r)):
        for k in dict.fromkeys((*SEARCH, *TIMES, *TOTALS, "rss_mib")):
            p[f"{prefix}_{k}"] = row[k]
    return p


def summary(suite, name, label, rows, pairs):
    counts = Counter(r["status"] for r in rows)
    m = dict(suite=suite, file=name, mode=label, n=len(rows),
             **{k: counts[k] for k in STATUSES},
             checked=sum(r["checked"] for r in rows),
             objectives=sum(r["objective"] is not None for r in rows),
             bounds=sum(r["bound"] is not None for r in rows),
             active=sum(bool(r["lex"] or r["native_lex"]) for r in rows),
             peak_mib=max(r["rss_mib"] for r in rows))
    proven = [p for p in pairs if p["base_status"] in PROVEN and
              p["base_status"] == p["test_status"]]
    m["matched_proofs"] = len(proven) if pairs else None
    for k in TIMES:
        value = sgm(r[k] for r in rows)
        m[f"{k}_sgm"] = value
        # Never compute proof speedups from censored observations.
        base = sgm(p[f"base_{k}"] for p in proven) if proven else None
        test = sgm(p[f"test_{k}"] for p in proven) if proven else None
        m[f"{k}_proof_base_sgm"] = base
        m[f"{k}_proof_test_sgm"] = test
        m[f"{k}_proof_speedup"] = base / test if test else None
    for k in TOTALS:
        m[k] = sum(r[k] for r in rows)
    m["native_aux"] = 2 * m["native_lex"]
    for k in ("same_status", "strict", "regression", "improvement", "solved_delta", "identical_search"):
        m[k] = sum(p[k] for p in pairs) if pairs else None
    for k in ("status", "objective", "bound"):
        counts = Counter(p[k] for p in pairs)
        for outcome in OUTCOMES[:3] if k == "status" else OUTCOMES:
            m[f"{k}_{outcome}"] = counts[outcome] if pairs else None
    return m


def validate(root, suites=SUITES, prior=None, historical=False):
    entries = roster()
    current = sources()
    if historical:
        current = json.loads((root / suites[0] / "config.json").read_text())["sources"]
        if not current or any(len(v) != 64 for v in current.values()):
            raise ValueError("Incomplete historical source fingerprints")
        print("Historical mode: verifying recorded fingerprints across suites only")
    models = defaultdict(list)
    signatures = set()
    versions = set()
    all_pairs, metrics = [], []
    for suite in suites:
        d = root / suite
        cfg = json.loads((d / "config.json").read_text())
        modes, seeds, workers, dt, seconds = plan(suite, entries)
        if (cfg["suite"] != suite or cfg["manifest"] != MANIFEST or
                cfg["sources"] != current or cfg["jobs"] < 1 or
                (suite in ("focus", "portfolio") and cfg["jobs"] != 1) or
                (cfg["modes"], cfg["seeds"], cfg["workers"], cfg["dt"], cfg["seconds"]) !=
                (modes, seeds, workers, dt, seconds)):
            raise ValueError(f"Unexpected configuration or source change in {suite}")
        signatures.add((cfg["binary"], cfg["commit"]))
        records = [json.loads(line) for line in (d / "results.jsonl").read_text().splitlines()]
        runs = {(r["file"], r["seed"], r["mode"]): r for r in records}
        expected = {(f, seed, m) for f, labels in modes.items() for seed in seeds for m in labels}
        if len(records) != len(runs) or runs.keys() != expected:
            raise ValueError(f"Incomplete or duplicated run in {suite}")
        if prior is not None and suite == "screen":
            old = [json.loads(line) for line in prior.read_text().splitlines()]
            prior_keys = {(r["file"], r["seed"], r["mode"]) for r in old}
            wanted = {k for k in runs if k[2] in ("Baseline", "Adaptive")}
            if prior_keys != wanted or len(old) != len(wanted):
                raise ValueError("Unmatched historical roster")
            for r in old:
                current_run = runs[r["file"], r["seed"], r["mode"]]
                if any(current_run[k] != r[k] for k in (*SEARCH, "proto_sha256", "sha256")):
                    raise ValueError(f"Historical drift {r['mode']} {r['file']}")
            print("Historical baseline and dejavu replay verified", len(old), "runs")
        groups, paired = defaultdict(list), defaultdict(list)
        for name, seed, label in sorted(runs):
            r = runs[name, seed, label]
            check_row(r, entries[name]["sha256"], workers)
            versions.add(r["version"])
            models[name].append(r)
            group = "all" if suite == "screen" else Path(name).stem
            groups[group, label].append(r)
            if label != "Baseline":
                p = pair(suite, runs[name, seed, "Baseline"], r)
                all_pairs.append(p)
                paired[group, label].append(p)
        for name in sorted({key[0] for key in groups}):
            for label in MODES:
                metrics.append(summary(suite, name, label, groups[name, label], paired[name, label]))
        print(suite, len(records), "runs")
    if len(signatures) != 1 or len(versions) != 1:
        raise ValueError("Different builds")
    for name, rows in models.items():
        check_model(name, rows)
    csv_file(root / "pairs.csv", all_pairs)
    csv_file(root / "metrics.csv", metrics)
    for m in metrics:
        if m["mode"] != "Baseline":
            print(m["suite"], m["file"], m["mode"], "n", m["n"], "active", m["active"],
                  "same status", m["same_status"], "solved delta", m["solved_delta"],
                  "regressions", m["regression"], "improvements", m["improvement"],
                  "missing bounds", m["bound_missing"])
    print("Validated", len(models), "models")

    replay = root / "standalone"
    if "screen" in suites and replay.is_dir():
        cfg = json.loads((replay / "config.json").read_text())
        if cfg["screen_config"] != digest(root / "screen/config.json"):
            raise ValueError("Standalone replay used another screen")
        recorded = [json.loads(l) for l in (replay / "verified.jsonl").read_text().splitlines()]
        if len(recorded) != len(entries) or {r["file"] for r in recorded} != set(entries):
            raise ValueError("Incomplete standalone replay")
        reference = {r["file"]: r for r in
                     map(json.loads, (root / "screen/results.jsonl").read_text().splitlines())
                     if r["mode"] == "NativeLex"}
        for r in recorded:
            if r["differences"] or any(r[k] != reference[r["file"]][k]
                                       for k in (*SEARCH, "proto_sha256", "native_lex",
                                                 "checked", "vars", "cts", "sense")):
                raise ValueError(f"Native replay mismatch {r['file']}")
        print("Standalone replay verified", len(recorded), "models")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE / "results/native")
    parser.add_argument("--suites", nargs="+", choices=SUITES, default=SUITES)
    parser.add_argument("--prior", type=Path, help="Earlier adaptive screen results.jsonl")
    parser.add_argument("--historical", action="store_true",
                        help="Compare source fingerprints between suites, not to this checkout")
    args = parser.parse_args()
    if len(set(args.suites)) != len(args.suites):
        parser.error("Duplicate suite")
    validate(args.root, args.suites, args.prior, args.historical)
