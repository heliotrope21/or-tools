"""Run all arms on identical original models, with a frozen input manifest."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "forced_bound"))
import experiment as previous
from experiment import LARGE_BYTES, ROOT, digest, measure

PLAN = json.loads((HERE / "protocol.json").read_text())
if digest(HERE / "manifest.json") != PLAN["manifest_sha256"]:
    raise ValueError("Changed blind cohort")
BLIND = json.loads((HERE / "manifest.json").read_text())
measure.MODES.update({label: tuple(mode) for label, mode in PLAN["arms"].items()})


def sources():
    files = [HERE / p for p in ("run_trial.py", "prepare.py", "manifest.json",
                                "bench.cmake", "protocol.json")]
    files.extend([HERE.parent / "native_cuts/measure.py", ROOT / "ortools/sat/BUILD.bazel"])
    return previous.sources() | {str(f.relative_to(ROOT)): digest(f) for f in files}


def entries(suite):
    return BLIND if suite == "blind" else previous.schedule(suite)[0]


def path_for(suite, e, base):
    if suite == "blind":
        return base / "native-primal-inputs" / e["file"]
    return previous.input_path(suite, e, base / "forced-models", base / "h-old-inputs")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("suite", choices=PLAN["suites"])
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--jobs", type=int, default=1)
    args = ap.parse_args()
    suite = args.suite
    if args.jobs < 1 or (suite in ("focus", "proof") and args.jobs > 1):
        ap.error("Need a positive job count and serial focus and proof runs")
    cfg = PLAN["suites"][suite]
    cases = entries(suite)
    b = args.build.resolve()
    ext = "dylib" if platform.system() == "Darwin" else "so"
    files = [b / "bin/holdout_runner", b / f"lib/libortools_core.{ext}",
             b / "holdout_runner.cc", b / "symmetries_with_fallback.cc"]
    binaries = {p.name: digest(p) for p in files}
    info = dict(cfg, suite=suite, jobs=args.jobs, workers=1, seconds=60,
                modes={k: measure.MODES[k] for k in cfg["arms"]}, sources=sources(),
                binaries=binaries, platform=platform.platform(),
                commit=subprocess.check_output(["git", "rev-parse", "HEAD"],
                                               cwd=ROOT, text=True).strip())
    dest = args.out / suite
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "config.json").write_text(json.dumps(info, indent=2) + "\n")

    def execute(i, e):
        path = path_for(suite, e, args.inputs.resolve())
        if digest(path) != e["sha256"]:
            raise ValueError(f"Changed input {path}")
        rows = []
        arms = cfg["arms"]
        for offset, seed in enumerate(cfg["seeds"]):
            shift = (i + offset) % len(arms)
            for arm in arms[shift:] + arms[:shift]:
                rows.append(measure.solve(b, path, e, suite, seed, arm, cfg["dt"]))
        return rows

    split = suite == "screen" and args.jobs > 1
    with (ThreadPoolExecutor(args.jobs - int(split)) as pool, ThreadPoolExecutor(1) as large,
          (dest / "results.jsonl").open("x") as stream):
        jobs = [(large if split and e.get("bytes", 0) >= LARGE_BYTES else pool).submit(execute, i, e)
                for i, e in enumerate(cases)]
        for i, job in enumerate(as_completed(jobs), 1):
            rows = job.result()
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=stream)
            stream.flush()
            print(suite, i, len(jobs), rows[0]["name"], flush=True)
    if binaries != {p.name: digest(p) for p in files} or info["sources"] != sources():
        raise RuntimeError("Changed build or sources")


if __name__ == "__main__":
    main()
