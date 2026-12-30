"""Create deterministic facility and global-cardinality FlatZinc holdouts.

The roster and seeds are unconditional. The stored feasible assignment is
zero-based, while the FlatZinc decision variables use 1-based indices.
Neither the witness nor its objective value is passed to the solver.
"""
import argparse
import hashlib
import json
from pathlib import Path
from random import Random

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
GROUPS = {
    "warehouse": ("regional", "paired", "scarce", "tradeoff"),
    "assignment": ("unit", "balanced", "clusters", "twins"),
}
SHAPES = ((14, 4), (19, 6), (26, 8), (35, 10), (46, 12), (58, 14))
UNIT = ((12, 12), (12, 13), (12, 14), (13, 13), (13, 14), (14, 14))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def make(family, group, k, seed):
    rng = Random(seed)
    n, m = (UNIT if group == "unit" else SHAPES)[k]
    base = (n + m - 1) // m
    radius = 15 + 5 * k
    if group == "unit":
        capacity = [1] * m
    elif group in ("scarce", "balanced"):
        # Tight, unequal counts. At least one spare slot is available.
        capacity = [n // m + int(j <= n % m) for j in range(m)]
    elif group in ("paired", "twins"):
        capacity = [base + 1 + (j // 2) % 3 for j in range(m)]
    else:
        capacity = [base + rng.randint(1, base + 1) for _ in range(m)]

    opening = [0] * m
    if group == "paired":
        opening = [v for _ in range(m // 2) for v in [rng.randint(20, 100)] * 2]
    elif group == "tradeoff":
        opening = [15 + 50 * (j % 3) + rng.randint(0, 10) for j in range(m)]
    elif family == "warehouse":
        opening = [rng.randint(25, 160) for _ in range(m)]

    costs = []
    for i in range(n):
        if group == "regional":
            home = rng.randrange(max(2, m // 2))
            row = [8 * abs(j - home) + rng.randint(1, 14) for j in range(m)]
        elif group == "tradeoff":
            row = [15 * (2 - j % 3) + rng.randint(1, radius) for j in range(m)]
        elif group in ("paired", "twins"):
            # Each pair has exactly the same capacities, fees and item costs.
            low = -radius if group == "twins" else 1
            row = [v for _ in range(m // 2) for v in [rng.randint(low, 80)] * 2]
        elif group == "clusters":
            home = i % 3
            row = [rng.randint(-35, -5) if j % 4 == home else rng.randint(0, 35)
                   for j in range(m)]
        else:
            low = -radius if family == "assignment" else 1
            row = [rng.randint(low, 85) for _ in range(m)]
        # Keep the cost variable nonconstant, preserving pairs if present.
        if min(row) == max(row):
            row[-2:] = [row[-1] + 1] * 2
        costs.append(row)

    # Round-robin fills the tight profiles as well. For the side controls,
    # preserve the multiset while making the first two destinations distinct.
    assignment = [i % m for i in range(n)]
    rng.shuffle(assignment)
    variant = "side" if k == 3 else "base"
    if variant == "side" and assignment[0] == assignment[1]:
        h = next(i for i, j in enumerate(assignment) if j != assignment[0])
        assignment[1], assignment[h] = assignment[h], assignment[1]
    loads = [assignment.count(j) for j in range(m)]
    ub = sum(row[j] for row, j in zip(costs, assignment))
    ub += sum(f for f, count in zip(opening, loads) if count)
    return variant, dict(seed=seed, costs=costs, capacity=capacity, opening=opening,
                         assignment=assignment, loads=loads, ub_value=ub)


def vector(values):
    return "[" + ",".join(map(str, values)) + "]"


def encode(family, variant, d):
    costs, capacity, opening = d["costs"], d["capacity"], d["opening"]
    n, m = len(costs), len(capacity)
    x = [f"x{i}" for i in range(n)]
    c = [f"c{j}" for j in range(m)]
    v = [f"v{i}" for i in range(n)]
    y = [f"y{j}" for j in range(m)] if family == "warehouse" else []
    rows = [f"var 1..{m}: {name};" for name in x]
    rows += [f"var 0..{u}: {name};" for u, name in zip(capacity, c)]
    rows += [f"var {min(a)}..{max(a)}: {name};" for a, name in zip(costs, v)]
    rows += [f"var 0..1: {name};" for name in y]
    lower = sum(map(min, costs))
    upper = sum(map(max, costs)) + sum(opening)
    rows.append(f"var {lower}..{upper}: z;")
    variables = len(rows)
    cover = vector(range(1, m + 1))
    rows.append(f"constraint ortools_global_cardinality({vector(x)},{cover},{vector(c)},true);")
    for i, row in enumerate(costs):
        rows.append(f"constraint array_int_element({x[i]},{vector(row)},{v[i]});")
    for j, name in enumerate(y):
        rows.append(f"constraint int_lin_le([1,{-capacity[j]}],[{c[j]},{name}],0);")
    if variant == "side":
        rows.append("constraint int_ne(x0,x1);")
    coeffs = [1] * n + (opening if y else []) + [-1]
    names = v + y + ["z"]
    rows.append(f"constraint int_lin_eq({vector(coeffs)},{vector(names)},0);")

    # Check complete primal values against the generated domains and rows.
    choices = [j + 1 for j in d["assignment"]]
    if len(choices) != n or any(not 1 <= j <= m for j in choices):
        raise ValueError("Bad assignment")
    counts = [choices.count(j + 1) for j in range(m)]
    if counts != d["loads"] or any(h > u for h, u in zip(counts, capacity)):
        raise ValueError("Bad cardinalities")
    if variant == "side" and choices[0] == choices[1]:
        raise ValueError("Bad side witness")
    opened = [int(h > 0) for h in counts] if y else []
    if any(counts[j] > capacity[j] * bit for j, bit in enumerate(opened)):
        raise ValueError("Bad activation")
    if len(opening) != m or any(len(a) != m or min(a) == max(a) for a in costs):
        raise ValueError("Bad cost dimensions or degenerate lookup")
    prices = [a[j - 1] for a, j in zip(costs, choices)]
    values = prices + opened + [d["ub_value"]]
    if (len(values) != len(coeffs) or not lower <= values[-1] <= upper or
            sum(a * b for a, b in zip(coeffs, values)) != 0):
        raise ValueError("Bad objective")
    rows.append("solve minimize z;")
    return ("\n".join(rows) + "\n").encode("ascii"), variables, len(rows) - variables - 1


def create(folder):
    folder.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve()
    source_sha = digest(source.read_bytes())
    result = []
    for family, groups in GROUPS.items():
        for group in groups:
            for k in range(6):
                seed = 20321101 + len(result)
                name = f"wh-{group}-{seed}"
                variant, details = make(family, group, k, seed)
                raw, variables, constraints = encode(family, variant, details)
                path = folder / (name + ".fzn")
                path.write_bytes(raw)
                result.append(dict(name=name, family=family, group=group, variant=variant,
                                   file=path.name, sha256=digest(raw), bytes=len(raw),
                                   n=len(details["costs"]), columns=len(details["capacity"]),
                                   variables=variables, main_rows=constraints, details=details,
                                   source="synthetic", raw=str(source.relative_to(ROOT)),
                                   source_sha256=source_sha, seed=seed))
    if len(result) != 48 or len({r["sha256"] for r in result}) != 48:
        raise ValueError("Incorrect or duplicate roster")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", type=Path, default=ROOT / "build/warehouse-blind")
    ap.add_argument("--manifest", type=Path, default=HERE / "manifest.json")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()
    entries = create(args.models)
    if args.write_manifest:
        with args.manifest.open("x") as stream:
            print(json.dumps(entries, indent=2), file=stream)
    elif entries != json.loads(args.manifest.read_text()):
        raise ValueError("Changed warehouse roster")
    print(len(entries), "verified models", digest(args.manifest.read_bytes()))
