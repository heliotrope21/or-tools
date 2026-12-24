"""Run six native CP-SAT symmetry variants on the eligible fixed roster."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import platform
import subprocess
import time

from native_bench import COD, LARGE_BYTES, NOIP, roster, sources as native_sources
from run import DATA, HERE, MANIFEST, ROOT, digest

MODES = ("Baseline", "Hybrid", "Stabilizer", "RowColumn", "Combined", "Auto")
ARMS = dict(zip(MODES, "ABCDEF"))
SUITES = ("screen", "focus", "portfolio")
PORTFOLIO = (COD, "mps/supportcase18.mps", "fzn/gbac--csplib12-gbac.fzn",
             "fzn/gbac--UD6-gbac.fzn")


def sources():
    paths = native_sources()
    sat = ROOT / "ortools/sat"
    for path in (HERE / "structural_bench.py", sat / "symmetry_util.cc",
                 sat / "symmetry_util.h", sat / "linear_programming_constraint.cc"):
        paths[str(path.relative_to(ROOT))] = digest(path)
    return paths


def extra_files(paths, entries):
    # Pure path operations only. Never stat or hash a caller-supplied path.
    names = []
    for path in paths:
        p = Path(path)
        if p.is_absolute():
            p = p.relative_to(DATA)
        elif p.is_relative_to(DATA.relative_to(ROOT)):
            p = p.relative_to(DATA.relative_to(ROOT))
        name = p.as_posix()
        if name not in entries:
            raise ValueError(f"Not on the eligible manifest: {name}")
        if name not in PORTFOLIO and name not in NOIP and name not in names:
            names.append(name)
    return names


def plan(suite, entries, extra=()):
    if extra and suite != "focus":
        raise ValueError("--extra applies to focus only")
    if suite == "screen":
        files, seeds, workers, dt, seconds = entries, [1], 1, 0.5, 60
    elif suite == "focus":
        files = [*PORTFOLIO, *NOIP, *extra_files(extra, entries)]
        seeds, workers, dt, seconds = [1, 2, 3], 1, 2, 60
    elif suite == "portfolio":
        files, seeds, workers, dt, seconds = PORTFOLIO, [1, 2, 3], 8, 0, 1.5
    else:
        raise ValueError(f"Unknown suite {suite}")
    if not set(files).issubset(entries):
        raise ValueError(f"Missing eligible inputs {set(files) - entries.keys()}")
    return {f: list(MODES) for f in files}, seeds, workers, dt, seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=SUITES)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--jobs", type=int, help="Default 5 for screen, 1 otherwise")
    parser.add_argument("--extra", nargs="+", action="extend", default=[],
                        help="Additional eligible CP-SAT2027 paths for focus")
    args = parser.parse_args()
    jobs = args.jobs if args.jobs is not None else (5 if args.suite == "screen" else 1)
    if jobs < 1 or (args.extra and args.suite != "focus"):
        parser.error("Use positive jobs and specify --extra only for focus")
    entries = roster()
    extra = extra_files(args.extra, entries)
    modes, seeds, workers, dt, seconds = plan(args.suite, entries, extra)
    build = args.build.resolve()
    exe = build / "bin/native_runner"
    core = build / "lib" / ("libortools_core.dylib" if platform.system() == "Darwin"
                            else "libortools_core.so")
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(build / "lib")
    cfg = dict(suite=args.suite, modes=modes, seeds=seeds, workers=workers,
               jobs=jobs, extra=extra, dt=dt, seconds=seconds, manifest=MANIFEST,
               platform=platform.platform(), binary=digest(exe), sources=sources(),
               core=digest(core) if core.is_file() else None,
               commit=subprocess.check_output(
                   ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def run_file(index, name):
        item = entries[name]
        path = DATA / name
        if path.stat().st_size != item["bytes"] or digest(path) != item["sha256"]:
            raise ValueError(f"Changed input {name}")
        rows = []
        labels = modes[name]
        for offset, seed in enumerate(seeds):
            # Keep the six runs serial and rotate the first mode for each pair.
            shift = (index + offset) % len(labels)
            for label in labels[shift:] + labels[:shift]:
                cmd = [exe, path, label, str(seed), str(workers), str(dt), str(seconds)]
                start = time.perf_counter()
                try:
                    job = subprocess.run(cmd, capture_output=True, env=env, timeout=300, text=True)
                    wall = time.perf_counter() - start
                    if job.returncode:
                        raise RuntimeError(f"exit={job.returncode} {job.stderr[-1800:]}")
                    r = json.loads(job.stdout)
                    if r["checked"] != (r["status"] in ("FEASIBLE", "OPTIMAL")):
                        raise ValueError("Missing solution check")
                    json.dumps(r, allow_nan=False)
                except (OSError, subprocess.TimeoutExpired, RuntimeError, ValueError, KeyError) as exc:
                    # A process error is never an UNKNOWN. Keep the other modes.
                    wall = time.perf_counter() - start
                    r = {"error": str(exc)}
                rows.append(dict(file=name, mode=label, seed=seed, sha256=item["sha256"],
                                 wall_s=wall, **r))
                if args.suite != "screen" or "error" in r:
                    print(name, seed, label, r.get("status", "ERROR"), r.get("objective"),
                          r.get("bound"), r.get("dtime"), r.get("error", ""), flush=True)
        return rows

    split = args.suite == "screen" and jobs > 1
    failed = 0
    # A separate queue caps simultaneous large input conversions at one.
    with (ThreadPoolExecutor(max_workers=jobs - int(split)) as small,
          ThreadPoolExecutor(max_workers=1) as large,
          (args.out / "results.jsonl").open("x") as out,
          (args.out / "failures.jsonl").open("x") as errors):
        tasks = []
        for i, name in enumerate(modes):
            pool = large if split and entries[name]["bytes"] >= LARGE_BYTES else small
            tasks.append(pool.submit(run_file, i, name))
        for i, task in enumerate(as_completed(tasks), 1):
            for row in task.result():
                error = "error" in row
                failed += int(error)
                print(json.dumps(row, allow_nan=False), file=errors if error else out)
            out.flush()
            errors.flush()
            if i % 10 == 0 or i == len(tasks):
                print(f"{i}/{len(tasks)} inputs, {failed} failed runs", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
