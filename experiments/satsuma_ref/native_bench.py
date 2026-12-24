"""Run five CP-SAT symmetry configurations on paired, fixed inputs."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import platform
import subprocess
import time

from adaptive_bench import COD, NOIP
from run import DATA, HERE, MANIFEST, ROOT, digest

MODES = ["Baseline", "Level4", "NativeLex", "Adaptive", "Hybrid"]
SUITES = ("screen", "focus", "portfolio", "proof")
LARGE_BYTES = 40_000_000


def roster():
    manifest = DATA / "manifest.json"
    if digest(manifest) != MANIFEST:
        raise ValueError("Unexpected CP-SAT2027 manifest")
    entries = {r["file"]: r for r in json.loads(manifest.read_text())["instances"]
               if "cryptanalysis" not in r["file"].lower()}
    if len(entries) != 198 or not {*NOIP, COD}.issubset(entries):
        raise ValueError("Unexpected eligible roster")
    return entries


def plan(suite, entries):
    seeds = [1, 2, 3]
    if suite == "screen":
        return {name: MODES for name in entries}, [1], 1, 0.5, 60
    if suite == "focus":
        return {name: MODES for name in [*NOIP, COD]}, seeds, 1, 2, 60
    if suite == "portfolio":
        return {COD: MODES}, seeds, 8, 0, 1.5
    if suite == "proof":
        return {name: MODES for name in NOIP}, seeds, 1, 180, 120
    raise ValueError(f"Unknown suite {suite}")


def sources():
    paths = [HERE / f for f in ("reference.cc", "reference.h", "runner.cc",
                                "CMakeLists.txt", "native_bench.py")]
    paths.extend(ROOT / "ortools/sat" / f for f in (
        "cp_model_symmetries.cc", "cp_model_symmetries.h",
        "sat_parameters.proto", "cp_model_presolve.cc", "cp_model_solver_helpers.cc"))
    return {str(path.relative_to(ROOT)): digest(path) for path in paths}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=SUITES)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if args.jobs < 1 or (args.suite in ("focus", "portfolio") and args.jobs != 1):
        parser.error("Use positive jobs for screen/proof, one job for focus/portfolio")
    entries = roster()
    modes, seeds, workers, dt, seconds = plan(args.suite, entries)
    build = args.build.resolve()
    exe = build / "bin/ref_runner"
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(build / "lib")
    config = dict(suite=args.suite, modes=modes, seeds=seeds, workers=workers,
                  jobs=args.jobs, dt=dt, seconds=seconds, manifest=MANIFEST,
                  platform=platform.platform(), binary=digest(exe), sources=sources(),
                  commit=subprocess.check_output(
                      ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "config.json").write_text(json.dumps(config, indent=2) + "\n")

    def run_file(index, name):
        item = entries[name]
        path = DATA / name
        if path.stat().st_size != item["bytes"] or digest(path) != item["sha256"]:
            raise ValueError(f"Changed input {name}")
        rows = []
        labels = modes[name]
        for offset, seed in enumerate(seeds):
            # Rotate the first mode as in the previous paired evaluation.
            shift = (index + offset) % len(labels)
            for label in labels[shift:] + labels[:shift]:
                cmd = [exe, path, label, str(seed), str(workers), str(dt), str(seconds)]
                start = time.perf_counter()
                job = subprocess.run(cmd, capture_output=True, env=env, timeout=300, text=True)
                wall = time.perf_counter() - start
                if job.returncode:
                    raise RuntimeError(f"{name} {label} seed={seed} {job.stderr[-1800:]}")
                r = json.loads(job.stdout)
                if r["checked"] != (r["status"] in ("FEASIBLE", "OPTIMAL")):
                    raise ValueError(f"Solution check missing for {name}")
                rows.append(dict(file=name, mode=label, seed=seed,
                                 sha256=item["sha256"], wall_s=wall, **r))
                if args.suite != "screen":
                    print(name, seed, label, r["status"], r["objective"], r["bound"],
                          r["dtime"], r["lex"], r["native_lex"], flush=True)
        return rows

    # Each task owns a file for all seeds and modes. For a parallel screen,
    # reserve one worker for the largest inputs, limiting their concurrency.
    split = args.suite == "screen" and args.jobs > 1
    failed = []
    with (ThreadPoolExecutor(max_workers=args.jobs - int(split)) as small,
          ThreadPoolExecutor(max_workers=1) as large,
          (args.out / "results.jsonl").open("x") as out):
        tasks = {}
        for i, name in enumerate(modes):
            pool = large if split and entries[name]["bytes"] >= LARGE_BYTES else small
            tasks[pool.submit(run_file, i, name)] = name
        for i, task in enumerate(as_completed(tasks), 1):
            try:
                for r in task.result():
                    print(json.dumps(r, allow_nan=False), file=out)
                out.flush()
            except Exception as exc:
                failed.append(f"{tasks[task]} {exc}")
                print(failed[-1], flush=True)
            if i % 10 == 0 or i == len(tasks):
                print(f"{i}/{len(tasks)} inputs, {len(failed)} failed", flush=True)
    if failed:
        (args.out / "errors.txt").write_text("\n".join(failed) + "\n")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
