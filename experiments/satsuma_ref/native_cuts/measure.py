"""Matched original models; optional rows are created only by CP-SAT."""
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

HERE = Path(__file__).resolve().parent
HOLD = HERE.parent / "holdout"
sys.path.insert(0, str(HOLD))
from bench import CASES, ROOT, check_row, fingerprint
from native_bench import COD, LARGE_BYTES, NOIP, roster
from run import DATA, MANIFEST, digest

DENSITY = HOLD / "results/density/config.json"
MODES = {"A": ("Baseline", 0), "C": ("Stabilizer", 0), "G": ("Auto", 0),
         "L": ("Baseline", 7), "CL": ("Stabilizer", 7), "GL": ("Auto", 7),
         "B": ("Baseline", 4), "GB": ("Auto", 4),
         "R": ("Baseline", 3), "GR": ("Auto", 3)}
MAIN = ["A", "C", "G", "L", "CL", "GL"]
DIAGNOSTIC = ["A", "G", "L", "GL", "B", "GB"]
SUITES = ("screen", "holdout", "focus", "extended")
CUT = re.compile(r"^\[ColoringCuts\] clique=(\d+) odd=(\d+) bound=(\d+) time=(\S+) dtime=(\S+)", re.M)


def sources():
    files = [HERE / "cuts.cmake", Path(__file__), HOLD / "density.py", DENSITY]
    files.extend(ROOT / "ortools/sat" / f for f in
                 ("coloring_cuts.cc", "coloring_cuts.h", "cp_model_solver.cc"))
    return fingerprint() | {str(f.resolve().relative_to(ROOT)): digest(f) for f in files}


def plan(suite):
    if suite in ("screen", "focus"):
        entries = roster()
        names = list(entries) if suite == "screen" else [COD, *NOIP]
        rows = [dict(entries[n], name=n, family=Path(n).parts[0]) for n in names]
        return rows, {n: MAIN for n in names}, ([1], 0.5) if suite == "screen" else ([1, 2, 3], 2)
    rows = CASES + json.loads(DENSITY.read_text())["entries"]
    if len({e["name"] for e in rows}) != 46:
        raise ValueError("Holdout changed")
    if suite == "extended":
        cases = {"DSJC125.1", "DSJC125.5", "DSJC125.9", "queen6_6", "queen9_9", "myciel5"}
        return ([e for e in rows if e["name"] in cases],
                {n: DIAGNOSTIC for n in cases}, ([1, 2, 3], 10))
    return rows, {e["name"]: list(MODES) if e["family"] == "color" else MAIN
                  for e in rows}, ([1, 2, 3], 2)


def solve(build, path, entry, suite, seed, arm, dt):
    env = os.environ.copy()
    env.pop("SAT_HOLDOUT_G", None)
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(build / "lib")
    mode, mask = MODES[arm]
    if mode == "Auto":
        env["SAT_HOLDOUT_G"] = "1"
    cmd = [build / "bin/holdout_runner", path, mode, str(seed), "1", str(dt), "60",
           "--trace", f"--color={mask}"]
    start = time.perf_counter()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300, env=env)
    elapsed = time.perf_counter() - start
    if p.returncode:
        raise ValueError(f"{path} {arm} seed={seed} rc={p.returncode} {p.stderr[-1200:]}")
    r = {k: entry[k] for k in ("name", "file", "family", "sha256")}
    r.update(json.loads(p.stdout), arm=arm, mode=mode, mask=mask, seed=seed, suite=suite,
             wall_s=elapsed)
    check_row(r, entry["sha256"], 1)
    events = [s for s in p.stderr.splitlines() if s.startswith(
        ("[Symmetry] Num fixable", "[Structural]", "[RowColumn]", "[StabilizerFallback]",
         "[Symmetry] Found orbitope", "#RootLP", "[ColoringCuts]"))]
    matches = CUT.findall(p.stderr)
    if len(matches) > 1 or (matches and not mask) or len(matches) != p.stderr.count("[ColoringCuts]"):
        raise ValueError(f"Unexpected cut events {events}")
    clique, odd, lb, seconds, deterministic = matches[0] if matches else (0,) * 5
    root = re.search(r"^#SettledLP\s+[\d.]+s\s+([-+eE\d.]+)", p.stderr, re.M)
    witness = next((s[7:].strip() for s in p.stderr.splitlines() if s.startswith("WITNESS")), None)
    r.update(clique=int(clique), odd=int(odd), lb=int(lb), cut_s=float(seconds),
             cut_dt=float(deterministic), recognized=bool(matches), events=events[:16],
             fallback=any(s.startswith("[StabilizerFallback]") for s in events),
             settled_lp=float(root[1]) if root else None, witness=witness)
    if path.suffix == ".bip" and (witness is not None) != r["checked"]:
        raise ValueError(f"Witness mismatch {path}")
    return r


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=SUITES)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    suite = args.suite
    entries, arms, (seeds, dt) = plan(suite)
    b = args.build.resolve()
    core = b / "lib" / ("libortools_core.dylib" if platform.system() == "Darwin" else "libortools_core.so")
    cfg = dict(suite=suite, modes=MODES, arms=arms, seeds=seeds, dt=dt, seconds=60, workers=1,
               jobs=args.jobs, manifest=MANIFEST, platform=platform.platform(), sources=sources(),
               binaries={f.name: digest(f) for f in (b / "bin/holdout_runner", core,
                         b / "holdout_runner.cc", b / "symmetries_with_fallback.cc") if f.is_file()},
               commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip())
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def execute(i, e):
        folder = DATA if suite in ("screen", "focus") else (ROOT if e["family"] == "native" else args.models)
        path = folder / e["file"]
        if digest(path) != e["sha256"]:
            raise ValueError(f"Changed input {path}")
        labels = arms[e["name"]]
        rows = []
        for offset, seed in enumerate(seeds):
            shift = (i + offset) % len(labels)
            for label in labels[shift:] + labels[:shift]:
                rows.append(solve(b, path, e, suite, seed, label, dt))
        return rows

    split = suite in ("screen", "focus") and args.jobs > 1
    with (ThreadPoolExecutor(args.jobs - int(split)) as pool, ThreadPoolExecutor(1) as large,
          (args.out / "results.jsonl").open("x") as stream):
        jobs = [(large if split and e.get("bytes", 0) >= LARGE_BYTES else pool).submit(execute, i, e)
                for i, e in enumerate(entries)]
        for i, task in enumerate(as_completed(jobs), 1):
            rows = task.result()
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=stream)
            stream.flush()
            print(suite, i, len(entries), rows[0]["name"], sum(r["recognized"] for r in rows), flush=True)


if __name__ == "__main__":
    main()
