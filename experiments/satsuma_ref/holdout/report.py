"""Recheck all paired CP-SAT and GLOP observations and exported solutions."""
import argparse
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import median
import tempfile

from bench import HERE, ROOT, CASES, MODES, PROTOCOL, digest, fingerprint, schedule
import models
import pricing
import density
import global_only
from native_report import check_model, pair, PROVEN
from structural_report import check_row
from adaptive_report import sgm


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def csv_out(path, rows):
    fields = dict.fromkeys(k for r in rows for k in r)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def parse_model(path):
    with path.open() as f:
        n, m, k = map(int, next(f).split())
        ub, cost = [list(map(int, next(f).split())) for _ in range(2)]
        assert len(ub) == len(cost) == n
        rows = []
        for line in f:
            op, rhs, size, *terms = line.split()
            assert op in ("E", "L", "G") and len(terms) == 2 * int(size)
            it = iter(map(int, terms))
            rows.append((op, int(rhs), list(zip(it, it))))
        assert len(rows) == m + k
    return ub, cost, rows, m


def regenerate(folder, prices):
    """Rebuild all coefficients from the archived inputs and integer certificates."""
    assert models.create(folder) == CASES
    graphs = density.prepare(folder)
    (folder / "global").mkdir()
    for e in CASES + graphs:
        if e["family"] == "color":
            global_only.prepare(folder, e)
    (folder / "priced").mkdir()
    for case in pricing.cases():
        e = prices[case[0]]
        _, cuts = pricing.certify(case, e["cert"])
        ub, cost, rows = case[5:8]
        with (folder / "priced" / e["file"]).open("w") as f:
            print(len(ub), len(rows), len(cuts), file=f)
            print(*ub, file=f)
            print(*cost, file=f)
            for op, rhs, terms in rows + cuts:
                print(op, rhs, len(terms), *(k for term in terms for k in term), file=f)


def validate_witness(model, r):
    ub, cost, rows, m = model
    x = [0] * len(ub)
    for token in r["witness"].split():
        j, value = map(int, token.split("="))
        assert 0 <= j < len(x) and not x[j]
        x[j] = value
    assert models.check_vector(ub, cost, rows, x) == r["objective"]


def outcomes(base, row):
    p = pair(row["suite"], base, row)
    result = dict(suite=row["suite"], family=row["family"], name=row["name"], seed=row["seed"],
                  comparison=row["arm"] + "-" + base["arm"], fallback=int(row["fallback"]))
    for k in ("status", "objective", "bound", "improvement", "regression", "identical_search",
              "solved_delta"):
        result[k] = p[k]
    for label, r in (("base", base), ("test", row)):
        for k in ("status", "objective", "bound", "dtime", "wall_s", "solve_s", "first_solution_s",
                  "first_lp_bound", "settled_lp", "gap_integral", "pdi_s", "conflicts", "lp_iterations",
                  "stab_fixed", "structural_s", "pre_vars", "pre_cts"):
            result[label + "_" + k] = r[k]
    return result


def summarize(key, pairs):
    suite, family, comparison = key
    m = dict(suite=suite, family=family, comparison=comparison, n=len(pairs),
             models=len({p["name"] for p in pairs}),
             active_models=len({p["name"] for p in pairs if p["fallback"]}))
    for k in ("fallback", "identical_search", "improvement", "regression", "solved_delta"):
        m[k] = sum(p[k] for p in pairs)
    for k in ("status", "objective", "bound"):
        counts = Counter(p[k] for p in pairs)
        for state in ("better", "worse", "same", "gained", "lost", "missing", "na"):
            m[k + "_" + state] = counts[state]
    matched = [p for p in pairs if p["base_status"] in PROVEN and p["base_status"] == p["test_status"]]
    m["matched"] = len(matched)
    for tag in ("base", "test"):
        m[tag + "_proven"] = sum(p[tag + "_status"] in PROVEN for p in pairs)
        m[tag + "_solutions"] = sum(p[tag + "_status"] in ("FEASIBLE", "OPTIMAL") for p in pairs)
        for metric in ("wall_s", "dtime", "solve_s"):
            m[tag + "_" + metric + "_sgm"] = sgm(p[tag + "_" + metric] for p in pairs)
            m[tag + "_" + metric + "_matched_sgm"] = (
                sgm(p[tag + "_" + metric] for p in matched) if matched else None)
        m[tag + "_conflicts"] = sum(p[tag + "_conflicts"] for p in pairs)
        m[tag + "_structural_s"] = sum(p[tag + "_structural_s"] for p in pairs)
    for k in ("first_solution_s", "pdi_s", "first_lp_bound", "settled_lp"):
        ds = [p["test_" + k] - p["base_" + k] for p in pairs
              if None not in [p["base_" + k], p["test_" + k]]]
        m[k + "_paired"] = len(ds)
        if k in ("first_solution_s", "pdi_s"):
            m[k + "_median_delta"] = median(ds) if ds else None
    return m


def main():
    assert __debug__, "Run this validator with assertions enabled"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    args = parser.parse_args()
    folder = args.out
    source = fingerprint()
    config = json.loads((folder / "config.json").read_text())
    assert config["sources"] == source
    entries = {e["name"]: e for e in CASES}
    density = json.loads((folder / "density/config.json").read_text())
    pricing_cfg = json.loads((folder / "pricing/config.json").read_text())
    single = json.loads((folder / "global/config.json").read_text())
    only = {e["name"]: e for e in single["entries"]}
    price_entries = {e["name"]: e for e in pricing_cfg["entries"]}
    if args.models is None:
        temporary_models = tempfile.TemporaryDirectory(prefix="holdout-verify-")
        args.models = Path(temporary_models.name)
        regenerate(args.models, price_entries)
    for cfg, file in ((density, "density.py"), (pricing_cfg, "pricing.py"), (single, "global_only.py")):
        assert cfg["driver"] == digest(HERE / file)
        assert cfg["sources"] == source and cfg["runner"] == config["binaries"]["holdout_runner"]
    assert pricing_cfg["price_cc"] == digest(HERE / "price.cc")
    entries.update({e["name"]: e for e in density["entries"]})
    assert len(entries) == 46 and len(price_entries) == 14
    assert set(only) == {k for k, e in entries.items() if e["family"] == "color"}
    previous = read(HERE.parent / "results/structural/screen/results.jsonl")
    assert not {r["sha256"] for r in previous} & {e["sha256"] for e in entries.values()}
    assert not {Path(r["file"]).stem for r in previous} & set(entries)
    previous_protos = {r["proto_sha256"] for r in previous}
    for case in pricing.cases():
        e = price_entries[case[0]]
        lower, extra = pricing.certify(case, e["cert"])
        assert lower == e["price_bound"] and len(extra) == e["cuts"]
    all_rows, lp_rows = [], []
    for suite in ("screen", "lp", "main", "extended"):
        dt, seeds, _, plans = schedule(suite, folder)
        rows = read(folder / (suite + ".jsonl"))
        exp = {(n, s, a) for n, arms in plans.items() for a in arms for s in seeds}
        assert len(exp) == len(rows) and {(r["name"], r["seed"], r["arm"]) for r in rows} == exp
        assert all(r["suite"] == suite for r in rows)
        (lp_rows if suite == "lp" else all_rows).extend(rows)
    dense = read(folder / "density/results.jsonl")
    dlong = read(folder / "density/long.jsonl")
    priced = read(folder / "pricing/results.jsonl")
    globals_only = read(folder / "global/results.jsonl")
    for rows, suite, expected in (
        (globals_only, "global", {(n, a, s) for n in only for a in ("FB", "GB") for s in (1, 2, 3)}),
        (dense, "density", {(e["name"], a, s) for e in density["entries"] for a in density["arms"]
                            for s in density["seeds"]}),
        (dlong, "density_long", {(r["name"], a, s) for r in dense if r["fallback"]
                                 for a in (("FL", "GL") if r["strong"] else ("F", "G"))
                                 for s in (1, 2, 3)}),
        (priced, "pricing", {(n, a, s) for n in price_entries
                             for a, s in [("LP", 0), ("P", 1), ("P", 2), ("P", 3)]})):
        assert all(r["suite"] == suite for r in rows)
        assert {(r["name"], r["arm"], r["seed"]) for r in rows} == expected and len(rows) == len(expected)
        for row in rows:
            (lp_rows if row["arm"] == "LP" else all_rows).append(row)

    groups = defaultdict(dict)
    model_rows = defaultdict(list)
    for r in all_rows:
        n, a = r["name"], r["arm"]
        e = (price_entries if a == "P" else only if a in ("FB", "GB") else entries)[n]
        assert r["family"] == e["family"] and r["file"] == e["file"]
        method = {"P": "L", "FB": "FL", "GB": "GL"}.get(a, a)
        assert [r["mode"], r["use_g"], r["strong"]] == MODES[method]
        check_row(r, e["sha256"], 1)
        assert r["proto_sha256"] not in previous_protos
        assert not r["fallback"] or (r["use_g"] and r["stab_rounds"] >= 2 and r["stab_fixed"] >= 4)
        groups[r["suite"], n, r["seed"]][a] = r
        model_rows[n].append(r)
    for name, rows in model_rows.items():
        e = entries[name]
        if e["family"] != "native":
            assert digest(HERE / "raw" / e["raw"]) == e["source_sha256"]
        # Within a formulation all arms must see identical input protos.
        variants = defaultdict(list)
        for r in rows:
            kind = r["suite"] if r["suite"] in ("pricing", "global") else "strong" if r["strong"] else "base"
            variants[kind].append(r)
        for subset in variants.values():
            check_model(name, subset)
        assert len({r["sense"] for r in rows}) == 1
        if e["family"] == "native":
            assert digest(ROOT / e["file"]) == e["sha256"]
            continue
        assert all(r["status"] != "INFEASIBLE" and r["sense"] == "min" for r in rows)
        best = min([r["objective"] for r in rows if r["checked"]] + [e["details"].get("ub_value", math.inf)])
        assert all(r["bound"] is None or r["bound"] <= best + 1e-7 for r in rows)
        assert all(r["status"] != "OPTIMAL" or r["objective"] == best for r in rows)
        if "lb_value" in e["details"]:
            assert e["details"]["lb_value"] <= best
        if name in price_entries:
            assert price_entries[name]["price_bound"] <= best
        if e["family"] == "gap":
            # OR-Library publishes the original objective as a maximization.
            reference = {"gap1_1": 336, "gap1_2": 327, "gap5_1": 563, "gap5_2": 558,
                         "gap9_1": 709, "gap9_2": 717}
            assert best == -reference[name] and any(r["status"] == "OPTIMAL" for r in rows)
        if args.models:
            for subdir, index in [("", entries), ("priced", price_entries), ("global", only)]:
                if name not in index:
                    continue
                spec = index[name]
                path = args.models / subdir / spec["file"]
                assert digest(path) == spec["sha256"]
                model = parse_model(path)
                for r in rows:
                    if r["checked"]:
                        validate_witness(model, r)
    lp_table = []
    for r in lp_rows:
        n = r["name"]
        spec = (price_entries if r["suite"] == "pricing" else entries)[n]
        assert r["sha256"] == spec["sha256"] and r["base_optimal"] and r["strong_optimal"]
        assert r["strong_lp"] >= r["base_lp"] - 1e-6
        if spec["family"] == "color":
            assert abs(r["base_lp"] - 2) < 1e-6
            assert abs(r["strong_lp"] - spec["details"]["lb_value"]) < 1e-6
        assert all(not v["checked"] or r["strong_lp"] <= v["objective"] + 1e-6
                   for v in model_rows[n])
        lp_table.append(dict(r, gain=r["strong_lp"] - r["base_lp"],
                             rounded_gain=math.ceil(r["strong_lp"] - 1e-6) - math.ceil(r["base_lp"] - 1e-6),
                             price_seconds=spec.get("price_wall_s")))
    paired = []
    for (suite, name, seed), arms in sorted(groups.items()):
        for test, base in (("G","F"), ("G","A"), ("F","A"), ("C","A"), ("L","A"), ("FL","F"),
                           ("GL","G"), ("GL","FL"), ("GL","A"), ("GL","L")):
            if test not in arms or base not in arms:
                continue
            p = outcomes(arms[base], arms[test])
            if (test, base) in (("G","F"), ("GL","FL")) and not p["fallback"]:
                assert p["identical_search"], (name, test, seed)
            paired.append(p)
        if suite == "pricing":
            for label in ("A", "L"):
                paired.append(outcomes(groups["main", name, seed][label], arms["P"]))
        if suite == "global":
            base = groups["density" if name.startswith("DSJC") else "main", name, seed]
            for label, references in [("FB", ("F", "FL")), ("GB", ("A", "G", "GL"))]:
                for ref in references:
                    paired.append(outcomes(base[ref], arms[label]))
            paired.append(outcomes(arms["FB"], arms["GB"]))
    summaries = defaultdict(list)
    for p in paired:
        for family in (p["family"], "all"):
            summaries[p["suite"], family, p["comparison"]].append(p)
    metrics = [summarize(k, v) for k, v in sorted(summaries.items())]
    csv_out(folder / "lp.csv", lp_table)
    csv_out(folder / "pairs.csv", paired)
    csv_out(folder / "metrics.csv", metrics)
    csv_out(folder / "runs.csv", [{k:v for k,v in r.items() if k not in ("witness","events")} for r in all_rows])
    for m in metrics:
        if m["family"] == "all" and m["comparison"] in ("G-F", "GL-FL", "C-A", "L-A", "GL-A", "P-A"):
            print(m["suite"],m["comparison"],m["n"],"triggers",m["fallback"],"better",
                  m["improvement"],"worse",m["regression"],"proof delta",m["solved_delta"])
    print(len(all_rows), "CP runs,", sum(r["checked"] for r in all_rows), "checked,",
          len(lp_table), "LP pairs,", len(model_rows), "distinct inputs")


if __name__ == "__main__":
    main()
