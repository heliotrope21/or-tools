"""Time every common proof from the frozen blind experiment in isolation."""
import argparse
from pathlib import Path
import json

from trial import BLIND, HERE, PLAN, ROOT, binaries, digest, measure, path_for, sources
from report import csv_out, read
from native_report import SEARCH, check_model
from adaptive_report import sgm


def serial(out, b, inputs, normalized):
    plan = PLAN["suites"]["blind"]
    folder = out / "normalized" if normalized else out
    cfg = json.loads(((folder if normalized else out / "blind") / "config.json").read_text())
    assert cfg["sources"] == sources() and cfg["binaries"] == binaries(b)
    arms = plan["arms"]
    index = {(r["name"], r["seed"], r["arm"]): r for r in read(out / "blind/results.jsonl")}
    if normalized:
        for r in read(folder / "blind.jsonl"):
            index[r["name"], r["seed"], r["arm"]] = r
    assert len(index) == len(BLIND) * len(plan["seeds"]) * len(arms)
    rows = []
    with (folder / "serial.jsonl").open("x") as stream:
        for i, e in enumerate(BLIND):
            path = path_for("blind", e, inputs)
            assert digest(path) == e["sha256"]
            for j, seed in enumerate(plan["seeds"]):
                refs = {a: index[e["name"], seed, a] for a in arms}
                if not all(r["status"] == "OPTIMAL" for r in refs.values()):
                    continue
                shift = (i + j) % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    r = measure.solve(b, path, e, "serial", seed, arm, plan["dt"])
                    check_model(e["name"], [refs[arm], r])
                    assert all(refs[arm][k] == r[k] for k in (*SEARCH, "early", "scans", "witness"))
                    print(json.dumps(r, allow_nan=False), file=stream, flush=True)
                    rows.append(r)
    stats = []
    for arm in arms:
        data = [r for r in rows if r["arm"] == arm]
        stats.append(dict(arm=arm, n=len(data), models=len({r["name"] for r in data}),
                          **{k + "_sgm": sgm(r[k] for r in data) for k in
                             ("first_solution_s", "solve_s", "wall_s", "dtime")}))
    csv_out(folder / "serial.csv", stats)
    print(len(rows), "serial replays, counters and witnesses identical")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--normalized", action="store_true")
    args = ap.parse_args()
    serial(args.out, args.build.resolve(), args.inputs.resolve(), args.normalized)
