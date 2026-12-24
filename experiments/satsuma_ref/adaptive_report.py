"""Validate the paired roster and write CSVs. Does not invoke a solver."""
import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from adaptive_bench import plan
from run import HERE, DATA, MANIFEST, digest

PROVEN = {"OPTIMAL", "INFEASIBLE"}
STATUSES = ["OPTIMAL", "INFEASIBLE", "FEASIBLE", "UNKNOWN"]
SUITES = ("screen", "diagnose", "proof", "portfolio", "extended")


def sgm(xs):
    return math.expm1(mean(math.log1p(x) for x in xs))


def csv_file(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def compare(baseline, candidate, key):
    a, b = baseline[key], candidate[key]
    if a is None:
        return "missing" if b is None else "gained"
    if b is None:
        return "lost"
    delta = b - a
    if abs(delta) <= 1e-7:
        return "same"
    higher = (baseline["sense"] == "max") == (key == "objective")
    return "better" if (delta > 0) == higher else "worse"


def validate(root, historical=False):
    manifest = DATA / "manifest.json"
    if digest(manifest) != MANIFEST:
        raise ValueError("Manifest mismatch")
    entries = {i["file"]: i for i in json.loads(manifest.read_text())["instances"]
               if "cryptanalysis" not in i["file"].lower()}
    models = defaultdict(list)
    signatures = set()
    all_pairs, metrics = [], []
    for suite in SUITES:
        d = root / suite
        cfg = json.loads((d / "config.json").read_text())
        modes, seeds, workers, dt, seconds = plan(suite, entries)
        if (cfg["modes"], cfg["seeds"], cfg["workers"], cfg["dt"], cfg["seconds"]) != (
                modes, seeds, workers, dt, seconds) or cfg["manifest"] != MANIFEST:
            raise ValueError(f"Unexpected configuration {suite}")
        signatures.add((cfg["binary"], cfg["commit"], tuple(sorted(cfg["sources"].items()))))
        for f, sha in cfg["sources"].items():
            # The original pre-native experiment used an earlier runner and
            # CMake harness. Still check strategy code and all run signatures.
            if historical and f in ("runner.cc", "CMakeLists.txt"):
                continue
            if digest(HERE / f) != sha:
                raise ValueError(f"Source changed {f}")
        records = [json.loads(line) for line in (d / "results.jsonl").read_text().splitlines()]
        runs = {(r["file"], r["seed"], r["mode"]): r for r in records}
        expected = {(f, seed, m) for f, labels in modes.items() for seed in seeds for m in labels}
        if len(records) != len(runs) or runs.keys() != expected:
            raise ValueError(f"Incomplete or duplicated run in {suite}")
        groups = defaultdict(list)
        for (name, seed, label), r in runs.items():
            if (r["sha256"] != entries[name]["sha256"] or r["status"] not in STATUSES
                    or r["checked"] != (r["status"] in ("FEASIBLE", "OPTIMAL"))
                    or r["workers"] < 1 or (workers and workers != r["workers"])
                    or (label == "Adaptive" and (r["fixes"] or
                        (r["lex"] and (r["sense"] != "sat" or not r["reordered"] or
                                      r["aux"] != 2 * r["lex"]))))):
                raise ValueError(f"Invalid run {suite} {name} {label}")
            models[name].append(r)
            groups["all" if suite == "screen" else Path(name).stem, label].append(r)
            if label == "Baseline":
                continue
            base = runs[name, seed, "Baseline"]
            delta = compare(base, r, "objective")
            bound = compare(base, r, "bound")
            same = r["status"] == base["status"]
            cols = ("status", "objective", "bound", "raw_bound", "conflicts", "branches",
                    "lp_iterations", "dtime", "wall_s", "solve_s", "rss_mib", "parse_s",
                    "convert_s", "builtin_s", "builtin_gens", "ref_s")
            pair = dict(suite=suite, file=name, seed=seed, mode=label, sense=r["sense"],
                        vars=r["vars"], cts=r["cts"], reason=r["reason"],
                        lex=r["lex"], aux=r["aux"], same_status=int(same),
                        objective=delta, bound=bound,
                        solved_delta=int(r["status"] in PROVEN) - int(base["status"] in PROVEN),
                        strict=int(same and {bound, delta}.isdisjoint({"worse", "lost"})),
                        identical_search=int(all(r[c] == base[c] for c in cols[:8])))
            for prefix, row in (("base", base), ("test", r)):
                pair.update({f"{prefix}_{key}": row[key] for key in cols})
            all_pairs.append(pair)
        for (name, label), rows in sorted(groups.items()):
            counts = Counter(r["status"] for r in rows)
            metrics.append(dict(
                suite=suite, file=name, mode=label, n=len(rows),
                **{k: counts[k] for k in STATUSES},
                **{f"{k}_sgm": sgm(r[k] for r in rows) for k in ("wall_s", "solve_s", "dtime")},
                conflicts=sum(r["conflicts"] for r in rows), branches=sum(r["branches"] for r in rows),
                lp_iterations=sum(r["lp_iterations"] for r in rows),
                checked=sum(r["checked"] for r in rows), active=sum(bool(r["lex"]) for r in rows),
                side_s=sum(r["ref_s"] for r in rows), builtin_s=sum(r["builtin_s"] for r in rows),
                peak_mib=max(r["rss_mib"] for r in rows)))
        print(suite, len(records), "runs")
    if len(signatures) != 1:
        raise ValueError("Different builds")
    for name, rows in models.items():
        keys = {(r["proto_sha256"], r["vars"], r["cts"], r["sense"]) for r in rows}
        feasible = [r for r in rows if r["checked"]]
        if len(keys) != 1 or (feasible and any(r["status"] == "INFEASIBLE" for r in rows)):
            raise ValueError(f"Inconsistent model or proof {name}")
        if feasible and rows[0]["sense"] != "sat":
            direction = 1 if rows[0]["sense"] == "min" else -1
            best = min(direction * r["objective"] for r in feasible)
            for r in rows:
                if ((r["bound"] is not None and direction * r["bound"] > best + 1e-7)
                        or (r["status"] == "OPTIMAL" and direction * r["objective"] > best + 1e-7)):
                    raise ValueError(f"Bound/solution conflict {name}")
    csv_file(root / "pairs.csv", sorted(all_pairs, key=lambda r: (
        r["suite"], r["file"], r["seed"], r["mode"])))
    csv_file(root / "metrics.csv", metrics)
    for suite in SUITES:
        pairs = [p for p in all_pairs if p["suite"] == suite and p["mode"] == "Adaptive"]
        print(suite, "Adaptive", len(pairs), "strict", sum(p["strict"] for p in pairs),
              "solved delta", dict(Counter(p["solved_delta"] for p in pairs)),
              "bypass search differences",
              sum(not p["identical_search"] and not p["lex"] for p in pairs))
        if any(p["solved_delta"] < 0 or p["objective"] in ("lost", "worse")
               or p["bound"] in ("lost", "worse")
               or (suite != "portfolio" and not p["lex"] and not p["identical_search"])
               for p in pairs):
            raise ValueError(f"Adaptive regression in {suite}")
    print("Validated", len(models), "models")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE / "results/adaptive")
    parser.add_argument("--historical", action="store_true",
                        help="Allow harness drift for archived pre-native runs")
    args = parser.parse_args()
    validate(args.root, args.historical)
