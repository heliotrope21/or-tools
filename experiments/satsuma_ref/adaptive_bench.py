"""Run a fixed, paired adaptive evaluation or its serial diagnostic suites."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import time

from run import DATA, HERE, MANIFEST, ROOT, digest

NOIP = ["mps/no-ip-64999.mps", "mps/no-ip-65059.mps"]
COD = "mps/cod105.mps"
PAIR = ["Baseline", "Adaptive"]
TRACE = re.compile(r"^(Generator |Lex prefix |Initial |Presolved |#Variables:|"
                   r"#kAtMostOne:|#Bound|\[Symmetry\]|  - rule 'symmetry:|"
                   r"status:|objective:|best_bound:|conflicts:|lp_iterations:|"
                   r"deterministic_time:)")


def plan(suite, entries):
    # Each row specifies the labels and complete command-line options.
    if suite == "screen":
        return {f: PAIR for f in entries}, [1], 1, 0.5, 60
    if suite == "proof":
        return {f: PAIR for f in NOIP}, [1, 2, 3], 1, 30, 60
    if suite == "extended":
        return {NOIP[1]: PAIR}, [1, 2, 3], 1, 180, 120
    if suite == "portfolio":
        return {COD: [*PAIR, "NoSym", "Lex"]}, [1, 2, 3], 0, 0, 1.5
    common = [*PAIR, "NoSym", "Lex", "Lex --no-sym", "Lex --depth=1"]
    noip = common + ["Lex --reverse", "Lex --swaps-only", "Lex --star",
                     "Lex --chain", "Lex --star --swaps-only --depth=3",
                     "Lex --chain --swaps-only --depth=1"]
    cod = common + ["Baseline --no-lp", "Lex --no-lp"]
    return {COD: cod, **{f: noip for f in NOIP}}, [1, 2, 3], 1, 2, 60


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=["screen", "diagnose", "proof", "portfolio", "extended"])
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if args.jobs < 1 or (args.suite != "screen" and args.jobs != 1):
        parser.error("Use positive jobs for the screen, one job for serial diagnostics")
    manifest = DATA / "manifest.json"
    if digest(manifest) != MANIFEST:
        raise ValueError("Unexpected CP-SAT2027 manifest")
    entries = {r["file"]: r for r in json.loads(manifest.read_text())["instances"]
               if "cryptanalysis" not in r["file"].lower()}
    if len(entries) != 198:
        raise ValueError("Unexpected eligible roster")
    modes, seeds, workers, dt, seconds = plan(args.suite, entries)
    build = args.build.resolve()
    exe = build / "bin/ref_runner"
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(build / "lib")
    config = dict(suite=args.suite, modes=modes, seeds=seeds, workers=workers,
                  jobs=args.jobs, dt=dt, seconds=seconds, manifest=MANIFEST,
                  platform=platform.platform(), binary=digest(exe),
                  sources={f: digest(HERE / f) for f in
                           ("reference.cc", "reference.h", "runner.cc", "CMakeLists.txt")},
                  commit=subprocess.check_output(
                      ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    trace = args.suite == "diagnose"
    if trace:
        (args.out / "trace").mkdir()

    def run_file(index, name):
        path = DATA / name
        item = entries[name]
        if path.stat().st_size != item["bytes"] or digest(path) != item["sha256"]:
            raise ValueError(f"Changed input {name}")
        rows = []
        labels = modes[name]
        for offset, seed in enumerate(seeds):
            shift = (index + offset) % len(labels)
            for label in labels[shift:] + labels[:shift]:
                mode, *flags = label.split()
                cmd = [exe, path, mode, str(seed), str(workers), str(dt), str(seconds), *flags]
                if trace:
                    cmd.append("--trace")
                start = time.perf_counter()
                job = subprocess.run(cmd, capture_output=True, env=env, timeout=300, text=True)
                wall = time.perf_counter() - start
                if job.returncode:
                    raise RuntimeError(f"{name} {label} seed={seed} {job.stderr[-1800:]}")
                r = json.loads(job.stdout)
                if r["checked"] != (r["status"] in ("FEASIBLE", "OPTIMAL")):
                    raise ValueError(f"Solution check missing for {name}")
                if trace and seed == 1:
                    lines = [s for s in job.stderr.splitlines() if TRACE.match(s)]
                    file = f"{path.stem}.{label.replace(' ', '_')}.log"
                    (args.out / "trace" / file).write_text("\n".join(lines) + "\n")
                rows.append(dict(file=name, mode=label, seed=seed,
                                 sha256=item["sha256"], wall_s=wall, **r))
                if args.suite == "extended":
                    print(name, seed, label, r["status"], r["dtime"], flush=True)
        return rows

    failed = []
    # A separate queue caps concurrency for the largest inputs at one.
    with (ThreadPoolExecutor(max_workers=max(1, args.jobs - 1)) as small,
          ThreadPoolExecutor(max_workers=1) as large,
          (args.out / "results.jsonl").open("x") as out):
        tasks = {}
        for i, name in enumerate(modes):
            pool = large if args.jobs > 1 and entries[name]["bytes"] >= 40_000_000 else small
            tasks[pool.submit(run_file, i, name)] = name
        for i, task in enumerate(as_completed(tasks), 1):
            try:
                for r in task.result():
                    out.write(json.dumps(r, allow_nan=False) + "\n")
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
