"""Build the second packing cohort without invoking or consulting a solver.

The roster is unconditional. Each BIP uses one encoding and one independent
source. Input feasibility witnesses size the model and are never solver hints.
"""
import argparse
from decimal import Decimal
import json
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
from packing_assignment import prepare as first


def library():
    # One-based positions 1..14 were reserved for earlier work.
    variants = ("base", "order", "slack", "reverse", "base", "reverse")
    for raw in ("binpack1.txt", "binpack5.txt"):
        values = iter((first.RAW / raw).read_text().split())
        if int(next(values)) != 20:
            raise ValueError(raw)
        for pos in range(1, 21):
            code, cap, n = next(values), Decimal(next(values)), int(next(values))
            next(values)  # Ignore published target.
            numbers = [cap] + [Decimal(next(values)) for _ in range(n)]
            if pos < 15:
                continue
            scale = 10 ** max(0, max(-v.as_tuple().exponent for v in numbers))
            c, *weights = [int(v * scale) for v in numbers]
            machines = n // 3 if pos > 18 else 0
            family = "load" if machines else "packing"
            d = first.identical(weights, c, machines, links=(pos == 15))
            d.update(scale=scale, source_capacity=c, source_order=pos)
            yield (f"px-{family}-{code}", family, f"{family}-{raw[:-4]}",
                   variants[pos - 15], first.origin(raw, pos), d)
        if next(values, None) is not None:
            raise ValueError(f"Trailing record in {raw}")


def source(seed):
    return dict(source="synthetic", raw=str(Path(__file__).resolve().relative_to(ROOT)),
                source_sha256=first.digest(Path(__file__)), seed=seed)


def bins():
    variants = ("base", "order", "slack", "reverse", "base", "side",
                "slack", "order", "base", "reverse", "side", "order")
    for i, n in enumerate((21, 27, 36, 42, 30, 48, 23, 32, 41, 55, 34, 45)):
        seed = 20300111 + i
        rng = Random(seed)
        if i < 6:
            group = "triples"
            # Hidden full triples. The original triples are not used by FFD.
            weights = []
            for _ in range(n // 3):
                a, b = rng.randint(17, 29), rng.randint(28, 37)
                weights.extend((a, b, 100 - a - b))
        elif i < 9:
            group = "heavy"
            weights = [rng.randint(51, 72) if h % 5 < 3 else rng.randint(12, 42)
                       for h in range(n)]
        else:
            group = "mixed"
            weights = [rng.randint(8, 69) for _ in range(n)]
        rng.shuffle(weights)
        d = first.identical(weights, 100, 0, spare=1 + i % 2, links=(i == 4))
        yield f"px-bin-{seed}", "packing", group, variants[i], source(seed), d


def loads():
    variants = ("base", "reverse", "base", "side", "reverse", "base", "side", "reverse")
    for i, (n, m) in enumerate(((25, 5), (34, 7), (32, 6), (44, 11),
                                 (29, 6), (52, 10), (39, 8), (61, 12))):
        seed = 20300211 + i
        rng = Random(seed)
        if i < 2:
            group = "long-jobs"
            w = [rng.randint(70, 97) if k <= m else rng.randint(4, 16) for k in range(n)]
        elif i < 5:
            group = "few-sizes"
            w = [rng.choice((8, 11, 13, 21, 34)) for _ in range(n)]
        else:
            group = "mixed"
            w = [rng.randint(8, 75) for _ in range(n)]
        rng.shuffle(w)
        yield f"px-load-{seed}", "load", group, variants[i], source(seed), first.identical(w, None, m)


def assignments():
    # Unit and excess use unit weights. Excess has multiple positions per agent.
    # All other groups have nonuniform consumption. Paired agents are exchangeable
    # until a side restriction is imposed.
    shapes = {
        "unit": ((14, 14), (19, 23), (26, 26), (27, 31)),
        "excess": ((18, 6), (31, 8), (34, 7), (39, 10)),
        "paired": ((21, 6), (38, 8), (32, 8), (37, 10)),
        "tight": ((23, 5), (29, 7), (42, 8), (46, 9)),
        "loose": ((27, 6), (33, 8), (37, 9), (48, 10)),
    }
    for g, (group, sizes) in enumerate(shapes.items()):
        for k, (n, m) in enumerate(sizes):
            variant = ("base", "slack", "reverse", "side")[k]
            seed = 20300301 + 4*g + k
            rng = Random(seed)
            labels = [j // 2 if group == "paired" else j for j in range(m)]

            def expand(low, high):
                values = [rng.randint(low, high) for _ in range(max(labels) + 1)]
                return [values[h] for h in labels]

            weights = ([[1] * m for _ in range(n)] if group in ("unit", "excess")
                       else [expand(1, 16) for _ in range(n)])
            costs = [expand(1, 120) for _ in range(n)]
            choice = [i % m for i in range(n)]
            rng.shuffle(choice)
            load = [0] * m
            for i, j in enumerate(choice):
                load[j] += weights[i][j]
            if group == "unit":
                cap = [1] * m
            elif group == "excess":
                cap = [(n + m - 1) // m + 1] * m
            elif group == "paired":
                cap = [max(load[j] for j, label in enumerate(labels) if label == h) for h in labels]
            elif group == "tight":
                cap = load[:]
            else:
                cap = [2*x + 15 for x in load]
            d = dict(weights=weights, costs=costs, assignment=choice, capacity=cap,
                     loads=load, heuristic="shuffled-round-robin",
                     ub_value=sum(costs[i][j] for i, j in enumerate(choice)))
            yield f"px-gap-{seed}", "gap", group, variant, source(seed), d


def encode(family, variant, d):
    ub, costs, rows = first.make_rows(family, variant, d)
    n, m = len(d["weights"]), len(d["loads"])
    offset = {"packing": m, "load": 1, "gap": 0}[family]
    witness = [0] * len(ub)
    for i, j in enumerate(d["assignment"]):
        witness[offset + i*m + j] = 1
        if family == "packing":
            witness[j] = 1
    if family == "load":
        witness[0] = max(d["loads"])
    if variant == "order":
        if family != "packing":
            raise ValueError(family)
        rows.extend(("G", 0, [(j, 1), (j+1, -1)]) for j in range(m - 1))
    elif variant == "slack":
        for j in range(m):
            _, rhs, terms = rows[n+j]
            c = d["capacity"] if family == "packing" else d["capacity"][j]
            value = rhs - sum(a * witness[v] for v, a in terms)
            rows[n+j] = ("E", rhs, terms + [(len(ub), 1)])
            ub.append(c)
            costs.append(0)
            witness.append(value)
    elif variant == "reverse":
        for k in range(n + m):
            op, rhs, terms = rows[k]
            rows[k] = ("G" if op == "L" else "E", -rhs, [(v, -a) for v, a in terms])
    elif variant not in ("base", "side"):
        raise ValueError(variant)
    for op, rhs, terms in rows:
        lhs = sum(witness[v] * a for v, a in terms)
        if not {"E": lhs == rhs, "L": lhs <= rhs, "G": lhs >= rhs}[op]:
            raise ValueError("Invalid transformed witness")
    if (len(ub) != len(costs) or any(not 0 <= x <= u for x, u in zip(witness, ub))
            or sum(a*x for a, x in zip(costs, witness)) != d["ub_value"]):
        raise ValueError("Invalid objective or domain")
    return ub, costs, rows


def source_key(e):
    if e.get("source") == "synthetic":
        return "seed", e["seed"]
    return e["raw"], e.get("source_order", e["details"].get("source_order"))


def create(folder):
    folder.mkdir(parents=True, exist_ok=True)
    history = [e for previous in ("holdout", "packing_assignment")
               for e in json.loads((HERE.parent / previous / "manifest.json").read_text())]
    used = {source_key(e) for e in history if e["family"] in ("packing", "load", "gap")}
    hashes = {e["sha256"] for e in history}
    entries = []
    for name, family, group, variant, meta, d in (*library(), *bins(), *loads(), *assignments()):
        key = source_key(dict(details=d, **meta))
        if key in used:
            raise ValueError(f"Repeated source {name}")
        used.add(key)
        ub, cost, rows = encode(family, variant, d)
        path = folder / (name + ".bip")
        with path.open("w", encoding="ascii", newline="\n") as stream:
            print(len(ub), len(rows), 0, file=stream)
            print(*ub, file=stream)
            print(*cost, file=stream)
            for op, rhs, terms in rows:
                print(op, rhs, len(terms), *(v for term in terms for v in term), file=stream)
        sha = first.digest(path)
        if sha in hashes:
            raise ValueError(f"Repeated BIP {name}")
        hashes.add(sha)
        entries.append(dict(name=name, family=family, file=path.name, sha256=sha,
                            group=group, variant=variant, n=len(d["weights"]), columns=len(d["loads"]),
                            variables=len(ub), main_rows=len(rows), cuts=0, details=d, **meta))
    if len(entries) != 52 or len({e["name"] for e in entries}) != 52:
        raise ValueError("Roster mismatch")
    return entries


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", type=Path, default=ROOT / "build/pack2-blind")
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
