"""Serial jobs, fresh processes, fixed CP-SAT2027 files, rotated mode order."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DATA = ROOT / "datasets/CP-SAT2027"
MANIFEST = "3e2f2f5a831923b882202be5e8f5273d955ea5307af10e402f34aad6cad8254e"
CORE = ["Baseline", "NoSym", "Ref", "RefNoSym"]


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def screening_roster(items):
    # One small file per family, then broaden the structural strata.
    fzn = [r for r in items.values() if r["format"] == "fzn"]
    families = sorted({r["source"]["problem"] for r in fzn})
    files = [min((r for r in fzn if r["source"]["problem"] == family),
                 key=lambda r: r["bytes"])["file"] for family in families]
    extra = {"gbac", "gcc-benchmark", "workforce-alloc", "warehouse",
             "zephyrus-2016", "filters", "saeling", "kitchen"}
    files += [r["file"] for r in fzn
              if r["file"] not in files and r["source"]["problem"] in extra]
    files += [r["file"] for r in items.values() if r["format"] == "mps"
              and not r["model_size"]["continuous_variables"] and r["bytes"] < 5_000_000]
    return files


def run(args):
    manifest = DATA / "manifest.json"
    if digest(manifest) != MANIFEST:
        raise ValueError("Unexpected CP-SAT2027 manifest")
    items = {i["file"]: i for i in json.loads(manifest.read_text())["instances"]}
    if args.screen and not args.roster:
        files = screening_roster(items)
    else:
        files = (args.roster or HERE / "subset.txt").read_text().splitlines()
    if len(files) != len(set(files)) or not files:
        raise ValueError("Empty roster or duplicate instances")
    for name in files:
        entry = items[name]
        path = DATA / name
        if path.stat().st_size != entry["bytes"] or digest(path) != entry["sha256"]:
            raise ValueError(f"Changed input: {path}")
    exe = args.build.resolve() / "bin/ref_runner"
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(args.build.resolve() / "lib")
    modes = ["Ref"] if args.screen else CORE + (["Fix", "Lex"] if args.ablate else [])
    config = dict(manifest=MANIFEST, files=files, modes=modes, seeds=args.seeds,
                  workers=args.workers, dt=args.dt, seconds=args.seconds,
                  cpu_count=os.cpu_count(), platform=platform.platform(),
                  binary=digest(exe), commit=subprocess.check_output(
                      ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip())
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "config.json").open("x") as f:
        json.dump(config, f, indent=2)
        f.write("\n")
    with (args.out / "results.jsonl").open("x") as stream:
        for offset, seed in enumerate(args.seeds):
            for index, name in enumerate(files):
                shift = (index + offset) % len(modes)
                for mode in modes[shift:] + modes[:shift]:
                    cmd = [exe, DATA / name, mode, str(seed), str(args.workers),
                           str(args.dt), str(args.seconds)]
                    start = time.perf_counter()
                    result = subprocess.run(cmd, capture_output=True, env=env,
                                            timeout=90, text=True)
                    wall = time.perf_counter() - start
                    if result.returncode:
                        raise RuntimeError(f"{name} {mode} {seed}: {result.stderr[-2500:]}")
                    row = json.loads(result.stdout)
                    if row["version"] != "CP-SAT solver v10.0.0":
                        raise RuntimeError(row["version"])
                    if row["symmetry_level"] != (0 if mode in ("NoSym", "RefNoSym") else 2):
                        raise RuntimeError("Incorrect symmetry level")
                    row.update(file=name, seed=seed, mode=mode, sha256=items[name]["sha256"],
                               wall=wall, bytes=items[name]["bytes"])
                    print(json.dumps(row, allow_nan=False), file=stream, flush=True)
                    print(name, mode, seed, row["status"], row["objective"], row["bound"],
                          row["gens"], row["fixes"], row["lex"], row["builtin_gens"],
                          round(wall, 3), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--roster", type=Path)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--dt", type=float, default=0.5)
    parser.add_argument("--seconds", type=float, default=15)
    parser.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    parser.add_argument("--screen", action="store_true")
    parser.add_argument("--ablate", action="store_true")
    run(parser.parse_args())
