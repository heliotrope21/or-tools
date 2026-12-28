"""Post-hoc budget sensitivity only. Never mix these with matched blind results."""
import argparse
import json
from pathlib import Path

from audit import blind_witnesses
from run_trial import HERE, PLAN, ROOT, digest, entries, measure, path_for, sources
from native_report import SEARCH, check_model
from report import csv_out, outcomes, read


def diagnose(out, build, inputs):
    dest = out / "blind"
    cfg = json.loads((dest / "config.json").read_text())
    assert cfg["sources"] == sources()
    for name, sha in cfg["binaries"].items():
        path = build / ("lib" if name.startswith("lib") else
                        "bin" if name == "holdout_runner" else "") / name
        assert digest(path) == sha
    rows = read(dest / "results.jsonl")
    index = {(r["name"], r["seed"], r["arm"]): r for r in rows}
    cases = {e["name"]: e for e in entries("blind")}
    assert len(index) == len(cases) * len(cfg["seeds"]) * len(cfg["arms"])
    selected = {n for (n, s, arm), r in index.items() if arm == "P" and
                any(outcomes(index[n, s, ref], r)["regression"] for ref in ("A", "H"))}
    dt = PLAN["suites"]["blind"]["dt"]
    data, pairs = [], []
    # A second diagnostic invokes the existing full projected bound without
    # changing the original budget. It is not part of the blind run.
    measure.MODES["Full"] = ("Hybrid", 20)
    for name in sorted(selected):
        e = cases[name]
        path = path_for("blind", e, inputs)
        assert digest(path) == e["sha256"]
        for seed in cfg["seeds"]:
            a, h, p = [index[name, seed, arm] for arm in ("A", "H", "P")]
            # Reduce A's budget by exactly P's graph costs. Then restore that
            # amount to P. Both comparisons are explanatory, never matched wins.
            cost = p["cut_dt"] + p["primal_dt"]
            for arm, budget, expected in [("A", dt - cost, p), ("P", dt + cost, a),
                                          ("Full", dt, a)]:
                r = measure.solve(build, path, e, "diagnosis", seed, arm, budget)
                check_model(name, [a, h, p, r])
                r["budget"] = budget
                data.append(r)
                pairs.append(dict(name=name, seed=seed, arm=arm, budget=budget, lb=r["lb"],
                                  reference=expected["arm"], charge=cost,
                                  matched=all(r[k] == expected[k] for k in SEARCH if k != "dtime"),
                                  same_witness=r["witness"] == expected["witness"],
                                  **{k: r[k] for k in SEARCH}))
        blind_witnesses(e, [r for r in data if r["name"] == name], path)
    with (out / "diagnosis.jsonl").open("x") as f:
        for r in data:
            print(json.dumps(r, allow_nan=False), file=f)
    csv_out(out / "diagnosis.csv", pairs)
    tests = [p for p in pairs if p["arm"] != "Full"]
    print(len(selected), "models,", len(data), "diagnostic runs,",
          sum(p["matched"] and p["same_witness"] for p in tests), "of", len(tests),
          "adjusted runs match the other arm")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    args = ap.parse_args()
    diagnose(args.out, args.build.resolve(), args.inputs.resolve())
