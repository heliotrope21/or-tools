"""Post-screen sensitivity test on both independently checked MPS structures."""
import argparse
import json
from pathlib import Path

from run_expand import HERE, ROOT, binaries, cases, digest, measure, path_for, sources
from check_mps import verify_mps
from native_report import check_model
from report import outcomes, csv_out


def followup(build, inputs, out):
    cfg = json.loads((out / "screen/config.json").read_text())
    assert cfg["sources"] == sources() and cfg["binaries"] == binaries(build)
    targets = [e for e in cases("screen")
               if e["name"] in ("mps/bppc4-08.mps", "mps/supportcase18.mps")]
    assert len(targets) == 2
    pairs = []
    with (out / "focus.jsonl").open("x") as stream:
        for e in targets:
            path = path_for("screen", e, inputs)
            assert digest(path) == e["sha256"]
            batch = []
            for seed in (1, 2, 3):
                rows = {}
                for arm in ("XY" if seed % 2 else "YX"):
                    r = measure.solve(build, path, e, "focus", seed, arm, 2)
                    if arm == "Y":
                        verify_mps(path, r)
                    print(json.dumps(r, allow_nan=False), file=stream, flush=True)
                    rows[arm] = r
                    batch.append(r)
                pairs.append(outcomes(rows["X"], rows["Y"]))
            check_model(e["name"], batch)
    assert cfg["sources"] == sources() and cfg["binaries"] == binaries(build)
    csv_out(out / "focus.csv", pairs)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    args = ap.parse_args()
    followup(args.build.resolve(), args.inputs.resolve(), args.out)
