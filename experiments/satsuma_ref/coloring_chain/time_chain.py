"""Serial replay of the blind common proofs, with additional M/X pairs."""
import argparse
import json
from pathlib import Path

from run_chain import BLIND, HERE, PLAN, ROOT, binaries, digest, measure, path_for, sources
from report import csv_out, read
from native_report import SEARCH, check_model
from adaptive_report import sgm

FIELDS = (*SEARCH, "witness", "early", "scans", "tries", "repairs", "winner", "retry_dt",
          "ktries", "kswaps", "kwinner", "kdt", "initial", "lower", "found", "bdt")


def timing(out, b, inputs, suite="blind"):
    plan = PLAN["suites"]["blind"]
    entries, fingerprint, prefix = BLIND, sources, ""
    if suite == "check":
        from second import CHECK, hashes
        entries, fingerprint, prefix = CHECK, hashes, "check_"
    cfg = json.loads((out / suite / "config.json").read_text())
    assert cfg["sources"] == fingerprint() and cfg["binaries"] == binaries(b)
    index = {(r["name"], r["seed"], r["arm"]): r for r in read(out / suite / "results.jsonl")}
    assert len(index) == len(entries) * len(plan["seeds"]) * len(plan["arms"])
    with (out / (prefix + "serial.jsonl")).open("x") as stream:
        for i, e in enumerate(entries):
            path = (inputs / "chain-check-inputs" / e["file"] if suite == "check" else
                    path_for("blind", e, inputs))
            assert digest(path) == e["sha256"]
            for j, seed in enumerate(plan["seeds"]):
                arms = plan["arms"]
                common = all(index[e["name"], seed, a]["status"] == "OPTIMAL" for a in arms)
                if not common:
                    arms = ["M", "X"]
                    if any(index[e["name"], seed, a]["status"] != "OPTIMAL" for a in arms):
                        continue
                shift = (i + j) % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    row = measure.solve(b, path, e, "serial", seed, arm, plan["dt"])
                    ref = index[e["name"], seed, arm]
                    check_model(e["name"], [ref, row])
                    assert all(row[k] == ref[k] for k in FIELDS), (e["name"], seed, arm)
                    print(json.dumps(row, allow_nan=False), file=stream, flush=True)
    assert cfg["sources"] == fingerprint() and cfg["binaries"] == binaries(b)


def summarize_serial(out, suite="blind"):
    def indexed(path):
        rows = read(path)
        idx = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        assert len(rows) == len(idx)
        return idx

    prefix = "check_" if suite == "check" else ""
    base = indexed(out / suite / "results.jsonl")
    serial = indexed(out / (prefix + "serial.jsonl"))
    plan = PLAN["suites"]["blind"]
    all_pairs = {(name, seed) for name, seed, _ in base}
    common = {p for p in all_pairs if all(base[*p, a]["status"] == "OPTIMAL" for a in plan["arms"])}
    matched = {p for p in all_pairs if all(base[*p, a]["status"] == "OPTIMAL" for a in "MX")}
    assert set(serial) == {(n, s, a) for n, s in common for a in plan["arms"]} | {
        (n, s, a) for n, s in matched for a in "MX"}
    for key, row in serial.items():
        assert row["suite"] == "serial"
        check_model(key[0], [row, base[key]])
        assert all(row[k] == base[key][k] for k in FIELDS)
    groups = [("all_five", common, plan["arms"]), ("both", matched, "MX"),
              ("rescued", {p for p in matched if base[*p, "X"]["early"] and
                           not base[*p, "M"]["early"]}, "MX"),
              ("failed", {p for p in matched if base[*p, "X"]["ktries"] and
                          not base[*p, "X"]["early"]}, "MX")]
    stats = []
    for label, pairs, arms in groups:
        if not pairs:
            continue
        for a in arms:
            data = [serial[*p, a] for p in sorted(pairs)]
            stats.append(dict(group=label, arm=a, n=len(data), models=len({r["name"] for r in data}),
                              **{k + "_sgm": sgm(r[k] for r in data) for k in
                                 ("first_solution_s", "solve_s", "wall_s", "dtime")}))
    csv_out(out / (prefix + "serial.csv"), stats)
    print(len(serial), "serial replays, counters and witnesses identical")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--suite", choices=("blind", "check"), default="blind")
    args = ap.parse_args()
    timing(args.out, args.build.resolve(), args.inputs.resolve(), args.suite)
    summarize_serial(args.out, args.suite)
