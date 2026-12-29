"""Check all four packing modes against exhaustive tiny assignment oracles."""
import argparse
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from run_packing import ROOT, digest, measure


def instance(rng, family, k, path):
    n, m = rng.randint(3, 6), rng.randint(2, 4)
    if family == "matching":
        n = rng.randint(3, 4)
        m = n + (-1 if k % 4 == 0 else 1)
    homogeneous = family in ("packing", "load")
    unit = rng.randint(2, 9) if homogeneous else 1
    if homogeneous:
        w = [[rng.randint(1, 9)] * m for _ in range(n)]
        cap = [rng.randint(7, 16) if family == "packing"
               else sum(row[0] for row in w)] * m
        if k == 0:
            w, cap = [[1] * m for _ in range(n)], [n] * m
        elif k % 5 == 1:
            w[0], cap = [3] * m, [2] * m
        cost = [[0] * m for _ in range(n)]
    else:
        w = [[rng.randint(1, 5) for _ in range(m)] for _ in range(n)]
        cap = [rng.randint(3, 10) for _ in range(m)]
        cost = [[rng.randint(-7, 7) for _ in range(m)] for _ in range(n)]
        cost[0][0], cost[1][0] = 0, -1
        if family == "matching":
            w, cap = [[1] * m for _ in range(n)], [1] * m
        if family == "twins":
            cap[1] = cap[0]
            for row in w + cost:
                row[1] = row[0]

    # Enumerate labeled assignments with no symmetry reductions or bounds.
    best = None
    for choices in product(range(m), repeat=n):
        load = [0] * m
        for i, j in enumerate(choices):
            load[j] += w[i][j]
        if any(x > c for x, c in zip(load, cap)):
            continue
        if family == "packing":
            value = unit * len(set(choices))
        elif family == "load":
            value = unit * max(load)
        else:
            value = sum(cost[i][j] for i, j in enumerate(choices))
        best = value if best is None else min(best, value)

    # Scramble variables, constraints and terms independently of the oracle.
    offset = {"packing": m, "load": 1}.get(family, 0)
    ub = [1] * (offset + n * m)
    if family == "load":
        ub[0] = cap[0]
    objective = [unit] * offset + [v for row in cost for v in row]
    order = list(range(len(ub)))
    rng.shuffle(order)
    index = {v: i for i, v in enumerate(order)}
    x = [[index[offset + i * m + j] for j in range(m)] for i in range(n)]
    rows = [("E", 1, [(v, 1) for v in row]) for row in x]
    for j in range(m):
        terms = [(x[i][j], w[i][j]) for i in range(n)]
        if family == "load":
            terms.append((index[0], -1))
        elif family == "packing":
            terms.append((index[j], -cap[j]))
            if k % 2:
                rows.append(("L", 0, [(x[0][j], 1), (index[j], -1)]))
        rows.append(("L", 0 if homogeneous else cap[j], terms))
    rng.shuffle(rows)
    with path.open("w") as out:
        print(len(ub), len(rows), 0, file=out)
        print(*(ub[v] for v in order), file=out)
        print(*(objective[v] for v in order), file=out)
        for op, rhs, terms in rows:
            rng.shuffle(terms)
            print(op, rhs, len(terms), *(v for term in terms for v in term), file=out)
    return best, unit


def check(build, folder):
    rng = Random(725417)
    totals = Counter()
    for family in ("packing", "load", "gap", "twins", "matching"):
        stats = Counter()
        for k in range(16):
            path = folder / f"{family}-{k}.bip"
            optimum, unit = instance(rng, family, k, path)
            entry = dict(file=path.name, name=path.stem, family=family, sha256=digest(path))
            stats["infeasible" if optimum is None else "optimal"] += 1
            fingerprints = set()
            for arm in "ASBX":
                r = measure.solve(build, path, entry, "small", 1, arm, 2)
                fingerprints.add(r["proto_sha256"])
                assert r["status"] == ("INFEASIBLE" if optimum is None else "OPTIMAL"), (
                    path.name, arm, optimum, r["status"])
                assert r["objective"] == r["bound"] == optimum, (path.name, arm, r, optimum)
                assert bool(r["pa_bounds"]) == (arm in "BX")
                if family in ("twins", "packing", "load"):
                    assert bool(r["pa_sym"]) == (arm in "SX")
                if r["pa_kind"] and optimum is not None:
                    assert unit * r["pa_bound"] <= optimum, (path.name, arm, r, optimum)
                if r["pa_early"]:
                    assert unit * r["pa_bound"] == optimum
                    assert not (r["branches"] or r["conflicts"] or r["lp_iterations"])
                    stats[arm] += 1
            assert len(fingerprints) == 1
        if family in ("packing", "load", "matching"):
            assert stats["B"] and stats["X"]
        totals.update(stats)
        print(f"{family} optimal={stats['optimal']} infeasible={stats['infeasible']} "
              f"early_S={stats['S']} early_B={stats['B']} early_X={stats['X']}")
    count = totals["optimal"] + totals["infeasible"]
    print(f"PASS seed=725417 cases={count} solves={4*count} arms=ASBX "
          f"optimal={totals['optimal']} infeasible={totals['infeasible']}")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        check(args.build.resolve(), Path(tmp))
