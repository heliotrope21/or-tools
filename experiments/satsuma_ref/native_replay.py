"""Check the no-dejavu executable against the five-arm deterministic screen."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import subprocess
import time

from adaptive_bench import COD, NOIP, TRACE
from native_bench import LARGE_BYTES, roster, sources
from native_report import SEARCH, check_row
from run import DATA, HERE, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=HERE / "results/native")
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    entries = roster()
    build = args.build.resolve()
    exe = build / "bin/native_runner"
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(build / "lib")
    cfg = json.loads((args.root / "screen/config.json").read_text())
    if cfg["sources"] != sources() or cfg["workers"] != 1 or cfg["seeds"] != [1]:
        raise ValueError("The sources or screen parameters changed")
    rows = (args.root / "screen/results.jsonl").read_text().splitlines()
    expected = {r["file"]: r for r in map(json.loads, rows) if r["mode"] == "NativeLex"}
    if expected.keys() != entries.keys():
        raise ValueError("Unexpected roster")
    replay = args.root / "standalone"
    replay.mkdir(exist_ok=False)
    keys = (*SEARCH, "proto_sha256", "native_lex", "checked", "vars", "cts", "sense")
    # The reference target is optional. The native link line must be free of
    # both the reference strategy library and its header-only detector.
    link = build / "CMakeFiles/native_runner.dir/link.txt"
    if link.exists() and any(s in link.read_text() for s in ("ref_strategy", "dejavu")):
        raise ValueError("Reference strategy linked in native executable")
    libraries = {f.name: digest(f) for f in sorted((build / "lib").glob("libortools*"))
                 if f.is_file() and not f.is_symlink()}
    config = dict(binary=digest(exe), libraries=libraries, jobs=args.jobs,
                  fields=keys, screen_config=digest(args.root / "screen/config.json"))
    (replay / "config.json").write_text(json.dumps(config, indent=2) + "\n")

    def verify(name):
        path = DATA / name
        if digest(path) != entries[name]["sha256"]:
            raise ValueError(f"Changed input {name}")
        cmd = [exe, path, "NativeLex", "1", "1", str(cfg["dt"]), str(cfg["seconds"])]
        trace = name in (*NOIP, COD)
        if trace:
            cmd.append("--trace")
        start = time.perf_counter()
        job = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=300)
        if job.returncode:
            raise RuntimeError(f"{name} {job.stderr[-1000:]}")
        row = dict(file=name, sha256=entries[name]["sha256"], mode="NativeLex",
                   seed=1, wall_s=time.perf_counter() - start, **json.loads(job.stdout))
        check_row(row, entries[name]["sha256"], 1)
        if trace:
            lines = [line for line in job.stderr.splitlines()
                     if TRACE.match(line) or line.startswith("[AdaptiveLex]")]
            (replay / (path.stem + ".log")).write_text("\n".join(lines) + "\n")
        diff = [k for k in keys if row[k] != expected[name][k]]
        return dict(file=name, differences=diff, **{k: row[k] for k in keys})

    # Keep large instances out of the same queue as small jobs.
    with (ThreadPoolExecutor(max_workers=max(1, args.jobs - 1)) as small,
          ThreadPoolExecutor(max_workers=1) as large,
          (replay / "verified.jsonl").open("x") as out):
        tasks = []
        for name, item in entries.items():
            pool = large if args.jobs > 1 and item["bytes"] >= LARGE_BYTES else small
            tasks.append(pool.submit(verify, name))
        errors = 0
        for task in tasks:
            result = task.result()
            errors += bool(result["differences"])
            print(json.dumps(result), file=out, flush=True)
    print(f"Standalone native replay: {len(entries)} models, {errors} mismatches")
    if errors:
        raise SystemExit(1)
    # Include a full orbit trace. The screen may stop during the first
    # presolve round, before the 614 Boolean fixings are all visible.
    focus = [json.loads(line) for line in
             (args.root / "focus/results.jsonl").read_text().splitlines()]
    for mode in ("Baseline", "NativeLex", "Hybrid"):
        ref = next(r for r in focus
                   if r["file"] == COD and r["seed"] == 1 and r["mode"] == mode)
        p = subprocess.run([exe, DATA / COD, mode, "1", "1", "2", "60", "--trace"],
                           capture_output=True, env=env, check=True, text=True, timeout=300)
        row = json.loads(p.stdout)
        if any(ref[k] != row[k] for k in keys):
            raise ValueError(f"Trace mismatch {mode}")
        trace = [s for s in p.stderr.splitlines()
                 if TRACE.match(s) or s.startswith("[AdaptiveLex]")]
        (replay / f"cod105.{mode}.log").write_text("\n".join(trace) + "\n")


if __name__ == "__main__":
    main()
