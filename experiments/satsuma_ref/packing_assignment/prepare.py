"""Build the frozen packing and assignment cohort without running a solver.

All item and machine indices are zero-based. Matrices use [item][machine].
The roster is unconditional. Heuristic assignments certify input feasibility
and size the number of bins, and are never supplied to CP-SAT as hints.
"""

import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from random import Random


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAW = HERE.parent / "holdout/raw"
ORLIB = "https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def origin(source, order):
    if source is None:
        return dict(source="synthetic", raw=str(Path(__file__).resolve().relative_to(ROOT)),
                    source_sha256=digest(Path(__file__)), seed=order)
    return dict(source=ORLIB + source, raw=source, source_sha256=digest(RAW / source),
                source_order=order)


def identical(weights, capacity, machines, *, spare=0, links=False):
    assignment = [None] * len(weights)
    loads = [0] * machines
    for i in sorted(range(len(weights)), key=lambda i: -weights[i]):
        if machines:
            j = min(range(machines), key=loads.__getitem__)
        else:
            j = next((j for j, a in enumerate(loads) if a + weights[i] <= capacity), len(loads))
            if j == len(loads):
                loads.append(0)
        assignment[i] = j
        loads[j] += weights[i]
    d = dict(weights=weights, assignment=assignment, loads=loads + [0] * spare)
    if machines:
        d.update(heuristic="LPT", ub_value=max(loads))
    else:
        d.update(heuristic="FFD", capacity=capacity, links=links, ub_value=len(loads))
    return d


def packing_sources():
    # The holdout used positions 1 through 8. Do not read published targets
    # when sizing the new instances. Preserve the input's exact decimals.
    for raw in ("binpack1.txt", "binpack5.txt"):
        it = iter((RAW / raw).read_text().split())
        if int(next(it)) != 20:
            raise ValueError(raw)
        for pos in range(1, 15):
            code, cap, n = next(it), Decimal(next(it)), int(next(it))
            next(it)
            numbers = [cap] + [Decimal(next(it)) for _ in range(n)]
            if pos <= 8:
                continue
            scale = 10 ** max(0, max(-x.as_tuple().exponent for x in numbers))
            c, *weights = [int(v * scale) for v in numbers]
            m = n // 3 if pos >= 12 else 0
            family = "load" if m else "packing"
            details = identical(weights, c, m, links=pos != 10, spare=int(pos == 11))
            details.update(scale=scale, source_capacity=c, source_order=pos)
            yield (f"pa-{family}-{code}", family, f"{family}-{raw[:-4]}", "base",
                   origin(raw, pos), details)


def gap_sources():
    for raw in ("gap1.txt", "gap5.txt", "gap9.txt"):
        it = iter(map(int, (RAW / raw).read_text().split()))
        if next(it) != 5:
            raise ValueError(raw)
        for pos in range(1, 6):
            m, n = next(it), next(it)
            p, w = [[list(row) for row in zip(*[[next(it) for _ in range(n)]
                                               for _ in range(m)])] for _ in range(2)]
            cap = [next(it) for _ in range(m)]
            if pos < 3:
                continue
            # Exactly n assignments imply min cost = n*shift - max profit.
            shift = 1 + max(map(max, p))
            cost = [[shift - x for x in row] for row in p]
            loads = [0] * m
            choice = [None] * n
            for i in sorted(range(n), key=lambda i: -min(w[i])):
                j = min(range(m), key=lambda j: (loads[j] + w[i][j] > cap[j], w[i][j],
                                                 (loads[j] + w[i][j]) / cap[j]))
                choice[i] = j
                loads[j] += w[i][j]
            details = dict(weights=w, capacity=cap, costs=cost, profit_shift=shift,
                           source_order=pos, loads=loads, assignment=choice,
                           heuristic="lightest-fit", ub_value=sum(cost[i][choice[i]] for i in range(n)))
            yield (f"pa-{raw[:-4]}-{pos}", "gap", f"or-{raw[:-4]}", "base",
                   origin(raw, pos), details)


def synthetic_identical():
    for i, n in enumerate((22, 36, 31, 47, 39, 56, 29, 48)):
        seed = 20291201 + i
        rng = Random(seed)
        if i < 2:
            group = "complement"
            weights = [v for _ in range(n//2) for a in (rng.randint(16, 44),) for v in (a, 100-a)]
        elif i < 4:
            group = "heavy"
            weights = [rng.randint(51, 68) if j % 3 else rng.randint(15, 36) for j in range(n)]
        else:
            group = "mixed"
            weights = [rng.randint(11, 70) for _ in range(n)]
        rng.shuffle(weights)
        d = identical(weights, 100, 0, spare=i % 3, links=i % 2 == 1)
        yield (f"pa-bin-{seed}", "packing", group, "side" if i >= 6 else "base",
               origin(None, seed), d)
    for i, (n, m) in enumerate(((25, 6), (37, 9), (33, 8), (51, 10), (46, 9),
                                 (71, 14), (28, 6), (49, 8))):
        seed = 20291301 + i
        rng = Random(seed)
        if i < 2:
            group = "long-jobs"
            weights = [rng.randint(80, 99) if j <= m else rng.randint(4, 13) for j in range(n)]
        elif i < 4:
            group = "few-sizes"
            weights = [rng.choice((5, 11, 19, 23)) for _ in range(n)]
        else:
            group = "random-jobs"
            weights = [rng.randint(1, 100) for _ in range(n)]
        rng.shuffle(weights)
        yield (f"pa-load-{seed}", "load", group, "side" if i >= 6 else "base",
               origin(None, seed), identical(weights, None, m))


def synthetic_assignment():
    for i, (n, m) in enumerate(((15, 15), (16, 21), (24, 24), (28, 34),
                                 (23, 6), (34, 8), (47, 9), (30, 6), (37, 8),
                                 (45, 10), (26, 6))):
        seed = 20291401 + i
        rng = Random(seed)
        if i < 4:
            group, labels = "unit", list(range(m))
        elif i < 7 or i == 10:
            # Sizes, capacities and costs coincide only within pairs.
            group, labels = "paired", [j//2 for j in range(m)]
        else:
            group, labels = "heterogeneous", list(range(m))

        def expand(a, b):
            row = [rng.randint(a, b) for _ in range(1 + max(labels))]
            return [row[h] for h in labels]

        w = [[1] * m for _ in range(n)] if group == "unit" else [expand(2, 15) for _ in range(n)]
        cost = [expand(1, 100) for _ in range(n)]
        choice = [j % m for j in range(n)]
        rng.shuffle(choice)
        loads = [0] * m
        for h, j in enumerate(choice):
            loads[j] += w[h][j]
        if group == "unit":
            cap = [1] * m
        else:
            cap = [max(x for x, k in zip(loads, labels) if k == h) + 1 for h in labels]
        d = dict(weights=w, capacity=cap, costs=cost, assignment=choice, loads=loads,
                 heuristic="shuffled-round-robin", ub_value=sum(cost[h][j] for h, j in enumerate(choice)))
        yield (f"pa-gap-{seed}", "gap", group, "side" if i == 10 else "base",
               origin(None, seed), d)


def make_rows(family, variant, d):
    n, m = len(d["weights"]), len(d["loads"])
    offset = dict(packing=m, load=1, gap=0)[family]
    size = n*m + offset
    ub, cost, witness = [1] * size, [0] * size, [0] * size
    if family == "packing":
        cost[:m] = [1] * m
    elif family == "load":
        ub[0], cost[0], witness[0] = sum(d["weights"]), 1, d["ub_value"]
    else:
        cost = [x for row in d["costs"] for x in row]

    def cell(i, j):
        return offset + i*m + j

    rows = []
    for i, a in enumerate(d["assignment"]):
        rows.append(("E", 1, [(cell(i, j), 1) for j in range(m)]))
        witness[cell(i, a)] = 1
        if family == "packing":
            witness[a] = 1
    for j in range(m):
        if family == "gap":
            rows.append(("L", d["capacity"][j], [(cell(i, j), row[j]) for i, row in enumerate(d["weights"])]))
        else:
            terms = [(0, -1)] if family == "load" else [(j, -d["capacity"])]
            terms.extend((cell(i, j), w) for i, w in enumerate(d["weights"]))
            rows.append(("L", 0, terms))
    if family == "packing" and d["links"]:
        rows.extend(("L", 0, [(j, -1), (cell(i, j), 1)]) for i in range(n) for j in range(m))
    if variant == "side":
        # Forbid one cell, preserving the existing offline witness.
        j = (d["assignment"][0] + 1) % m
        d["forbidden_cell"] = [0, j]
        rows.append(("L", 0, [(cell(0, j), 1)]))
    if (len(cost) != size or any(not 0 <= x <= u for x, u in zip(witness, ub)) or
            sum(c*x for c, x in zip(cost, witness)) != d["ub_value"]):
        raise ValueError("Inconsistent objective or domain")
    for op, rhs, terms in rows:
        lhs = sum(witness[k] * a for k, a in terms)
        if not terms or len({k for k, _ in terms}) != len(terms) or lhs > rhs or (op == "E" and lhs != rhs):
            raise ValueError("Invalid row or infeasible witness")
    return ub, cost, rows


def create(folder):
    folder.mkdir(parents=True, exist_ok=True)
    past = json.loads((HERE.parent / "holdout/manifest.json").read_text())
    old_hashes = {e["sha256"] for e in past}
    previous = {(e["raw"], e["details"]["source_order"]) for e in past
                if e["family"] in ("gap", "packing", "load")}
    sources = set()
    entries = []
    for name, family, group, variant, meta, d in (*packing_sources(), *gap_sources(),
                                                 *synthetic_identical(), *synthetic_assignment()):
        marker = (meta["raw"], meta.get("source_order", meta.get("seed")))
        if marker in previous or marker in sources:
            raise ValueError(f"Repeated source {name}")
        sources.add(marker)
        ub, cost, rows = make_rows(family, variant, d)
        path = folder / (name + ".bip")
        with path.open("w", encoding="ascii", newline="\n") as out:
            print(len(ub), len(rows), 0, file=out)
            print(*ub, file=out)
            print(*cost, file=out)
            for op, rhs, terms in rows:
                print(op, rhs, len(terms), *(v for term in terms for v in term), file=out)
        entries.append(dict(name=name, family=family, file=path.name, sha256=digest(path),
                            group=group, variant=variant, n=len(d["weights"]), columns=len(d["loads"]),
                            variables=len(ub), main_rows=len(rows), cuts=0, details=d, **meta))
    fingerprints = {e["sha256"] for e in entries}
    if len(entries) != 48 or len(fingerprints) != 48 or fingerprints & old_hashes:
        raise ValueError("Cohort mismatch")
    return entries


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", type=Path, default=ROOT / "build/packing-blind")
    ap.add_argument("--manifest", type=Path, default=HERE / "manifest.json")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()
    data = create(args.models)
    if args.write_manifest:
        with args.manifest.open("x") as out:
            print(json.dumps(data, indent=2), file=out)
    elif data != json.loads(args.manifest.read_text()):
        raise ValueError("Generated inputs differ from the frozen manifest")
    print(f"{len(data)} verified models in {args.models}")
