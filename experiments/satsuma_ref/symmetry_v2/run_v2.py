"""Paired native Lex and structural symmetry trials on the fixed local screen."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from native_bench import DATA, LARGE_BYTES, MANIFEST, ROOT, digest, roster
from native_report import STATUSES, TIMES, TOTALS, check_model

# --color is the inherited runner's CLI spelling. The v2 runner uses these
# bits only for native symmetry modes and leaves all coloring options off.
DIRECT = {"S": ("Stabilizer", 1), "R": ("RowColumn", 2), "J": ("Combined", 3)}
MASK = dict(A=0, B=1, C=2, D=4, E=8, F=10, L=5, M=6, **dict.fromkeys(DIRECT, 0))
EXTRA = {"fhnw-binpack4-48", "team-assignment-data3_5_31"}
TRACE = ("[SymDiag]", "[LexDiag]", "[AutoDiag]", "[AdaptiveLex]", "[Structural]",
         "[RowColumn]", "[StabilizerFallback]", "[Symmetry] Num fixable",
         "[Symmetry] Found orbitope", "[Symmetry] #generators", "#RootLP", "#SettledLP")


def modes(arm):
    if arm in DIRECT:
        return dict(mask=0, adaptive_lex=0, structural_symmetry=DIRECT[arm][1])
    mask = MASK[arm]
    return dict(mask=mask, adaptive_lex={0: 0, 1: 2, 2: 3}[mask & 3],
                structural_symmetry={0: 0, 4: 4, 8: 5}[mask & 12])


def sources():
    src = [Path(__file__).resolve(), HERE.parent / "holdout/manifest.json",
           *HERE.glob("*.cmake")]
    src += [HERE.parent / p for p in ("runner.cc", "native_bench.py", "native_report.py",
                                       "reference.h", "inject.cmake", "CMakeLists.txt")]
    src += [ROOT / "ortools/sat" / p for p in (
        "cp_model_symmetries.cc", "cp_model_symmetries.h", "cp_model_presolve.cc",
        "symmetry_util.cc", "symmetry_util.h", "cp_model_solver_helpers.cc", "sat_parameters.proto")]
    return {str(p.relative_to(ROOT)): digest(p) for p in sorted(src)}


def binaries(build):
    ext = "dylib" if platform.system() == "Darwin" else "so"
    files = [build / "bin/holdout_runner", build / "holdout_runner.cc",
             build / f"lib/libortools_core.{ext}"]
    return {p.name: digest(p) for p in files}


def cases(names=None):
    # Use the same screened manifest as packing_expand. Resolve named subsets
    # only through the allowlist, never as arbitrary user-supplied paths.
    entries = roster()
    if names is None:
        names = list(entries)
    elif set(names) & EXTRA:
        for e in json.loads((HERE.parent / "holdout/manifest.json").read_text()):
            if e["name"] in EXTRA:
                path = ROOT / e["file"]
                entries[e["name"]] = dict(e, format=path.suffix[1:], bytes=path.stat().st_size)
    if not names or len(set(names)) != len(names) or not set(names) <= entries.keys():
        raise ValueError("Expected unique names from the fixed screen")
    return [dict(entries[name], name=name, family=entries[name]["format"]) for name in names]


def verified_path(e):
    path = (ROOT if e["name"] in EXTRA else DATA) / e["file"]
    if path.stat().st_size != e["bytes"] or digest(path) != e["sha256"]:
        raise ValueError(f"Input changed: {e['name']}")
    return path


def check_row(r, e, cfg):
    arm = r["arm"]
    expected = dict(**modes(arm), mode=DIRECT[arm][0] if arm in DIRECT else "Baseline",
                    symmetry_level=2, random_seed=r["seed"],
                    workers=1, suite=cfg["suite"], dt=cfg["dt"], seconds=cfg["seconds"])
    expected.update({k: e[k] for k in ("name", "file", "family", "sha256")})
    for k, v in expected.items():
        if r[k] != v:
            raise ValueError(f"{r['name']} {arm} expected {k}={v}, got {r[k]}")
    if arm not in cfg["arms"] or r["seed"] not in cfg["seeds"]:
        raise ValueError("Unexpected arm or seed")
    sat = r["sense"] == "sat"
    solved = r["status"] in ("FEASIBLE", "OPTIMAL")
    effective = not sat and r["status"] != "INFEASIBLE" and (
        solved or r["raw_bound"] != 0 or r["branches"] > 0)
    if (r["status"] not in STATUSES or r["sense"] not in ("sat", "min", "max")
            or not re.fullmatch("[0-9a-f]{64}", r["proto_sha256"]) or r["checked"] != solved
            or (r["objective"] is not None) != (solved and not sat)
            or r["bound"] != (r["raw_bound"] if effective else None)
            or any(not math.isfinite(r[k]) or r[k] < 0 for k in
                   (*TIMES, *TOTALS, "rss_mib", "structural_s", "matrix_fixed", "stab_fixed"))
            or any(r[k] is not None and not math.isfinite(r[k])
                   for k in ("objective", "raw_bound", "first_lp_bound", "first_solution_s"))
            or any(not ev.startswith(TRACE) for ev in r["events"])):
        raise ValueError(f"Invalid result {e['name']} {arm} seed={r['seed']}")
    rounds = [int(x) for x in r["rounds_detail"].split(",") if x]
    if (len(rounds) != r["stab_rounds"] or sum(rounds) != r["stab_fixed"]
            or (r["native_lex"] and (not sat or not r["adaptive_lex"]))
            or ((r["stab_fixed"] or r["matrix_fixed"]) and not r["structural_symmetry"])
            or any(r.get(k) for k in ("lex", "fixes", "pa_kind", "wh_n", "scans", "early"))):
        raise ValueError(f"Invalid activation {e['name']} {arm} seed={r['seed']}")


def solve(b, path, e, cfg, seed, arm):
    env = os.environ.copy()
    env.pop("SAT_HOLDOUT_G", None)
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(b / "lib")
    mode = DIRECT[arm][0] if arm in DIRECT else "Baseline"
    cmd = [b / "bin/holdout_runner", path, mode, str(seed), "1",
           str(cfg["dt"]), str(cfg["seconds"]), f"--color={MASK[arm]}"]
    if cfg.get("trace", True):
        cmd.append("--trace")
    start = time.perf_counter()
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True,
                          timeout=max(300, cfg["seconds"] + 120))
    wall = time.perf_counter() - start
    if proc.returncode:
        raise RuntimeError(f"{path} {arm} seed={seed} rc={proc.returncode} {proc.stderr[-1500:]}")
    r = json.loads(proc.stdout)
    events = [line for line in proc.stderr.splitlines() if line.startswith(TRACE)]
    r.update({k: e[k] for k in ("name", "file", "family", "sha256")})
    r.update(suite=cfg["suite"], mode=mode, seed=seed, arm=arm, mask=MASK[arm],
             dt=cfg["dt"], seconds=cfg["seconds"], wall_s=wall, events=events,
             fallback=any(x.startswith("[StabilizerFallback]") for x in events),
             settled_lp=None)
    for line in events:
        match = re.match(r"^#SettledLP\s+[\d.]+s\s+([-+eE\d.]+)", line)
        if match:
            r["settled_lp"] = float(match[1])
            break
    check_row(r, e, cfg)
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--arms", nargs="+", default=["ABCDEF"])
    ap.add_argument("--seeds", nargs="+", default=["1"])
    ap.add_argument("--dt", type=float, default=0.5)
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--list", type=Path)
    ap.add_argument("--no-trace", action="store_true")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    args = ap.parse_args()
    arms = list("".join(args.arms).replace(",", "").upper())
    seeds = [int(x) for label in args.seeds for x in label.split(",")]
    if (not arms or len(arms) != len(set(arms)) or not set(arms) <= MASK.keys()
            or len(set(seeds)) != len(seeds) or not all(0 <= s < 2**31 for s in seeds)
            or args.jobs < 1 or not all(math.isfinite(v) and v > 0 for v in (args.dt, args.seconds))):
        ap.error("Expected distinct valid arms and seeds, positive budgets and parallelism")
    entries = cases([x.strip() for x in args.list.read_text().splitlines()
                     if x.strip() and not x.lstrip().startswith("#")] if args.list else None)
    b = args.build.resolve()
    cfg = dict(suite=args.out.resolve().name, arms=arms, modes={a: modes(a) for a in arms},
               seeds=seeds, workers=1, jobs=args.jobs, dt=args.dt, seconds=args.seconds,
               trace=not args.no_trace,
               models=[e["name"] for e in entries], manifest=MANIFEST, platform=platform.platform(),
               sources=sources(), binaries=binaries(b), commit=subprocess.check_output(
                   ["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip())
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def run(i, e):
        path = verified_path(e)
        batch = []
        for j, seed in enumerate(seeds):
            shift = (i + j) % len(arms)
            for a in arms[shift:] + arms[:shift]:
                batch.append(solve(b, path, e, cfg, seed, a))
        check_model(e["name"], batch)
        return batch

    split = args.jobs > 1 and any(e["bytes"] >= LARGE_BYTES for e in entries)
    with (ThreadPoolExecutor(args.jobs - int(split)) as pool, ThreadPoolExecutor(1) as large,
          (args.out / "results.jsonl").open("x") as stream):
        jobs = [(large if split and e["bytes"] >= LARGE_BYTES else pool).submit(run, i, e)
                for i, e in enumerate(entries)]
        for i, job in enumerate(as_completed(jobs), 1):
            rows = job.result()
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=stream)
            stream.flush()
            print(cfg["suite"], i, len(entries), rows[0]["name"], flush=True)
    if cfg["binaries"] != binaries(b) or cfg["sources"] != sources():
        raise RuntimeError("Binaries or sources changed during this run")


if __name__ == "__main__":
    main()
