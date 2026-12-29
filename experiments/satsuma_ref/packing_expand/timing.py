"""Serial replay of the blind common proofs, with additional X/Y pairs."""
import argparse
import json
from pathlib import Path

from run_expand import BLIND, HERE, PLAN, ROOT, binaries, digest, measure, path_for, sources
from report import csv_out, read
from native_report import SEARCH, check_model
from adaptive_report import sgm

FIELDS = (*SEARCH, "witness", "pa_kind", "pa_group", "pa_sym", "pa_bounds", "pa_early",
          "pa_nodes", "pa_skipped", "pa_price", "pa_bound", "pa_basic", "pa_dt", "pa_match",
          "px_norm", "px_moves", "px_tries", "px_repaired", "px_slots", "px_skip", "px_rounds")


def timing(out, b, inputs, suite="blind"):
    plan = PLAN["suites"]["blind"]
    cfg = json.loads((out / suite / "config.json").read_text())
    assert cfg["sources"] == sources() and cfg["binaries"] == binaries(b)
    index = {(r["name"], r["seed"], r["arm"]): r for r in read(out / suite / "results.jsonl")}
    assert len(index) == len(BLIND) * len(plan["seeds"]) * len(plan["arms"])
    with (out / "serial.jsonl").open("x") as stream:
        for i, e in enumerate(BLIND):
            path = path_for("blind", e, inputs)
            assert digest(path) == e["sha256"]
            for j, seed in enumerate(plan["seeds"]):
                arms = "AXY"
                common = all(index[e["name"], seed, a]["status"] == "OPTIMAL" for a in arms)
                if not common:
                    arms = "XY"
                    if any(index[e["name"], seed, a]["status"] != "OPTIMAL" for a in arms):
                        continue
                shift = (i + j) % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    row = measure.solve(b, path, e, "serial", seed, arm, plan["dt"])
                    ref = index[e["name"], seed, arm]
                    check_model(e["name"], [ref, row])
                    assert all(row[k] == ref[k] for k in FIELDS), (e["name"], seed, arm)
                    print(json.dumps(row, allow_nan=False), file=stream, flush=True)
    assert cfg["sources"] == sources() and cfg["binaries"] == binaries(b)


def summarize_serial(out, suite="blind"):
    def indexed(path):
        rows = read(path)
        idx = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        assert len(rows) == len(idx)
        return idx

    base = indexed(out / suite / "results.jsonl")
    serial = indexed(out / "serial.jsonl")
    plan = PLAN["suites"]["blind"]
    all_pairs = {(name, seed) for name, seed, _ in base}
    common = {p for p in all_pairs if all(base[*p, a]["status"] == "OPTIMAL" for a in "AXY")}
    matched = {p for p in all_pairs if all(base[*p, a]["status"] == "OPTIMAL" for a in "XY")}
    assert set(serial) == {(n, s, a) for n, s in common for a in "AXY"} | {
        (n, s, a) for n, s in matched for a in "XY"}
    for key, row in serial.items():
        assert row["suite"] == "serial"
        check_model(key[0], [row, base[key]])
        assert all(row[k] == base[key][k] for k in FIELDS)
    groups = [("common", common, "AXY"), ("both", matched, "XY"),
              ("early", {p for p in matched if base[*p, "Y"]["pa_early"] and
                           not base[*p, "X"]["pa_early"]}, "XY"),
              ("fallback", {p for p in matched if base[*p, "Y"]["pa_kind"] and
                          not base[*p, "Y"]["pa_early"]}, "XY")]
    # Descriptive slices only. These overlap and include repeated seeds.
    for label, select in (
            ("or_library", lambda e: e["source"] != "synthetic"),
            ("synthetic", lambda e: e["source"] == "synthetic"),
            ("side", lambda e: e["variant"] == "side"),
            ("uniform", lambda e: e["group"] in ("unit", "excess")),
            ("general_assignment", lambda e: e["family"] == "gap" and
             e["group"] not in ("unit", "excess"))):
        names = {e["name"] for e in BLIND if select(e)}
        groups.append((label, {p for p in matched if p[0] in names}, "XY"))
    stats = []
    for label, pairs, arms in groups:
        if not pairs:
            continue
        for a in arms:
            data = [serial[*p, a] for p in sorted(pairs)]
            stats.append(dict(group=label, arm=a, n=len(data), models=len({r["name"] for r in data}),
                              **{k + "_sgm": sgm(r[k] for r in data) for k in
                                 ("first_solution_s", "solve_s", "wall_s", "dtime")}))
    csv_out(out / "serial.csv", stats)
    print(len(serial), "serial replays, counters and witnesses identical")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    args = ap.parse_args()
    timing(args.out, args.build.resolve(), args.inputs.resolve())
    summarize_serial(args.out)
