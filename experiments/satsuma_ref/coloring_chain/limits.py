"""Interrupt graph search before and during exploration and test two workers."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from run_chain import ROOT, cases, digest, path_for
from report import parse_model, validate_witness
from verify_bound import check_bound
from replay_chain import get_edges
from slack_primal.verify import replay


def test(build, inputs):
    for suite, name, budgets in (("fresh", "myciel7", [0.0002, 0.00555, 0.006, 0.01]),
                                 ("slack", "dense-20271210-side", [0.0002, 0.005])):
        e = next(e for e in cases(suite) if e["name"] == name)
        path = path_for(suite, e, inputs)
        assert digest(path) == e["sha256"]
        seed, _, _ = replay(e["n"], e["columns"], get_edges(e, path), e.get("variant") == "side")
        for workers, dt in [(1, t) for t in budgets] + [(2, 0.1)]:
            cmd = [build / "bin/holdout_runner", path, "Hybrid", "1", str(workers),
                   str(dt), "60", "--trace", "--color=1000"]
            p = subprocess.run(cmd, env=dict(os.environ, DYLD_LIBRARY_PATH=str(build / "lib")),
                               capture_output=True, text=True, check=True, timeout=90)
            row = json.loads(p.stdout)
            assert row["status"] not in ("INFEASIBLE", "MODEL_INVALID")
            if row["checked"]:
                row["witness"] = next(s[7:].strip() for s in p.stderr.splitlines()
                                      if s.startswith("WITNESS"))
                validate_witness(parse_model(path), row)
            assert not row["early"] and not row["found"]
            if row["initial"]:
                assert len(seed) == row["initial"]
                check_bound(e, path, seed, row["lower"])
                if row["lower"] > len(seed):
                    assert row["bound"] >= row["lower"]
            print(name, workers, dt, "nodes", row["bound_nodes"], "certificate", row["lower"],
                  "status", row["status"], "objective", row["objective"], "bound", row["bound"],
                  "dtime", row["dtime"])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    parser.add_argument("--inputs", type=Path, default=ROOT / "build")
    args = parser.parse_args()
    test(args.build.resolve(), args.inputs.resolve())
