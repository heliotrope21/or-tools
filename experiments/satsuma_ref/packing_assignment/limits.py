"""Exercise real timeouts and parallel fallback, independent of the matched run."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from run_packing import BLIND, ROOT, digest, path_for
from certificate import verify_certificate
from native_report import check_model
from report import parse_model, validate_witness


def check(build, inputs):
    for name in ("pa-gap9-4", "pa-gap-20291403", "pa-load-20291306",
                 "pa-packing-u120_08", "pa-bin-20291207"):
        entry = next(e for e in BLIND if e["name"] == name)
        path = path_for("blind", entry, inputs)
        assert digest(path) == entry["sha256"]
        model = parse_model(path)
        batch = []
        for workers, dt in [(1, 1e-6), (1, 0.0002), (1, 0.001), (1, 0.005), (2, 0.1)]:
            cmd = [build / "bin/holdout_runner", path, "Baseline", "1", str(workers),
                   str(dt), "60", "--trace", "--color=3072"]
            p = subprocess.run(cmd, env=dict(os.environ, DYLD_LIBRARY_PATH=str(build / "lib")),
                               check=True, capture_output=True, text=True, timeout=90)
            r = json.loads(p.stdout)
            assert r["status"] in ("OPTIMAL", "FEASIBLE", "UNKNOWN")
            if r["checked"]:
                r["witness"] = next(s[7:].strip() for s in p.stderr.splitlines()
                                    if s.startswith("WITNESS"))
                validate_witness(model, r)
            if r["bound"] is not None:
                assert r["bound"] <= entry["details"]["ub_value"]
            if entry["variant"] == "side":
                assert not r["pa_kind"]
            verify_certificate(entry, path, r)
            batch.append(r)
            print(name, workers, dt, r["status"], "probe", r["pa_kind"], "nodes",
                  r["pa_nodes"], "early", r["pa_early"], "bound", r["bound"])
        check_model(name, batch)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Use Python without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    parser.add_argument("--inputs", type=Path, default=ROOT / "build")
    args = parser.parse_args()
    check(args.build.resolve(), args.inputs.resolve())
