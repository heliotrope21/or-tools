"""Evaluate the fixed H policy on fresh graphs and on previous controls."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import platform
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "native_cuts"))
import measure
from measure import DATA, ROOT, LARGE_BYTES, digest, NOIP

PROTOCOL = json.loads((HERE / "protocol.json").read_text())
FRESH = json.loads((HERE / "manifest.json").read_text())
if [e["name"] for e in FRESH] != PROTOCOL["fresh"]:
    raise ValueError("Unexpected fresh cohort")

# Hybrid requests lex after orbit on satisfaction only. The solver turns
# lex off on objective models. H never requests structural stabilization.
measure.MODES["H"] = ("Hybrid", 8)


def sources():
    paths = [HERE / n for n in ("experiment.py", "h.cmake", "prepare.py",
                                 "protocol.json", "manifest.json")]
    return measure.sources() | {str(f.relative_to(ROOT)): digest(f) for f in paths}


def schedule(suite):
    if suite == "proof":
        data = [e for e in measure.plan("focus")[0] if e["name"] == NOIP[0]]
    elif suite == "fresh":
        data = FRESH
    else:
        data = measure.plan(suite)[0]
    return data, PROTOCOL["suites"][suite]


def input_path(suite, e, models, previous):
    if suite in ("focus", "proof", "screen"):
        # Only the eligible, hash-checked manifest from measure.plan().
        return DATA / e["file"]
    if e["family"] == "native":
        return ROOT / e["file"]
    return (models if suite == "fresh" else previous) / e["file"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=PROTOCOL["suites"])
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    suite = args.suite
    if args.jobs < 1 or (suite == "proof" and args.jobs != 1):
        parser.error("Positive jobs required, proof must be serial")
    entries, cfg = schedule(suite)
    build = args.build.resolve()
    ext = "dylib" if platform.system() == "Darwin" else "so"
    files = [build / "bin/holdout_runner", build / f"lib/libortools_core.{ext}",
             build / "holdout_runner.cc", build / "symmetries_with_fallback.cc"]
    binaries = {p.name: digest(p) for p in files}
    info = dict(cfg, suite=suite, jobs=args.jobs, workers=1, seconds=60,
                modes={k: measure.MODES[k] for k in cfg["arms"]},
                commit=subprocess.check_output(["git", "rev-parse", "HEAD"],
                                               cwd=ROOT, text=True).strip(),
                binaries=binaries, sources=sources(), platform=platform.platform())
    folder = args.out / suite
    folder.mkdir(exist_ok=False, parents=True)
    (folder / "config.json").write_text(json.dumps(info, indent=2) + "\n")

    def one(i, e):
        path = input_path(suite, e, args.models, args.previous)
        if digest(path) != e["sha256"]:
            raise ValueError(f"Input changed: {e['name']}")
        arms = cfg["arms"]
        results = []
        for j, seed in enumerate(cfg["seeds"]):
            shift = (i + j) % len(arms)
            for arm in arms[shift:] + arms[:shift]:
                r = measure.solve(build, path, e, suite, seed, arm, cfg["dt"])
                results.append(r)
        return results

    split = suite == "screen" and args.jobs > 1
    with (ThreadPoolExecutor(args.jobs - int(split)) as pool, ThreadPoolExecutor(1) as large,
          (folder / "results.jsonl").open("x") as f):
        jobs = [(large if split and e["bytes"] >= LARGE_BYTES else pool).submit(one, i, e)
                for i, e in enumerate(entries)]
        for i, task in enumerate(as_completed(jobs), 1):
            rows = task.result()
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=f)
            f.flush()
            print(suite, i, len(jobs), rows[0]["name"],
                  [(r["seed"], r["lb"], r["status"]) for r in rows if r["arm"] == "H"],
                  flush=True)
    if binaries != {p.name: digest(p) for p in files} or info["sources"] != sources():
        raise RuntimeError("Solver or sources changed during execution")


if __name__ == "__main__":
    main()
