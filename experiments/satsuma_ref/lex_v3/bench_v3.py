"""Run native Lex ablations on the fixed CP-SAT2027 screen and focused sets."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "symmetry_v2"))
from run_v2 import (LARGE_BYTES, MANIFEST, ROOT, STATUSES, TIMES, TOTALS, TRACE,
                    binaries, cases, check_model, digest, sources, verified_path)

# (runner mask, adaptive_lex enum, structural_symmetry enum)
MODES = dict(A=(0, 0, 0), C=(2, 3, 0), E=(8, 0, 5), F=(10, 3, 5),
             G=(16, 4, 0), H=(24, 4, 5), I=(32, 5, 0), K=(40, 5, 5))
NEW = ["mps/neos-4382714-ruvuma.mps", "fzn/filters--dct_3_3.fzn", "fzn/filters--dct_4_3.fzn"]
# arms, seeds, deterministic limit, wall limit, trace
DESIGN = {
    "screen": ("AFHK", [1], 0.5, 60, True),
    "focus": ("ACEFGHIK", [1], 2, 60, True),
    "repeat": ("FK", [1, 2, 3], 5, 90, False),
    "long": ("FK", [4, 5, 6], 15, 120, False),
    "proof": ("AFHK", [4, 5, 6], 90, 120, False),
}


def inputs(suite):
    if suite == "screen":
        return cases()
    if suite == "focus":
        with (HERE / "coverage.csv").open() as f:
            names = [r["name"] for r in csv.DictReader(f) if
                     r["candidate"] or r["native_lex"] != "0" or
                     r["group"] == "opt_auto_commit"]
        return cases(names + ["mps/cod105.mps", "mps/graph20-20-1rand.mps",
                              "team-assignment-data3_5_31"])
    if suite == "proof":
        return cases(["mps/fhnw-binpack4-4.mps"])
    return cases(NEW)


def fingerprint():
    return {**sources(), **{str(p.relative_to(ROOT)): digest(p) for p in
            [Path(__file__).resolve(), HERE / "bench.cmake", HERE / "coverage.csv"]}}


def protocol(suite, entries):
    arms, seeds, dt, seconds, trace = DESIGN[suite]
    return dict(suite=suite, modes={a: list(MODES[a]) for a in arms}, seeds=seeds,
                workers=1, dt=dt, seconds=seconds, trace=trace, manifest=MANIFEST,
                models=[e["name"] for e in entries])


def verify(row, e, cfg):
    a = row["arm"]
    solved = row["status"] in ("FEASIBLE", "OPTIMAL")
    sat = row["sense"] == "sat"
    bound = not sat and row["status"] != "INFEASIBLE" and (
        solved or row["raw_bound"] != 0 or row["branches"] > 0)
    expected = dict(mask=MODES[a][0], adaptive_lex=MODES[a][1],
                    structural_symmetry=MODES[a][2], symmetry_level=2, workers=1,
                    checked=solved, random_seed=row["seed"], mode="Baseline",
                    bound=row["raw_bound"] if bound else None)
    expected.update({k: e[k] for k in ("name", "file", "family", "sha256")})
    expected.update({k: cfg[k] for k in ("dt", "seconds", "suite")})
    if (any(row[k] != v for k, v in expected.items())
            or row["seed"] not in cfg["seeds"] or a not in cfg["modes"]
            or row["status"] not in STATUSES or row["sense"] not in ("min", "max", "sat")
            or len(row["proto_sha256"]) != 64
            or (row["objective"] is not None) != (solved and not sat)
            or any(not math.isfinite(row[k]) or row[k] < 0 for k in
                   (*TIMES, *TOTALS, "structural_s", "matrix_fixed", "stab_fixed", "rss_mib"))
            or any(row[k] is not None and not math.isfinite(row[k])
                   for k in ("objective", "raw_bound"))
            or any(row.get(k) for k in ("lex", "fixes", "pa_kind", "wh_n", "scans", "early"))):
        raise ValueError(f"Invalid run {e['name']} {a}")
    lex = bool(row["native_lex"])
    structural = bool(row["stab_fixed"] or row["matrix_fixed"])
    if ((lex and (not row["adaptive_lex"] or (not sat and row["adaptive_lex"] != 5)))
            or (structural and not row["structural_symmetry"]) or (lex and structural)):
        raise ValueError(f"Unexpected activation {e['name']} {a}")
    logs = row["events"]
    if cfg["trace"]:
        if (lex != any(s.startswith("[LexDiag] reason=commit") for s in logs)
                or structural != any(s.startswith("[AutoDiag] reason=commit") for s in logs)):
            raise ValueError(f"Inconsistent trace {e['name']} {a}")
    elif logs:
        raise ValueError("Unexpected diagnostic output")


def solve(build, path, e, cfg, seed, arm):
    env = os.environ.copy()
    env.pop("SAT_HOLDOUT_G", None)
    libpath = "DYLD_LIBRARY_PATH" if platform.system() == "Darwin" else "LD_LIBRARY_PATH"
    env[libpath] = str(build / "lib") + os.pathsep + env.get(libpath, "")
    mask = MODES[arm][0]
    cmd = [build / "bin/holdout_runner", path, "Baseline", str(seed), "1",
           str(cfg["dt"]), str(cfg["seconds"]), f"--color={mask}"]
    if cfg["trace"]:
        cmd.append("--trace")
    start = time.perf_counter()
    p = subprocess.run(cmd, text=True, capture_output=True, timeout=cfg["seconds"] + 180, env=env)
    elapsed = time.perf_counter() - start
    if p.returncode:
        raise RuntimeError(f"{path} {arm} {seed} {p.stderr[-1500:]}")
    r = json.loads(p.stdout)
    r.update({k: e[k] for k in ("name", "file", "family", "sha256")})
    r.update({k: cfg[k] for k in ("dt", "seconds", "suite")})
    r.update(mode="Baseline", seed=seed, arm=arm, mask=mask, wall_s=elapsed,
             events=[x for x in p.stderr.splitlines() if x.startswith(TRACE)])
    verify(r, e, cfg)
    return r


def run(suite, build, folder, jobs):
    entries = inputs(suite)
    cfg = dict(**protocol(suite, entries), binaries=binaries(build), sources=fingerprint(),
               jobs=jobs, platform=platform.platform(), parent=subprocess.check_output(
                   ["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip())
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def batch(i, e):
        path = verified_path(e)
        results = []
        arms = list(cfg["modes"])
        for j, seed in enumerate(cfg["seeds"]):
            shift = (i + j) % len(arms)
            for a in arms[shift:] + arms[:shift]:
                results.append(solve(build, path, e, cfg, seed, a))
        check_model(e["name"], results)
        return results

    split = jobs > 1 and any(e["bytes"] >= LARGE_BYTES for e in entries)
    with (ThreadPoolExecutor(jobs - int(split)) as small, ThreadPoolExecutor(1) as large,
          (folder / "results.jsonl").open("x") as stream):
        tasks = [(large if split and e["bytes"] >= LARGE_BYTES else small).submit(batch, i, e)
                 for i, e in enumerate(entries)]
        for j, future in enumerate(as_completed(tasks), 1):
            rows = future.result()
            for row in rows:
                print(json.dumps(row, allow_nan=False), file=stream)
            stream.flush()
            print(suite, j, len(entries), rows[0]["name"], flush=True)
    if cfg["sources"] != fingerprint() or cfg["binaries"] != binaries(build):
        raise RuntimeError("Build changed during run")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("suite", choices=DESIGN)
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=1)
    args = ap.parse_args()
    if args.jobs < 1 or (args.jobs > 1 and args.suite == "proof"):
        ap.error("Use positive jobs and run proof serially")
    run(args.suite, args.build.resolve(), args.out / args.suite, args.jobs)
