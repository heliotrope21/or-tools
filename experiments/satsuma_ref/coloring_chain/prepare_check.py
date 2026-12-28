"""Generate a second independent coloring check without search or screening.

Each row of the fixed plan emits both palettes. For unconditioned random graphs,
source-order first fit supplies an upper certificate only. No graph is rejected
or regenerated based on a coloring policy or a CP result.
"""
import argparse
import hashlib
from itertools import combinations
import json
from pathlib import Path
from random import Random
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CHAIN = HERE / "prepare.py"
RETRY = HERE.parent / "coloring_retry/prepare.py"

# group, seed, vertex count, generator parameters
PLAN = (
    ("dense", 20290100, 50, dict(probability=.25)),
    ("dense", 20290101, 65, dict(probability=.30)),
    ("dense", 20290102, 80, dict(probability=.34)),
    ("dense", 20290103, 75, dict(probability=.38)),
    ("dense", 20290104, 88, dict(probability=.42)),
    ("dense", 20290105, 77, dict(probability=.46)),
    ("dense", 20290106, 69, dict(probability=.50)),
    ("dense", 20290107, 60, dict(probability=.55)),
    ("planted", 20290108, 58, dict(probability=.18, k=4)),
    ("planted", 20290109, 67, dict(probability=.31, k=6)),
    ("planted", 20290110, 82, dict(probability=.40, k=7)),
    ("planted", 20290111, 92, dict(probability=.49, k=9)),
    ("join", 20290112, 56, dict(length=53, width=1, hubs=3)),
    ("join", 20290113, 84, dict(length=79, width=1, hubs=5)),
    ("line", 20290114, 63, dict(k=6)),
    ("line", 20290115, 86, dict(k=8)),
)


def create(folder):
    chain = runpy.run_path(str(CHAIN))
    retry = runpy.run_path(str(RETRY))
    digest = chain["digest"]
    shapes = chain["previous_shapes"]()
    first = json.loads((HERE / "manifest.json").read_text())
    shapes.update((e["n"], e["edges"]) for e in first)
    saved = sys.path.copy()
    try:
        writer = runpy.run_path(str(HERE.parent / "forced_bound/prepare.py"))["write_base"]
    finally:
        sys.path[:] = saved

    entries = []
    folder.mkdir(parents=True, exist_ok=True)
    for group, seed, n, params in PLAN:
        graph = f"chain-check-{group}-{seed}"
        order = list(range(n))
        Random(seed + 10000).shuffle(order)
        meta = dict(params)
        if group == "join":
            generator = CHAIN
            edges, colors, clique, cycle = chain["odd_graph"](**params)
            meta["odd_cycle"] = [order[v]+1 for v in cycle]
            meta["join_clique"] = [order[v]+1 for v in range(params["hubs"])]
        else:
            generator = RETRY
            make = retry["unconditioned" if group == "dense" else group]
            edges, colors, clique = make(n, Random(seed), **params)
        edges = sorted(tuple(sorted((order[i], order[j]))) for i, j in edges)
        clique = sorted(order[v] for v in clique)
        witness = [-1] * n
        for v, c in enumerate(colors):
            witness[order[v]] = c
        lb, ub = len(clique), max(witness) + 1
        if (not 50 <= n <= 92 or (n, len(edges)) in shapes or not edges or
                edges != sorted(set(edges))):
            raise ValueError(f"Duplicate shape or invalid graph {graph}")
        shapes.add((n, len(edges)))
        adj = [set() for _ in range(n)]
        for i, j in edges:
            if not 0 <= i < j < n or witness[i] == witness[j]:
                raise ValueError(f"Invalid edge or witness {graph}")
            adj[i].add(j)
            adj[j].add(i)
        if (set(witness) != set(range(ub)) or not 2 <= lb <= ub or
                len(set(clique)) != lb or any(j not in adj[i] for i, j in combinations(clique, 2))
                or (group in ("planted", "line") and lb != ub)):
            raise ValueError(f"Invalid certificate {graph}")
        if group == "join":
            chain["check_odd"](meta, adj, ub)
        code = json.dumps([n, edges], separators=(",", ":")).encode()
        graph_hash = hashlib.sha256(code).hexdigest()
        for variant, m in (("base", ub), ("plus2", ub + 2)):
            name = f"{graph}-{variant}"
            path = folder / f"{name}.bip"
            size, rows = writer(path, adj, edges, m)
            entries.append(dict(
                name=name, file=path.name, family="color", group=group, graph=graph,
                variant=variant, sha256=digest(path), graph_sha256=graph_hash,
                source="synthetic", source_revision="v1", raw=str((HERE / "prepare_check.py").relative_to(ROOT)),
                source_sha256=digest(Path(__file__)), seed=seed, permutation_seed=seed + 10000,
                generator=str(generator.relative_to(ROOT)), generator_sha256=digest(generator),
                **meta, n=n, columns=m, variables=size, main_rows=rows, cuts=0,
                edges=len(edges), edge_records=len(edges), lb=lb, forced=lb == m,
                certificate=dict(kind="clique", vertices=[v+1 for v in clique]),
                details=dict(assignment=witness, ub_value=ub, lb_value=lb,
                             edges=len(edges), edge_records=len(edges))))
    if (len(entries) != 32 or len({e["name"] for e in entries}) != 32 or
            len({e["sha256"] for e in entries}) != 32 or
            len({e["graph_sha256"] for e in entries}) != 16):
        raise ValueError("Incomplete check cohort")
    return entries


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", type=Path, default=ROOT / "build/chain-check-inputs")
    ap.add_argument("--manifest", type=Path, default=HERE / "check_manifest.json")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()
    data = create(args.models)
    if args.write_manifest:
        with args.manifest.open("x") as out:
            print(json.dumps(data, indent=2), file=out)
    elif data != json.loads(args.manifest.read_text()):
        raise ValueError("Generated inputs differ from frozen check manifest")
    print(f"{len(data)} models from 16 distinct graphs in {args.models}")
