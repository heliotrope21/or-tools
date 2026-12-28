"""Re-time every blind pair proven by all four arms in a single serial queue."""
import argparse
import json
from pathlib import Path

from audit import blind_witnesses, check_run
from run_trial import BLIND, HERE, PLAN, ROOT, digest, measure, path_for, sources
from adaptive_report import sgm
from native_report import SEARCH, check_model
from report import csv_out, read


def serial(out, build, inputs):
    cfg = json.loads((out / "blind/config.json").read_text())
    assert cfg["sources"] == sources()
    for name, sha in cfg["binaries"].items():
        path = build / ("lib" if name.startswith("lib") else
                        "bin" if name == "holdout_runner" else "") / name
        assert digest(path) == sha
    plan = PLAN["suites"]["blind"]
    arms, seeds = plan["arms"], plan["seeds"]
    ix = {(r["name"], r["seed"], r["arm"]): r for r in read(out / "blind/results.jsonl")}
    assert len(ix) == len(BLIND) * len(arms) * len(seeds)
    runs = []
    with (out / "serial.jsonl").open("x") as stream:
        for i, e in enumerate(BLIND):
            path = path_for("blind", e, inputs)
            assert digest(path) == e["sha256"]
            batch = []
            for j, seed in enumerate(seeds):
                refs = {arm: ix[e["name"], seed, arm] for arm in arms}
                if not all(r["status"] == "OPTIMAL" for r in refs.values()):
                    continue
                shift = (i + j) % len(arms)
                for arm in arms[shift:] + arms[:shift]:
                    r = measure.solve(build, path, e, "serial", seed, arm, plan["dt"])
                    check_run(r, e)
                    check_model(e["name"], [refs[arm], r])
                    assert all(refs[arm][k] == r[k] for k in (*SEARCH, "early", "witness"))
                    batch.append(r)
                    print(json.dumps(r, allow_nan=False), file=stream, flush=True)
            if batch:
                blind_witnesses(e, batch, path)
                runs.extend(batch)
    summary = []
    for arm in arms:
        part = [r for r in runs if r["arm"] == arm]
        summary.append(dict(arm=arm, n=len(part), models=len({r["name"] for r in part}),
                            **{k + "_sgm": sgm(r[k] for r in part) for k in
                               ("first_solution_s", "solve_s", "dtime", "wall_s")}))
    csv_out(out / "serial.csv", summary)
    print(len(runs), "serial runs, same counters and witnesses as the blind pairs.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    args = ap.parse_args()
    serial(args.out, args.build.resolve(), args.inputs.resolve())
