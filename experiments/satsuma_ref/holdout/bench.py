"""Run predeclared holdout arms serially per instance, parallel across instances."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

from models import HERE, ROOT, digest

sys.path.insert(0, str(HERE.parent))
from structural_bench import sources
from structural_report import check_row

PROTOCOL = json.loads((HERE / "protocol.json").read_text())
CASES = json.loads((HERE / "manifest.json").read_text())
MODES = PROTOCOL["modes"]


def fingerprint():
    files = [HERE / p for p in ("bench.py", "holdout.cmake", "instrument.py", "bip.h", "relax.cc",
                                "manifest.json", "protocol.json", "models.py", "packing.py")]
    files.extend(HERE.parent / p for p in ("fallback.patch", "fallback.cmake"))
    return sources() | {str(f.relative_to(ROOT)): digest(f) for f in files}


def schedule(suite, out):
    if suite == "extended":
        selected = {}
        for kind in PROTOCOL["suites"]:
            for r in map(json.loads, (out / (kind + ".jsonl")).read_text().splitlines()):
                if r.get("fallback"):
                    selected.setdefault(r["name"], set()).update(
                        ("FL", "GL") if r["strong"] else ("F", "G"))
        return 10, [1, 2, 3], 60, {k: sorted(v) for k, v in selected.items()}
    if suite == "lp":
        return 0, [0], 0, {e["name"]: ["LP"] for e in CASES if e["family"] != "native"}
    cfg = PROTOCOL["suites"][suite]
    return cfg["dt"], cfg["seeds"], cfg["seconds"], {
        e["name"]: PROTOCOL["native_arms"] if e["family"] == "native" else list(MODES) for e in CASES}


def run(build, path, entry, suite, seed, arm, dt, seconds):
    env = dict(os.environ)
    env.pop("SAT_HOLDOUT_G", None)
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(build / "lib")
    info = dict(suite=suite, name=entry["name"], file=entry["file"], family=entry["family"],
                sha256=entry["sha256"], arm=arm, seed=seed)
    if arm == "LP":
        cmd = [build / "bin/holdout_lp", path]
    else:
        mode, use_g, strong = MODES[arm]
        info.update(mode=mode, use_g=use_g, strong=strong)
        if use_g:
            env["SAT_HOLDOUT_G"] = "1"
        cmd = [build / "bin/holdout_runner", path, mode, str(seed), "1", str(dt), str(seconds), "--trace"]
        if strong:
            cmd.append("--strong")
    start = time.perf_counter()
    job = subprocess.run(cmd, capture_output=True, text=True, timeout=150, env=env)
    info["wall_s"] = time.perf_counter() - start
    if job.returncode:
        raise RuntimeError(f"{info}: {job.returncode} {job.stderr[-1000:]}")
    r = info | json.loads(job.stdout)
    if arm == "LP":
        return r
    check_row(r, info["sha256"], 1)
    events = [line for line in job.stderr.splitlines() if line.startswith(
        ("[Symmetry] Num fixable", "[Structural]", "[RowColumn]", "[StabilizerFallback]",
         "[Symmetry] Found orbitope", "#RootLP", "#SettledLP"))]
    r["fallback"] = any(line.startswith("[StabilizerFallback]") for line in events)
    r["events"] = [line for line in events if not line.startswith("#SettledLP")][:16]
    root = re.search(r"^#SettledLP\s+[\d.]+s\s+([-+eE\d.]+)", job.stderr, re.M)
    r["settled_lp"] = float(root[1]) if root else None
    r["witness"] = next((s[7:].strip() for s in job.stderr.splitlines()
                         if s.startswith("WITNESS")), None)
    if r["fallback"] and not use_g:
        raise ValueError("Unexpected fallback")
    if entry["family"] != "native" and (r["witness"] is not None) != r["checked"]:
        raise ValueError("Missing witness")
    return r


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    b, out = args.build.resolve(), args.out
    core = b / "lib" / ("libortools_core.dylib" if platform.system() == "Darwin" else "libortools_core.so")
    binaries = {p.name: digest(p) for p in (b / "bin/holdout_runner", b / "bin/holdout_lp", core)
                if p.is_file()}
    cfg = dict(sources=fingerprint(), binaries=binaries, platform=platform.platform(), jobs=args.jobs,
               git=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    out.mkdir(parents=True, exist_ok=False)
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    for suite in ("screen", "lp", "main", "extended"):
        dt, seeds, seconds, plans = schedule(suite, out)

        def execute(index, entry):
            name = entry["name"]
            path = (ROOT if entry["family"] == "native" else args.models) / entry["file"]
            if digest(path) != entry["sha256"]:
                raise ValueError(f"Changed input {name}")
            labels = plans[name]
            result = []
            for i, seed in enumerate(seeds):
                k = (index + i) % len(labels)
                for label in labels[k:] + labels[:k]:
                    result.append(run(b, path, entry, suite, seed, label, dt, seconds))
            return result

        with (ThreadPoolExecutor(max_workers=args.jobs) as pool,
              (out / (suite + ".jsonl")).open("x") as stream):
            jobs = [pool.submit(execute, i, entry) for i, entry in enumerate(CASES)
                    if entry["name"] in plans]
            for i, task in enumerate(as_completed(jobs), 1):
                rows = task.result()
                for r in rows:
                    print(json.dumps(r, allow_nan=False), file=stream)
                stream.flush()
                print(suite, i, len(jobs), rows[0]["name"],
                      sum(bool(r.get("fallback")) for r in rows), flush=True)


if __name__ == "__main__":
    main()
