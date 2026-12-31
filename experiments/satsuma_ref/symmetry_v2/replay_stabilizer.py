"""Serial paired replay against the unmodified symmetry 2.0 solver."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import median

from audit_v2 import read, save
from native_report import SEARCH, check_model
from run_v2 import HERE, MANIFEST, binaries, cases, check_row, digest, solve, sources, verified_path

# All original stabilizer hits, followed by repeated AUTO 2.0 measurements on
# the two MPS hits. Only the solver library changes inside each pair.
SCREEN = HERE.parent / "results/structural/screen/results.jsonl"
MPS = ["mps/graph20-20-1rand.mps", "mps/neos-933966.mps"]
COMPARE = (*SEARCH, "sha256", "proto_sha256", "pre_vars", "pre_cts", "checked",
           "stab_rounds", "stab_fixed", "rounds_detail", "matrix_fixed", "native_lex")
BASE = "8c930038cd50e2f78e5fd16c0c1cb43d741a5258"


def schedule():
    names = sorted(r["file"] for r in read(SCREEN)
                   if r["mode"] == "Stabilizer" and r["stab_fixed"])
    if len(names) != 34 or not set(MPS) <= set(names):
        raise ValueError("Unexpected original triggers")
    for i, e in enumerate(cases(names)):
        yield e, "S", 1, i
    for seed in range(4, 12):
        for i, e in enumerate(cases(MPS)):
            yield e, "E", seed, i + seed


def protocol():
    return dict(suite="replay", arms=["S", "E"], seeds=[1, *range(4, 12)],
                workers=1, dt=0.5, seconds=60, trace=False, manifest=MANIFEST,
                reference=BASE, screen=digest(SCREEN), driver=digest(Path(__file__)))


def collect(out, builds):
    cfg = dict(**protocol(), sources=sources(),
               binaries={k: binaries(v) for k, v in builds.items()})
    if cfg["binaries"]["old"] == cfg["binaries"]["new"]:
        raise ValueError("Expected different libraries")
    out.mkdir(parents=True, exist_ok=False)
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    with (out / "results.jsonl").open("x") as stream:
        for e, arm, seed, order in schedule():
            path = verified_path(e)
            for tag in (("old", "new") if order % 2 == 0 else ("new", "old")):
                row = solve(builds[tag], path, e, cfg, seed, arm)
                print(json.dumps(dict(row, library=tag), allow_nan=False), file=stream, flush=True)
            print(arm, seed, e["name"], flush=True)
    if cfg["sources"] != sources() or cfg["binaries"] != {k: binaries(v) for k, v in builds.items()}:
        raise ValueError("Build changed during replay")


def audit_replay(out):
    cfg = json.loads((out / "config.json").read_text())
    if any(cfg[k] != v for k, v in protocol().items()) or cfg["sources"] != sources():
        raise ValueError("Unexpected replay protocol or sources")
    data = read(out / "results.jsonl")
    if cfg["binaries"]["old"] == cfg["binaries"]["new"]:
        raise ValueError("Identical builds")
    rows = iter(data)
    pairs = []
    groups = defaultdict(list)
    batches = defaultdict(list)
    for e, arm, seed, order in schedule():
        verified_path(e)
        batch = {}
        for tag in (("old", "new") if order % 2 == 0 else ("new", "old")):
            r = next(rows)
            check_row(r, e, cfg)
            if (r["arm"], r["seed"], r["library"]) != (arm, seed, tag) or r["events"]:
                raise ValueError("Wrong run or trace enabled")
            if not r["stab_fixed"]:
                raise ValueError("Missing stabilizer activation")
            batches[e["name"]].append(r)
            batch[tag] = r
        a, b = batch["old"], batch["new"]
        diff = [k for k in COMPARE if a[k] != b[k]]
        p = dict(name=e["name"], arm=arm, seed=seed, changes=",".join(diff),
                 status=b["status"], objective=b["objective"], bound=b["bound"],
                 fixed=b["stab_fixed"], detail=b["rounds_detail"])
        for tag, r in batch.items():
            for key in ("structural_s", "wall_s", "solve_s", "dtime", "conflicts", "branches"):
                p[f"{tag}_{key}"] = r[key]
        pairs.append(p)
        groups[arm, e["name"] if arm == "E" else "all"].append(p)
    if len(data) != 2 * len(pairs):
        raise ValueError("Unexpected extra rows")
    for name, batch in batches.items():
        check_model(name, batch)
    save(out / "pairs.csv", pairs)
    summary = []
    for (arm, name), group in groups.items():
        s = dict(arm=arm, name=name, pairs=len(group), changed=sum(bool(p["changes"]) for p in group))
        for tag in ("old", "new"):
            for key in ("structural_s", "solve_s", "wall_s"):
                values = [p[f"{tag}_{key}"] for p in group]
                s[f"{tag}_{key}_sum"] = sum(values)
                s[f"{tag}_{key}_median"] = median(values)
        summary.append(s)
        print(arm, name, len(group), "pairs,", s["changed"], "changed")
    save(out / "metrics.csv", summary)
    if any(p["changes"] for p in pairs):
        raise ValueError("Replay drift, see pairs.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--base", type=Path, help="Original build. Omit to audit saved data.")
    parser.add_argument("--build", type=Path, default=HERE.parents[2] / "build/forced-h")
    args = parser.parse_args()
    if args.base:
        collect(args.out, {"old": args.base.resolve(), "new": args.build.resolve()})
    audit_replay(args.out)
