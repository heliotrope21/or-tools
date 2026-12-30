"""Local Warehouse screen followed by two locked FlatZinc cohorts."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "packing_expand"))
import run_expand as old
from run_expand import LARGE_BYTES, ROOT, binaries, digest, measure

PLAN = json.loads((HERE / "protocol.json").read_text())
if digest(HERE / "manifest.json") != PLAN["manifest_sha256"]:
    raise ValueError("Changed input manifest")
BLIND = json.loads((HERE / "manifest.json").read_text())
if digest(HERE / "sym_manifest.json") != PLAN["sym_sha256"]:
    raise ValueError("Changed pair manifest")
PAIRS = json.loads((HERE / "sym_manifest.json").read_text())
measure.MODES.update({k: tuple(v) for k, v in PLAN["arms"].items()})


def sources():
    files = [HERE / f for f in ("run_warehouse.py", "prepare.py", "protocol.json", "manifest.json",
                                "bench.cmake", "sym_inputs.py", "sym_manifest.json")]
    files += [ROOT / "ortools/sat" / f for f in (
        "warehouse.cc", "packing_assignment.cc", "packing_assignment.h", "BUILD.bazel", "cp_model_solver.cc", "cp_model_presolve.cc",
        "cp_model_solver_helpers.cc", "sat_parameters.proto")]
    return old.sources() | {str(f.relative_to(ROOT)): digest(f) for f in files}


def cases(suite):
    if suite == "blind":
        return BLIND
    if suite == "pairs":
        return PAIRS
    fixed = old.cases("screen")
    if suite == "local":
        return [e for e in fixed if e["name"].startswith("fzn/warehouse--")]
    return fixed


def path_for(suite, e, base):
    if suite in ("blind", "pairs"):
        return base / ("warehouse-blind" if suite == "blind" else "warehouse-sym") / e["file"]
    return old.path_for("screen", e, base)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("suite", choices=PLAN["suites"])
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--jobs", type=int, default=1)
    args = ap.parse_args()
    suite = args.suite
    cfg = PLAN["suites"][suite]
    if args.jobs < 1:
        ap.error("Use a positive job count")
    b = args.build.resolve()
    info = dict(cfg, suite=suite, jobs=args.jobs, workers=1, seconds=60, sources=sources(),
                binaries=binaries(b), platform=platform.platform(), modes=PLAN["arms"],
                commit=subprocess.check_output(["git", "rev-parse", "HEAD"],
                                               cwd=ROOT, text=True).strip())
    dest = args.out / suite
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "config.json").write_text(json.dumps(info, indent=2) + "\n")

    def run(i, e):
        path = path_for(suite, e, args.inputs.resolve())
        if digest(path) != e["sha256"]:
            raise ValueError(f"Changed input {path}")
        arms = cfg["arms"]
        results = []
        for j, seed in enumerate(cfg["seeds"]):
            shift = (i + j) % len(arms)
            for arm in arms[shift:] + arms[:shift]:
                results.append(measure.solve(b, path, e, suite, seed, arm, cfg["dt"]))
        return results

    split = suite == "screen" and args.jobs > 1
    with (ThreadPoolExecutor(args.jobs - int(split)) as pool, ThreadPoolExecutor(1) as large,
          (dest / "results.jsonl").open("x") as stream):
        jobs = [(large if split and e.get("bytes", 0) >= LARGE_BYTES else pool).submit(run, i, e)
                for i, e in enumerate(cases(suite))]
        for i, job in enumerate(as_completed(jobs), 1):
            rows = job.result()
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=stream)
            stream.flush()
            print(suite, i, len(jobs), rows[0]["name"], flush=True)
    if info["binaries"] != binaries(b) or info["sources"] != sources():
        raise RuntimeError("Sources or binaries changed during a run")


if __name__ == "__main__":
    main()
