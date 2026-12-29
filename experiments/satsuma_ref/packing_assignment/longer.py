"""Post-hoc ten-unit follow-up of all blind A/X quality changes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from run_packing import BLIND, HERE, ROOT, binaries, digest, measure, path_for, sources
from certificate import verify_certificate
from native_report import check_model
from report import csv_out, outcomes, parse_model, read, validate_witness


def followup(out, build, inputs, jobs):
    cfg = json.loads((out / "blind/config.json").read_text())
    assert cfg["sources"] == sources() and cfg["binaries"] == binaries(build)
    idx = {(r["name"], r["seed"], r["arm"]): r for r in read(out / "blind/results.jsonl")}
    selected = []
    for e in BLIND:
        for seed in cfg["seeds"]:
            p = outcomes(idx[e["name"], seed, "A"], idx[e["name"], seed, "X"])
            if p["improvement"] or p["regression"]:
                selected.append((e, seed))

    def run(item):
        e, seed = item
        path = path_for("blind", e, inputs)
        assert digest(path) == e["sha256"]
        model = parse_model(path)
        rows = [measure.solve(build, path, e, "longer", seed, arm, 10) for arm in "AX"]
        check_model(e["name"], rows + [idx[e["name"], seed, a] for a in "AX"])
        for r in rows:
            if r["checked"]:
                validate_witness(model, r)
            verify_certificate(e, path, r)
        return rows

    with ThreadPoolExecutor(jobs) as pool, (out / "longer.jsonl").open("x") as stream:
        pairs = []
        for rows in pool.map(run, selected):
            pairs.append(outcomes(*rows))
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=stream)
    csv_out(out / "longer.csv", pairs)
    assert cfg["sources"] == sources() and cfg["binaries"] == binaries(build)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--jobs", type=int, default=3)
    args = ap.parse_args()
    followup(args.out, args.build.resolve(), args.inputs.resolve(), args.jobs)
