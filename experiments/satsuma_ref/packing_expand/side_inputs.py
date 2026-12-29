"""Frozen independent cohort for priced assignment cells with a unary ban."""
import argparse
from io import StringIO
import json
from pathlib import Path
from random import Random

from prepare import HERE, ROOT, encode, first


def instances():
    for k in range(24):
        seed = 20311001 + k
        rng = Random(seed)
        group = ("unit", "excess", "general")[k // 8]
        n = (12, 15, 17, 20, 23, 26, 29, 32)[k % 8]
        m = n + (k % 2) * 3 if group == "unit" else (4, 5, 5, 6, 6, 7, 8, 9)[k % 8]
        assignment = [i % m for i in range(n)]
        rng.shuffle(assignment)
        if group == "general":
            weights = [[rng.randint(1, 13) for _ in range(m)] for _ in range(n)]
        else:
            unit = [1] * m if group == "unit" else [rng.randint(2, 8) for _ in range(m)]
            weights = [unit[:] for _ in range(n)]
        load = [0] * m
        for i, j in enumerate(assignment):
            load[j] += weights[i][j]
        if group == "unit":
            capacity = [1] * m
        elif group == "excess":
            capacity = [w * ((n + m - 1) // m) + rng.randrange(w) for w in unit]
        else:
            capacity = [v + (k % 3) * 3 for v in load]
        # Keep every coefficient nonzero. Alternate an especially attractive
        # forbidden edge with an expensive one in each group.
        costs = [[rng.randint(1, 95) * rng.choice((-1, 1)) for _ in range(m)]
                 for _ in range(n)]
        banned = (assignment[0] + 1) % m
        costs[0][banned] = -120 if k % 2 == 0 else 120
        yield seed, group, dict(weights=weights, costs=costs, capacity=capacity,
                                loads=load, assignment=assignment,
                                heuristic="shuffled-round-robin",
                                ub_value=sum(costs[i][j] for i, j in enumerate(assignment)))


def create(folder):
    folder.mkdir(parents=True, exist_ok=True)
    history = [e for name in ("holdout", "packing_assignment", "packing_expand")
               for e in json.loads((HERE.parent / name / "manifest.json").read_text())]
    seeds = {e.get("seed") for e in history}
    hashes = {e["sha256"] for e in history}
    data = []
    for seed, group, d in instances():
        ub, cost, rows = encode("gap", "side", d)
        n, m = len(d["weights"]), len(d["loads"])
        if len(rows) != n+m+1 or not cost[d["forbidden_cell"][1]]:
            raise ValueError("Missing priced ban")
        name = f"px-side-{seed}"
        path = folder / (name + ".bip")
        stream = StringIO()
        print(len(ub), len(rows), 0, file=stream)
        print(*ub, file=stream)
        print(*cost, file=stream)
        for op, rhs, terms in rows:
            print(op, rhs, len(terms), *(v for term in terms for v in term), file=stream)
        content = stream.getvalue().encode("ascii")
        if not path.exists():
            with path.open("xb") as out:
                out.write(content)
        if path.read_bytes() != content:
            raise ValueError(f"Unexpected file {path}")
        digest = first.digest(path)
        if seed in seeds or digest in hashes:
            raise ValueError(f"Repeated input {name}")
        seeds.add(seed)
        hashes.add(digest)
        data.append(dict(name=name, family="gap", file=path.name, sha256=digest,
                         group=group, variant="side", n=n, columns=m, variables=len(ub),
                         main_rows=len(rows), cuts=0, details=d, source="synthetic",
                         raw=str(Path(__file__).resolve().relative_to(ROOT)),
                         source_sha256=first.digest(Path(__file__)), seed=seed))
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, default=ROOT / "build/pack2-side")
    parser.add_argument("--write-manifest", action="store_true")
    args = parser.parse_args()
    manifest = HERE / "side_manifest.json"
    entries = create(args.models)
    if args.write_manifest:
        with manifest.open("x") as f:
            print(json.dumps(entries, indent=2), file=f)
    if entries != json.loads(manifest.read_text()) or len(entries) != 24:
        raise ValueError("Changed cohort")
    print(len(entries), "verified models", first.digest(manifest))
