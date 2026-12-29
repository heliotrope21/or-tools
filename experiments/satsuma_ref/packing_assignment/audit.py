"""Replay certificates without solver calls and compare like-for-like outcomes."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from run_packing import BLIND, HERE, PLAN, ROOT, cases, digest, measure, path_for, sources
from certificate import verify_certificate
from time_packing import summarize_serial
from adaptive_report import sgm
from native_report import SEARCH, check_model
from report import csv_out, outcomes, parse_model, read, summarize, validate_witness

PA = ("pa_kind", "pa_group", "pa_sym", "pa_bounds", "pa_basic", "pa_bound", "pa_match",
      "pa_nodes", "pa_skipped", "pa_early", "pa_time", "pa_dt")
COMPARISONS = ("AS", "AB", "AX", "SX", "BX")


def suite_rows(out, inputs, suite):
    plan = PLAN["suites"][suite]
    cfg = json.loads((out / suite / "config.json").read_text())
    assert cfg["sources"] == sources() and cfg["workers"] == 1 and cfg["seconds"] == 60
    assert all(cfg[k] == v for k, v in plan.items()) and cfg["modes"] == PLAN["arms"]
    by_name = defaultdict(list)
    for r in read(out / suite / "results.jsonl"):
        by_name[r["name"]].append(r)
    roster = cases(suite)
    assert set(by_name) == {e["name"] for e in roster} and len(by_name) == len(roster)
    past = {}
    if suite != "blind":
        path = HERE.parent / "coloring_retry/results" / suite / "results.jsonl"
        past = {(r["name"], r["seed"]): r for r in read(path) if r["arm"] == "A"}
    counts = Counter()
    rows, pairs = [], []
    for e in roster:
        name = e["name"]
        path = path_for(suite, e, inputs)
        assert digest(path) == e["sha256"]
        model = parse_model(path) if path.suffix == ".bip" else None
        batch = by_name[name]
        idx = {(r["seed"], r["arm"]): r for r in batch}
        assert len(batch) == len(idx) and set(idx) == {
            (s, a) for s in plan["seeds"] for a in plan["arms"]}
        check_model(name, batch)
        if suite == "blind":
            assert all(r["status"] != "INFEASIBLE" and
                       (r["bound"] is None or r["bound"] <= e["details"]["ub_value"]) for r in batch)
        for (seed, arm), r in idx.items():
            counts["runs"] += 1
            measure.check_row(r, e["sha256"], 1)
            assert r["suite"] == suite and e["family"] == r["family"]
            assert [r["mode"], r["mask"]] == PLAN["arms"][arm]
            assert not (r["adaptive_mode"] or r["native_lex"] or r["early"] or r["scans"])
            if past and arm == "A":
                old = past[name, seed]
                assert old["proto_sha256"] == r["proto_sha256"]
                counts["prior_default_pairs"] += 1
                counts["prior_default_identical"] += all(old[k] == r[k] for k in SEARCH)
            if model and r["checked"]:
                validate_witness(model, r)
                counts["BIP_witnesses"] += 1
            if verify_certificate(e, path, r):
                counts["certificates"] += 1
                assert arm != "A" and e.get("variant") != "side"
                assert bool(r["pa_sym"]) == (arm in "SX" and r["pa_group"] > 0)
                assert bool(r["pa_bounds"]) == (arm in "BX")
                assert r["pa_nodes"] <= 1024 and (r["pa_sym"] or not r["pa_nodes"])
                assert not r["pa_match"] or r["pa_early"]
                if r["pa_early"]:
                    counts["early"] += 1
                    assert r["checked"] and not (r["conflicts"] or r["lp_iterations"] or r["branches"])
            else:
                assert not any(r[k] for k in PA)
            rows.append(r)
        for seed in plan["seeds"]:
            for a, b in COMPARISONS:
                base, test = idx[seed, a], idx[seed, b]
                p = outcomes(base, test)
                p["fallback"] = int(test["pa_kind"] and not test["pa_early"])
                p.update(group=e.get("group"), variant=e.get("variant"), sense=test["sense"],
                         **{k: test[k] for k in PA})
                pairs.append(p)
    print(suite, dict(counts))
    return rows, pairs, cfg["binaries"]


def arm_summary(key, rs):
    suite, family, arm = key
    stats = dict(suite=suite, family=family, arm=arm, runs=len(rs),
                 models=len({r["name"] for r in rs}),
                 recognized=len({r["name"] for r in rs if r["pa_kind"]}),
                 stronger=sum(r["pa_bound"] > r["pa_basic"] for r in rs))
    for s in ("OPTIMAL", "FEASIBLE", "INFEASIBLE", "UNKNOWN"):
        stats[s] = sum(r["status"] == s for r in rs)
    for k in ("pa_sym", "pa_bounds", "pa_early", "pa_match", "pa_nodes", "pa_skipped",
              "pa_time", "pa_dt", "branches", "conflicts", "lp_iterations"):
        stats[k] = sum(r[k] for r in rs)
    stats["peak_mib"] = max(r["rss_mib"] for r in rs)
    for k in ("wall_s", "solve_s", "dtime", "parse_s", "convert_s"):
        stats[k + "_sgm"] = sgm(r[k] for r in rs)
    return stats


def grouped(data, field, fn):
    groups = defaultdict(list)
    for r in data:
        for family in ("all", r["family"]):
            groups[r["suite"], family, r[field]].append(r)
    return [fn(k, v) for k, v in sorted(groups.items())]


def comparison_summary(key, pairs):
    stats = summarize(key, pairs)
    stats["active_models"] = len({p["name"] for p in pairs if p["pa_kind"]})
    stats["early"] = sum(p["pa_early"] for p in pairs)
    return stats


def main():
    if not __debug__:
        raise RuntimeError("Use Python without -O")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--serial", action="store_true")
    args = ap.parse_args()
    out = args.out
    rows, pairs, binaries = [], [], []
    for suite in PLAN["suites"]:
        rs, ps, hashes = suite_rows(out, args.inputs.resolve(), suite)
        rows.extend(rs)
        pairs.extend(ps)
        binaries.append(hashes)
    assert all(h == binaries[0] for h in binaries)
    new = {r["proto_sha256"] for r in rows if r["suite"] == "blind"}
    assert len(new) == len(BLIND) and not new & {
        r["proto_sha256"] for r in rows if r["suite"] != "blind"}
    csv_out(out / "arms.csv", grouped(rows, "arm", arm_summary))
    origins = {e["name"]: "synthetic" if e["source"] == "synthetic" else "or_library"
               for e in BLIND}
    breakdown = [dict(r, family=origins[r["name"]]) for r in rows if r["suite"] == "blind"]
    csv_out(out / "origins.csv", grouped(breakdown, "arm", arm_summary))
    csv_out(out / "pairs.csv", pairs)
    csv_out(out / "metrics.csv", grouped(pairs, "comparison", comparison_summary))
    failed = [p for p in pairs if p["regression"]]
    if failed:
        csv_out(out / "regressions.csv", failed)
    else:
        (out / "regressions.csv").write_text(",".join(pairs[0]) + "\n")
    print("pairs", len(pairs), "regressions by suite and comparison",
          dict(Counter((p["suite"], p["comparison"]) for p in failed)))
    if args.serial:
        summarize_serial(out)


if __name__ == "__main__":
    main()
