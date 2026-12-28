"""Recover and check graph-node counts directly from native presolve logs.

The first instrumented build printed both graph and symmetry nodes with
the same JSON key. Rerun each distinct bound probe, preserving the original
runs. The graph decision is deterministic across solver seeds and modes.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess

from run_chain import HERE, ROOT, PLAN, binaries, cases, digest, path_for
from report import read

LINE = re.compile(r"^\[ColoringBound\] seed=(\d+) lower=(\d+) nodes=(\d+) found=(\d+) time=\S+ dtime=(\S+)$", re.M)


def collect(out, build, inputs, jobs, suites):
    config = json.loads((out / "blind/config.json").read_text())
    hashes = binaries(build)
    assert hashes == config["binaries"]
    tasks = {}
    for suite in suites:
        entries = {e["name"]: e for e in cases(suite)}
        for row in read(out / suite / "results.jsonl"):
            if not row["initial"]:
                continue
            entry = entries[row["name"]]
            assert entry["family"] == "color"
            key = (suite, row["name"])
            tasks.setdefault(key, (row, path_for(suite, entry, inputs)))

    def execute(item):
        ref, path = item
        assert digest(path) == ref["sha256"]
        env = dict(os.environ, DYLD_LIBRARY_PATH=str(build / "lib"))
        env.pop("SAT_HOLDOUT_G", None)
        # The diagnostic concerns only presolve. Retry at the original limit
        # if model copying used up the short diagnostic budget.
        for dt in (0.05, PLAN["suites"][ref["suite"]]["dt"]):
            cmd = [build / "bin/holdout_runner", path, ref["mode"], str(ref["seed"]),
                   "1", str(dt), "60", "--trace", "--color=" + str(ref["mask"])]
            proc = subprocess.run(cmd, env=env, text=True, capture_output=True,
                                  timeout=120, check=True)
            matches = list(LINE.finditer(proc.stderr))
            if not matches:
                continue
            assert len(matches) == 1
            match = matches[0]
            pairs = json.loads(proc.stdout, object_pairs_hook=lambda pairs: pairs)
            counters = [v for k, v in pairs if k in ("bound_nodes", "nodes")]
            initial, lower, nodes, found = map(int, match.groups()[:4])
            assert counters[0] == nodes and 1 <= nodes <= 512
            assert dict(pairs)["proto_sha256"] == ref["proto_sha256"]
            if (initial, lower, found, float(match[5])) == (
                    ref["initial"], ref["lower"], ref["found"], ref["bdt"]):
                return dict(suite=ref["suite"], name=ref["name"], dt=dt, arm=ref["arm"],
                            seed=ref["seed"], bound_nodes=nodes, trace=match[0])
        raise ValueError("Different graph search " + ref["name"])

    with ThreadPoolExecutor(jobs) as pool:
        results = list(pool.map(execute, tasks.values()))
    assert hashes == binaries(build)
    for suite in suites:
        rows = [r for r in results if r["suite"] == suite]
        if not rows:
            continue
        with (out / suite / "graph_trace.jsonl").open("x") as f:
            for r in sorted(rows, key=lambda row: row["name"]):
                print(json.dumps(r), file=f)
        print(suite, len(rows), "matching native graph traces")


def annotate(folder, rows):
    keys = {r["name"] for r in rows if r["initial"]}
    trace = {}
    if keys:
        for rec in read(folder / "graph_trace.jsonl"):
            assert rec["suite"] == folder.name and rec["name"] not in trace
            fields = LINE.fullmatch(rec["trace"])
            assert fields and int(fields[3]) == rec["bound_nodes"]
            trace[rec["name"]] = fields
        assert set(trace) == keys
    for r in rows:
        n = 0
        if r["initial"]:
            f = trace[r["name"]]
            assert (int(f[1]), int(f[2]), int(f[4]), float(f[5])) == (
                r["initial"], r["lower"], r["found"], r["bdt"])
            n = int(f[3])
        assert r.setdefault("bound_nodes", n) == n


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--suites", nargs="+", choices=PLAN["suites"], default=list(PLAN["suites"]))
    args = ap.parse_args()
    collect(args.out, args.build.resolve(), args.inputs.resolve(), args.jobs, args.suites)
