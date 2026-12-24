"""Audit and summarize the matched CP-SAT runs, including absent bounds."""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys
import tempfile

from measure import (DATA, HERE, HOLD, ROOT, MANIFEST, MODES, NOIP, SUITES,
                     check_row, digest, plan, sources)
from native_report import check_model
from report import (csv_out, outcomes, parse_model, read, summarize,
                    validate_witness)
import density
import models
import proof

COMPARISONS = ("C-A G-A L-A CL-A GL-A CL-C GL-G GL-L GL-CL B-A R-A GB-A GR-A "
               "GB-G GR-G L-B L-R GL-GB GL-GR").split()


def audit_run(r, entry):
    check_row(r, entry["sha256"], 1)
    assert (r["mode"], r["mask"]) == MODES[r["arm"]]
    assert all(r[f] == entry[f] for f in ("name", "file", "family"))
    assert not r["fallback"] or r["mode"] == "Auto"
    assert all(math.isfinite(r[k]) and r[k] >= 0 for k in ("cut_s", "cut_dt"))
    cols = ("clique", "odd", "lb")
    assert all(type(r[k]) is int and r[k] >= 0 for k in cols)
    for i, k in enumerate(cols):
        if not r["mask"] & (1 << i):
            assert not r[k]
    if not r["recognized"]:
        assert not any(r[k] for k in (*cols, "cut_s", "cut_dt"))
    if r["family"] == "color" and r["mask"]:
        d, m = entry["details"], entry["columns"]
        assert r["recognized"]
        expected = (d["cliques"] * m, d["odd_cycles"] * m, d["lb_value"])
        for i, k in enumerate(cols):
            if r["mask"] & (1 << i):
                assert r[k] == expected[i], (r["name"], k, r[k], expected[i])
        if r["lb"]:
            assert r["objective"] is None or r["objective"] >= r["lb"]
    if entry["file"].endswith(".bip"):
        assert r["checked"] == (r["witness"] is not None)


def validate_inputs(out, instances, folder):
    independent = models.create(folder) + density.prepare(folder)
    assert independent == plan("holdout")[0]
    with (out / "rows.csv").open() as f:
        coeffs = list(csv.DictReader(f))
    assert len(coeffs) == 16
    by_name = {r["name"]: tuple(int(v) for k, v in r.items() if k != "name") for r in coeffs}
    for entry in independent:
        if entry["family"] == "color":
            d, m = entry["details"], entry["columns"]
            assert by_name[entry["name"]] == (
                m*d["cliques"], m*d["odd_cycles"], d["lb_value"], entry["cuts"])
    previous = {r["file"]: r for r in
                read(HERE.parent / "results/structural/screen/results.jsonl")
                if r["mode"] == "Baseline"}
    original = {r["name"]: r for r in
                read(HOLD / "results/main.jsonl") + read(HOLD / "results/density/results.jsonl")
                if r["arm"] == "A" and r["seed"] == 1}
    assert len(previous) == 198 and len(original) == 46
    assert not set(previous).intersection(original)
    assert not {r["proto_sha256"] for r in previous.values()}.intersection(
        r["proto_sha256"] for r in original.values())
    for name, rows in instances.items():
        check_model(name, rows)
        old = (previous if name in previous else original)[name]
        r = rows[0]
        assert old["proto_sha256"] == r["proto_sha256"], name
        assert old["sha256"] == r["sha256"]
        if name in previous:
            assert digest(DATA / r["file"]) == r["sha256"]
        elif r["file"].endswith(".bip"):
            model = parse_model(folder / r["file"])
            # Replay each distinct sparse vector and recompute its cost. The
            # runner has already checked each solve against both sets of rows.
            seen = set()
            for item in rows:
                if item["checked"] and (item["witness"], item["objective"]) not in seen:
                    validate_witness(model, item)
                    seen.add((item["witness"], item["objective"]))
            del model
        else:
            assert digest(ROOT / r["file"]) == r["sha256"]


def compare_previous(rows, out):
    old = (read(HOLD / "results/main.jsonl") + read(HOLD / "results/density/results.jsonl")
           + read(HOLD / "results/global/results.jsonl"))
    archived = {(r["name"], r["seed"], r["arm"]): r for r in old}
    pairs = []
    for r in rows:
        if r["suite"] != "holdout" or r["family"] != "color":
            continue
        key = (r["name"], r["seed"], r["arm"])
        if key not in archived:
            continue
        old = archived[key]
        pair = outcomes(dict(old, arm="previous_" + r["arm"]), r)
        pair["same_result"] = int(all(old[k] == r[k] for k in ("status", "objective", "bound")))
        pairs.append(pair)
    csv_out(out / "historical.csv", pairs)


def metrics(key, pairs):
    summary = summarize(key, pairs)
    for label in ("base", "test"):
        for k in ("cut_s", "cut_dt", "builtin_s", "builtin_dt", "lp_iterations"):
            summary[label + "_" + k] = sum(p[f"{label}_{k}"] for p in pairs)
        summary[label + "_rss_mib_max"] = max(p[f"{label}_rss_mib"] for p in pairs)
        summary[label + "_rss_mib_median"] = median(p[f"{label}_rss_mib"] for p in pairs)
    return summary


def scenario(suite):
    if suite != "proof":
        return plan(suite)
    e = next(e for e in plan("focus")[0] if e["name"] == NOIP[0])
    return [e], {e["name"]: proof.ARMS}, (proof.SEEDS, proof.DT)


def audit(out):
    if not __debug__:
        sys.exit("Re-run with assertions enabled")
    binaries = set()
    instances = defaultdict(list)
    by_group = defaultdict(list)
    pairs = []
    all_rows = []
    for suite in (*SUITES, "proof"):
        files, arms, (seeds, dt) = scenario(suite)
        entries = {e["name"]: e for e in files}
        folder = out / suite
        cfg = json.loads((folder / "config.json").read_text())
        assert cfg["suite"] == suite and cfg["sources"] == sources()
        assert cfg["modes"] == {a: list(v) for a, v in MODES.items()}
        assert cfg["manifest"] == MANIFEST and cfg["arms"] == arms
        assert (cfg["seeds"], cfg["dt"], cfg["seconds"], cfg["workers"]) == (seeds, dt, 60, 1)
        if suite == "proof":
            assert cfg["driver"] == digest(HERE / "proof.py") and cfg["jobs"] == 1
        binaries.add((cfg["commit"], tuple(sorted(cfg["binaries"].items()))))
        rows = read(folder / "results.jsonl")
        runs = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        expected = {(n, s, a) for n, labels in arms.items() for s in seeds for a in labels}
        assert len(runs) == len(rows) and expected == runs.keys(), suite
        for (name, seed, label), r in sorted(runs.items()):
            assert r["suite"] == suite
            audit_run(r, entries[name])
            instances[name].append(r)
            all_rows.append(r)
            for comparison in COMPARISONS:
                target, base = comparison.split("-")
                if target != label or base not in arms[name]:
                    continue
                ref = runs[name, seed, base]
                p = outcomes(ref, r)
                for tag, row in (("test", r), ("base", ref)):
                    for field in ("rss_mib", "builtin_s", "builtin_dt", "cut_s", "cut_dt"):
                        p[tag + "_" + field] = row[field]
                pairs.append(p)
                for family in ("all", r["family"]):
                    by_group[suite, family, comparison].append(p)
                if r["family"] == "color":
                    # Exploratory strata only. No arm dispatches on these.
                    e = entries[name]
                    full = e["columns"] == e["details"]["lb_value"]
                    by_group[suite, "all_forced" if full else "slack", comparison].append(p)
                    by_group[suite, "triangle_free" if not e["details"]["cliques"]
                             else "clique", comparison].append(p)
        print(suite, len(rows), "checked solutions", sum(r["checked"] for r in rows),
              "matched graphs", len({r["name"] for r in rows if r["recognized"]}),
              "longest solve", max(r["solve_s"] for r in rows), flush=True)
    assert len(instances) == 244 and len(binaries) == 1
    with tempfile.TemporaryDirectory() as root:
        validate_inputs(out, instances, Path(root))
    compare_previous(all_rows, out)
    csv_out(out / "runs.csv", [{k: v for k, v in r.items() if k not in ("events", "witness")}
                               for r in all_rows])
    csv_out(out / "pairs.csv", pairs)
    csv_out(out / "metrics.csv", [metrics(key, by_group[key]) for key in sorted(by_group)])
    csv_out(out / "regressions.csv", [p for p in pairs if p["regression"]])
    print(len(all_rows), "runs,", len(pairs), "comparisons,",
          sum(r["checked"] for r in all_rows), "checked solutions")
    print("Verified inputs, base model fingerprints, solver modes, returned solutions and bounds.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    audit(parser.parse_args().out)
