"""Replay the isolated, post-screen Auto fallback against saved A and F."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import platform
import subprocess
import time

from native_bench import LARGE_BYTES
from native_report import SEARCH, check_model
from run import DATA, HERE, digest
from structural_bench import roster, sources
from structural_report import check_row, compare_rows, write_csv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "results/structural")
    parser.add_argument("--build", type=Path, help="Run the patched build before validation")
    args = parser.parse_args()
    out = args.root / "fallback"
    entries = roster()
    inputs, trials, history = {}, {}, {}
    for suite in ("screen", "focus", "long"):
        root = args.root / suite
        cfg = json.loads((root / "config.json").read_text())
        inputs[suite] = digest(root / "config.json")
        if suite != "long" and cfg["sources"] != sources():
            raise ValueError("Changed solver sources")
        for row in map(json.loads, (root / "results.jsonl").read_text().splitlines()):
            name = row["file"]
            if name not in entries or row["workers"] != 1:
                raise ValueError("Invalid input")
            key = (suite, name, row["seed"])
            spec = cfg["plan"][name] if suite == "long" else cfg
            trials[key] = (spec["dt"], spec["seconds"])
            history.setdefault(key, {})[row["mode"]] = row
    expected = dict(inputs=inputs, files={p.name: digest(p) for p in (
        Path(__file__), HERE / "fallback.patch", HERE / "fallback.cmake")})
    if args.build:
        build = args.build.resolve()
        exe = build / "bin/native_runner"
        core = build / "lib" / ("libortools_core.dylib" if platform.system() == "Darwin"
                                else "libortools_core.so")
        variant = build / "symmetries_with_fallback.cc"
        if "[StabilizerFallback]" not in variant.read_text():
            raise ValueError("Build with fallback.cmake")
        out.mkdir(exist_ok=False)
        metadata = dict(experiment=expected, variant=digest(variant), binary=digest(exe),
                        core=digest(core) if core.is_file() else None, workers=1, jobs=5)
        (out / "config.json").write_text(json.dumps(metadata, indent=2) + "\n")
        env = os.environ.copy()
        if platform.system() == "Darwin":
            env["DYLD_LIBRARY_PATH"] = str(build / "lib")

        def run(key):
            suite, name, seed = key
            dt, limit = trials[key]
            if digest(DATA / name) != entries[name]["sha256"]:
                raise ValueError(f"Changed input {name}")
            cmd = [exe, DATA / name, "Auto", str(seed), "1", str(dt), str(limit)]
            trace = history[key]["Auto"]["matrix_count"] > 0
            if trace:
                cmd.append("--trace")
            start = time.perf_counter()
            job = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=300)
            if job.returncode:
                raise RuntimeError(f"{key} {job.stderr[-1200:]}")
            log = [line for line in job.stderr.splitlines() if line.startswith("[StabilizerFallback]")]
            return dict(file=name, seed=seed, mode="Auto", arm="G", suite=suite,
                        wall_s=time.perf_counter() - start, decision=log, sha256=entries[name]["sha256"],
                        **json.loads(job.stdout))

        with (ThreadPoolExecutor(max_workers=4) as small, ThreadPoolExecutor(max_workers=1) as large,
              (out / "results.jsonl").open("x") as stream):
            tasks = [(large if entries[k[1]]["bytes"] >= LARGE_BYTES else small).submit(run, k)
                     for k in trials]
            for i, future in enumerate(as_completed(tasks), 1):
                row = future.result()
                print(json.dumps(row, allow_nan=False), file=stream, flush=True)
                if i % 20 == 0 or row["decision"]:
                    print(i, row["file"], row["decision"], flush=True)
    if json.loads((out / "config.json").read_text())["experiment"] != expected:
        raise ValueError("Changed fallback driver or prior inputs")
    rows = list(map(json.loads, (out / "results.jsonl").read_text().splitlines()))
    runs = {(r["suite"], r["file"], r["seed"]): r for r in rows}
    if len(rows) != len(runs) or runs.keys() != trials.keys():
        raise ValueError("Incomplete replay")
    pairs = []
    hits = set()
    for key, r in sorted(runs.items()):
        suite, name, seed = key
        check_row(r, entries[name]["sha256"], 1)
        prior = history[key]
        check_model(name, [r, *prior.values()])
        reference = "Stabilizer" if r["decision"] else "Auto"
        if any(r[k] != prior[reference][k] for k in (*SEARCH, "proto_sha256", "native_lex",
                                                      "stab_fixed", "matrix_fixed", "rounds_detail")):
            raise ValueError(f"Unexpected search difference {key}")
        if r["decision"]:
            hits.add(name)
        for label in ("Baseline", "Auto"):
            p = compare_rows(suite, prior[label], r)
            pairs.append(dict(p, arm="G", reference=label, decision=" ".join(r["decision"])))
    write_csv(out / "pairs.csv", pairs)
    for suite in inputs:
        for label in ("Baseline", "Auto"):
            group = [p for p in pairs if p["suite"] == suite and p["reference"] == label]
            print(suite, "against", label, "n", len(group),
                  "changes", sum(not p["identical_search"] for p in group),
                  "regressions", sum(p["regression"] for p in group),
                  "improvements", sum(p["improvement"] for p in group))
    print("Fallback models", sorted(hits))


if __name__ == "__main__":
    main()
