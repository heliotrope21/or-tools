"""Classify first-pass Lex coverage using only the frozen symmetry 2.0 F arm."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCREEN = HERE.parent / "symmetry_v2/results/orbit_screen"
FIELDS = ("name", "family", "sense", "vars", "cts", "pre_vars", "pre_cts",
          "status", "objective", "bound", "checked", "branches", "conflicts",
          "dtime", "solve_s", "builtin_gens", "native_lex", "stab_fixed", "matrix_fixed")
SYM = ("generators", "support", "vars", "rows", "cols", "ints", "fixed",
       "objective", "propagation", "native")


def classify(run):
    # SymDiag is split over two first-pass messages. builtin_gens, in
    # contrast, counts generators across calls, including later passes.
    tags = {"[SymDiag]": {}, "[LexDiag]": {}, "[AutoDiag]": {}}
    for event in run["events"]:
        tag, *items = event.split()
        if tag in tags:
            for item in items:
                key, value = item.split("=", 1)
                if key in tags[tag]:
                    raise ValueError(f"Repeated {tag} {key} in {run['name']}")
                tags[tag][key] = value
    sym = {k: int(v) for k, v in tags["[SymDiag]"].items()}
    lex = tags["[LexDiag]"].get("reason", "unobserved")
    auto = tags["[AutoDiag]"].get("reason", "unobserved")
    if ((lex == "commit") != bool(run["native_lex"])
            or (auto == "commit") != bool(run["stab_fixed"] + run["matrix_fixed"])):
        raise ValueError(f"Trace disagrees with actual activations in {run['name']}")

    candidate = ""
    if "generators" not in sym:
        group = "missing"
    elif sym["generators"] == 0:
        group = "later_only" if run["builtin_gens"] else "zero"
    elif lex == "commit":
        group = "lex_v2"
    elif run["sense"] == "sat":
        group = "sat_native"
        candidate = "remaining_sat"
    elif sym["native"]:
        group = "opt_native"
    elif auto in ("commit", "size", "objective"):
        group = "opt_auto_" + auto
    elif auto in ("no_rows", "no_plan"):
        # A source of candidates only. Exact objective invariance, literal
        # domains and permutation validity must still be checked in CP-SAT.
        group = "opt_" + auto
        if sym["ints"] > 0:
            candidate = "opt_integer"
    else:
        raise ValueError(f"Unexpected first-pass decision in {run['name']}")
    row = {k: run[k] for k in FIELDS}
    row.update(group=group, candidate=candidate, lex_reason=lex, auto_reason=auto)
    row.update({"sym_" + k: sym.get(k) for k in SYM})
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "coverage.csv")
    args = parser.parse_args()
    models = json.loads((SCREEN / "config.json").read_text(encoding="utf-8"))["models"]
    index = {}
    with (SCREEN / "results.jsonl").open(encoding="utf-8") as stream:
        for run in map(json.loads, stream):
            if run["arm"] != "F":
                continue
            name = run["name"]
            if (name in index or run["suite"] != "orbit_screen" or run["seed"] != 1
                    or run["workers"] != 1 or run["dt"] != 0.5
                    or run["adaptive_lex"] != 3 or run["structural_symmetry"] != 5):
                raise ValueError(f"Duplicate or unexpected F run for {name}")
            index[name] = classify(run)
    if len(models) != 198 or len(index) != 198 or set(models) != index.keys():
        raise ValueError("F runs do not match the 198-model screen")
    rows = [index[name] for name in models]
    totals = Counter(row["group"] for row in rows)
    candidates = Counter(row["candidate"] for row in rows if row["candidate"])
    if (totals != {"missing": 20, "zero": 105, "later_only": 1, "lex_v2": 4,
                   "sat_native": 4, "opt_native": 32, "opt_auto_commit": 2,
                   "opt_auto_size": 1, "opt_auto_objective": 3,
                   "opt_no_rows": 8, "opt_no_plan": 18}
            or candidates != {"remaining_sat": 4, "opt_integer": 6}):
        raise ValueError(f"Unexpected archive distribution {totals} {candidates}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(len(rows), "F runs", dict(sorted(totals.items())))
    print("Candidates", dict(sorted(candidates.items())))


if __name__ == "__main__":
    main()
