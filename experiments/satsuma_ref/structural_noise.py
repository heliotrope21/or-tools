"""A/A/F replay to measure 8-worker variation on the inactive GBAC case."""
import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import time

from native_report import check_model
from run import DATA, HERE, digest
from structural_bench import roster, sources
from structural_report import check_row, compare_rows, write_csv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE / "results/structural")
    parser.add_argument("--build", type=Path, help="Run a new batch before verification")
    args = parser.parse_args()
    name = "fzn/gbac--UD6-gbac.fzn"
    base = args.root / "portfolio/config.json"
    cfg = json.loads(base.read_text())
    if cfg["sources"] != sources() or cfg["workers"] != 8 or cfg["seconds"] != 1.5 or cfg["dt"]:
        raise ValueError("Expected original eight-worker suite")
    sha = roster()[name]["sha256"]
    modes = dict(A1="Baseline", A2="Baseline", F="Auto")
    setup = dict(driver=digest(Path(__file__)), file=name, portfolio_config=digest(base),
                 seeds=list(range(1, 10)), modes=modes)
    out = args.root / "noise"
    if args.build:
        build = args.build.resolve()
        exe = build / "bin/native_runner"
        core = build / "lib" / ("libortools_core.dylib" if platform.system() == "Darwin"
                                else "libortools_core.so")
        if (digest(exe) != cfg["binary"] or digest(DATA / name) != sha or
                (digest(core) if core.is_file() else None) != cfg["core"]):
            raise ValueError("Different binary or input")
        env = os.environ.copy()
        if platform.system() == "Darwin":
            env["DYLD_LIBRARY_PATH"] = str(build / "lib")
        out.mkdir(exist_ok=False)
        (out / "config.json").write_text(json.dumps(setup, indent=2) + "\n")
        with (out / "results.jsonl").open("x") as stream:
            for seed in setup["seeds"]:
                order = list(modes)
                start = (seed - 1) % 3
                for arm in order[start:] + order[:start]:
                    cmd = [exe, DATA / name, modes[arm], str(seed), "8", "0", "1.5"]
                    t = time.perf_counter()
                    p = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
                    if p.returncode:
                        raise RuntimeError(p.stderr[-1400:])
                    row = dict(file=name, sha256=sha, seed=seed, arm=arm, mode=modes[arm],
                               wall_s=time.perf_counter() - t, **json.loads(p.stdout))
                    print(json.dumps(row, allow_nan=False), file=stream, flush=True)
                    print(seed, arm, row["status"], row["objective"], row["bound"], flush=True)
    if setup != json.loads((out / "config.json").read_text()):
        raise ValueError("Unexpected repeat configuration")
    rows = list(map(json.loads, (out / "results.jsonl").read_text().splitlines()))
    runs = {(r["seed"], r["arm"]): r for r in rows}
    if len(rows) != len(runs) or runs.keys() != {(s, a) for s in setup["seeds"] for a in modes}:
        raise ValueError("Unexpected A/A/F roster")
    for r in rows:
        check_row(r, sha, 8)
        if (r["file"] != name or r["mode"] != modes[r["arm"]] or
                r["native_lex"] or r["stab_fixed"] or r["matrix_fixed"]):
            raise ValueError("Expected inactive rule")
    previous = (base.parent / "results.jsonl").read_text().splitlines()
    check_model(name, rows + [r for r in map(json.loads, previous) if r["file"] == name])
    pairs = []
    for label in ("A2", "F"):
        group = [compare_rows("noise", runs[seed, "A1"], runs[seed, label])
                 for seed in setup["seeds"]]
        pairs.extend(dict(p, arm=label) for p in group)
        print(label, "regressions", sum(p["regression"] for p in group),
              "improvements", sum(p["improvement"] for p in group))
        for k in ("objective", "bound"):
            deltas = [p["test_" + k] - p["base_" + k] for p in group
                      if p["test_" + k] is not None and p["base_" + k] is not None]
            if deltas:
                print(k, "observed", len(deltas), "median absolute difference",
                      statistics.median(map(abs, deltas)), "median difference", statistics.median(deltas))
    write_csv(out / "pairs.csv", pairs)


if __name__ == "__main__":
    main()
