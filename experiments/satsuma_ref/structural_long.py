"""Paired serial follow-up for proofs and selected optimization bounds."""
import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import platform
import subprocess
import time

from native_report import SEARCH, check_model
from run import DATA, HERE, digest
from structural_bench import NOIP, roster, sources
from structural_report import check_row, compare_rows, metrics, write_csv


def design():
    proof = ["Baseline", "Hybrid", "Auto"]
    opt = ["Baseline", "Stabilizer", "Auto"]
    return {**{name: dict(dt=180, seconds=120, modes=proof) for name in NOIP},
            **{name: dict(dt=10, seconds=60, modes=opt) for name in
               ("mps/neos-933966.mps", "mps/graph20-20-1rand.mps")}}


def execute(out, build, cfg, entries):
    exe = build / "bin/native_runner"
    core = build / "lib" / ("libortools_core.dylib" if platform.system() == "Darwin"
                            else "libortools_core.so")
    if (cfg["binary"] != digest(exe) or
            cfg["core"] != (digest(core) if core.is_file() else None)):
        raise ValueError("Run all suites with the same build")
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(build / "lib")
    out.mkdir(exist_ok=False)
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    with (out / "results.jsonl").open("x") as stream:
        for name, spec in cfg["plan"].items():
            path = DATA / name
            if digest(path) != entries[name]["sha256"]:
                raise ValueError(f"Changed input {name}")
            modes = spec["modes"]
            for i, seed in enumerate(cfg["seeds"]):
                for label in modes[i:] + modes[:i]:
                    cmd = [exe, path, label, str(seed), "1", str(spec["dt"]), str(spec["seconds"])]
                    start = time.perf_counter()
                    job = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=300)
                    if job.returncode:
                        raise RuntimeError(f"{name} {label}: {job.stderr[-1400:]}")
                    row = dict(file=name, sha256=entries[name]["sha256"], mode=label,
                               seed=seed, wall_s=time.perf_counter() - start, **json.loads(job.stdout))
                    check_row(row, entries[name]["sha256"], 1)
                    print(json.dumps(row, allow_nan=False), file=stream, flush=True)
                    print(name, seed, label, row["status"], row["objective"], row["bound"],
                          row["dtime"], flush=True)


def read(path):
    return list(map(json.loads, path.read_text().splitlines()))


def verify(out, cfg, entries, historical):
    if cfg != json.loads((out / "config.json").read_text()):
        raise ValueError("Unexpected follow-up configuration")
    rows = read(out / "results.jsonl")

    def key(r):
        return (r["file"], r["seed"], r["mode"])

    runs = {key(r): r for r in rows}
    wanted = {(name, seed, m) for name, spec in cfg["plan"].items()
              for seed in cfg["seeds"] for m in spec["modes"]}
    if len(rows) != len(runs) or runs.keys() != wanted:
        raise ValueError("Incomplete or duplicate results")
    models = defaultdict(list)
    for suite in ("screen", "focus", "portfolio"):
        path = out.parent / suite / "results.jsonl"
        if path.exists():
            for r in read(path):
                if r["file"] in cfg["plan"]:
                    models[r["file"]].append(r)
    for r in rows:
        check_row(r, entries[r["file"]]["sha256"], 1)
        models[r["file"]].append(r)
    if historical:
        old = {key(r): r for r in read(historical)}
        for (name, seed, label), row in runs.items():
            if name not in NOIP:
                continue
            prior = old[name, seed, "Hybrid" if label == "Auto" else label]
            if any(row[k] != prior[k] for k in (*SEARCH, "proto_sha256", "sha256", "native_lex")):
                raise ValueError(f"Previous proof drift for {name} {label} {seed}")
        print("Verified no-ip deterministic statistics against previous proofs")
    results, pairs = [], []
    for name, spec in cfg["plan"].items():
        check_model(name, models[name])
        for label in spec["modes"]:
            selected = [runs[name, s, label] for s in cfg["seeds"]]
            comparisons = [] if label == "Baseline" else [
                compare_rows("long", runs[name, r["seed"], "Baseline"], r) for r in selected]
            pairs.extend(comparisons)
            results.append(metrics("long", Path(name).stem, label, selected, comparisons))
    write_csv(out / "metrics.csv", results)
    write_csv(out / "pairs.csv", pairs)
    print("Validated", len(rows), "longer runs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "results/structural")
    parser.add_argument("--build", type=Path, help="Run in a new long/ directory before verifying")
    parser.add_argument("--prior", type=Path, help="Previous native proof results.jsonl")
    args = parser.parse_args()
    screen = args.root / "screen/config.json"
    setup = json.loads(screen.read_text())
    entries = roster()
    if not set(design()).issubset(entries) or setup["sources"] != sources():
        raise ValueError("Unexpected roster or source change")
    cfg = dict(screen_config=digest(screen), binary=setup["binary"], core=setup["core"],
               driver=digest(Path(__file__)), seeds=[1, 2, 3], workers=1, plan=design())
    out = args.root / "long"
    if args.build:
        execute(out, args.build.resolve(), cfg, entries)
    verify(out, cfg, entries, args.prior)


if __name__ == "__main__":
    main()
