"""Rebuild a fixed blind set of conflict graphs. No CP solver is run.

The local scheduling and routing data are transformed into coloring problems.
Original scheduling objectives and routing constraints are not modeled. The
offline clique and DSATUR witnesses are never included in a solver input.
"""
import argparse
from decimal import Decimal
import hashlib
from itertools import combinations
import json
from pathlib import Path
from random import Random
import runpy
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCIP = Path.home() / "Desktop/HybirdSolver/third_party/scip"
SCHED = Path("applications/Scheduler/data")
ROUTE = Path("ortools/routing/parsers/testdata")
SCIP_REV = "0c80fdd8e91d7d9f23c0c7a55b68884209d5f27c"
WINDOWS_REV = "ce2b46b956d87fd7fe90bdda9f239e85f977a638"
TSPLIB_REV = "6560fc2f5e7f4bdd0799c7a839306c13629089c6"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source(root, path, revision, **kwargs):
    return dict(source=str(path), raw=path.name, source_revision=revision,
                source_sha256=digest(root / path), **kwargs)


def conflicts(vertices, incompatible):
    return [(i, j) for i, j in combinations(range(len(vertices)), 2)
            if incompatible(vertices[i], vertices[j])]


def placements(path):
    # One vertex per feasible earliest/latest placement of a job on a machine.
    # Mutually exclusive alternatives and resource collisions form the edges.
    n, m, *fields = map(int, path.read_text().split())
    if (n, m, len(fields)) != (10, 4, 3 * n * m + m + 2 * n):
        raise ValueError(f"Malformed cmin data {path}")
    if fields[3*n*m:3*n*m + m] != [1] * m:
        raise ValueError(f"Non-unit capacity {path}")
    options = []
    for machine in range(m):
        for job in range(n):
            k = 3 * (machine * n + job)
            duration, demand, _ = fields[k:k+3]
            release, due = fields[3*n*m+m+2*job:3*n*m+m+2*job+2]
            if demand != 1 or duration <= 0:
                raise ValueError(f"Invalid operation {path}")
            if release <= due - duration:
                for t in sorted({release, due - duration}):
                    options.append((machine, job, t, t + duration))
    edges = conflicts(options, lambda a, b: a[1] == b[1] or
                      (a[0] == b[0] and max(a[2], b[2]) < min(a[3], b[3])))
    return len(options), edges


def local_graphs(scip):
    for i in range(1, 6):
        path = SCHED / f"c10j4m{i}.cmin"
        yield "cmin", path.stem, *placements(scip / path), source(scip, path, SCIP_REV)

    # Five disjoint groups of 96 customers. Each starts service at ready time.
    path = ROUTE / "C1_10_2.TXT"
    jobs = [list(map(int, line.split())) for line in
            (ROOT / path).read_text().splitlines() if len(line.split()) == 7
            and line.split()[0].isdigit()]
    if len(jobs) != 1001 or any(row[0] != i for i, row in enumerate(jobs)):
        raise ValueError("Unexpected customer sequence")
    for first in range(1, 481, 96):
        intervals = [(row[4], row[4] + row[6]) for row in jobs[first:first+96]]
        edges = conflicts(intervals, lambda a, b: max(a[0], b[0]) < min(a[1], b[1]))
        yield ("service", f"c1-service-{first}", 96, edges,
               source(ROOT, path, WINDOWS_REV, first_customer=first))

    # Six disjoint groups of 96 cities. Symmetrize the eight nearest neighbors
    # within each group, using exact squared decimal distances and city ids.
    path = ROUTE / "tsplib_ar9152.tsp"
    records = (ROOT / path).read_text().split("NODE_COORD_SECTION")[1].splitlines()
    cities = [line.split() for line in records if len(line.split()) == 3]
    if len(cities) != 9152 or any(int(row[0]) != i+1 for i, row in enumerate(cities)):
        raise ValueError("Unexpected TSPLIB sequence")
    for first in range(1, 577, 96):
        points = [(Decimal(x), Decimal(y)) for _, x, y in cities[first-1:first+95]]
        edges = set()
        for i, (x, y) in enumerate(points):
            nearest = sorted(((x-u)**2 + (y-v)**2, j)
                             for j, (u, v) in enumerate(points) if j != i)
            edges.update((min(i, j), max(i, j)) for _, j in nearest[:8])
        yield ("geo", f"ar-nearest-{first}", 96, sorted(edges),
               source(ROOT, path, TSPLIB_REV, first_city=first, neighbors=8))


def synthetic_graphs():
    for family, group in enumerate(("sparse", "dense", "chordal", "line")):
        for t, n in enumerate((64, 76, 88, 100)):
            seed = 20271200 + 10 * family + t
            rng = Random(seed)
            params = dict(seed=seed, source="synthetic", source_revision="v1")
            if group in ("sparse", "dense"):
                p = 0.10 if group == "sparse" else 0.46
                params.update(probability=p, planted_c5=group == "sparse")
                edges = [(i, j) for i, j in combinations(range(n), 2)
                         if rng.random() < p]
                if group == "sparse":
                    # An induced five-cycle guarantees a non-perfect graph.
                    edges = [(i, j) for i, j in edges if j >= 5]
                    edges += [(0, 1), (1, 2), (2, 3), (3, 4), (0, 4)]
            elif group == "chordal":
                # Random k-tree. Attach to a k-clique and replace one vertex
                # to produce a new k-clique available for later attachments.
                k = 4 + 2 * t
                params["treewidth"] = k
                blocks = [list(range(k))]
                edges = list(combinations(range(k), 2))
                for v in range(k, n):
                    block = rng.choice(blocks).copy()
                    edges.extend((i, v) for i in block)
                    block[rng.randrange(k)] = v
                    blocks.append(block)
            else:
                # Each sampled bipartite edge is a vertex of the line graph.
                params["partition_sizes"] = [12, 12]
                pairs = [divmod(x, 12) for x in rng.sample(range(144), n)]
                edges = conflicts(pairs, lambda a, b: a[0] == b[0] or a[1] == b[1])
            yield group, f"{group}-{seed}", n, sorted(edges), params


def previous_shapes():
    shapes = set()
    for file in ("holdout/manifest.json", "holdout/results/density/config.json",
                 "forced_bound/manifest.json", "native_primal/manifest.json"):
        data = json.loads((HERE.parent / file).read_text())
        for e in data["entries"] if isinstance(data, dict) else data:
            if e["family"] == "color":
                shapes.add((e["n"], e["details"]["edges"]))
    return shapes


def create(scip, folder):
    saved = sys.path.copy()
    try:
        base = runpy.run_path(str(HERE.parent / "forced_bound/prepare.py"))
    finally:
        sys.path[:] = saved
    shapes = previous_shapes()
    groups = set()
    entries = []
    folder.mkdir(parents=True, exist_ok=True)
    for group, graph, n, edges, meta in (*local_graphs(scip), *synthetic_graphs()):
        # Different vertex or edge counts rule out isomorphic graphs.
        if (n, len(edges)) in shapes or sorted(set(edges)) != edges or not edges:
            raise ValueError(f"Duplicate graph size or malformed edges {graph}: {n}, {len(edges)}")
        shapes.add((n, len(edges)))
        graph_hash = hashlib.sha256(json.dumps([n, edges], separators=(",", ":")).encode()).hexdigest()
        adj = [set() for _ in range(n)]
        for i, j in edges:
            if not 0 <= i < j < n:
                raise ValueError(f"Invalid edge in {graph}")
            adj[i].add(j)
            adj[j].add(i)
        colors = base["models"].color_ub(adj)
        ub = max(colors) + 1
        candidates = [vs for vs, k in base["models"].color_cuts(adj) if k == 1]
        clique = max(candidates, key=len, default=edges[0])
        lb = len(clique)
        if (min(colors) < 0 or lb > ub or ub < 3 or
                any(j not in adj[i] for i, j in combinations(clique, 2))):
            raise ValueError(f"Invalid certificates for {graph}")
        variants = [("base", ub), ("plus1", ub + 1), ("plus3", ub + 3)]
        if group not in groups:
            groups.add(group)
            variants.append(("side", ub))
        for variant, m in variants:
            name = f"{graph}-{variant}"
            dest = folder / f"{name}.bip"
            size, rows = base["write_base"](dest, adj, edges, m)
            assignment = colors
            extra = {}
            if variant == "side":
                rows += 1
                body = dest.read_bytes().split(b"\n", 1)[1]
                dest.write_bytes(f"{size} {rows} 0\n".encode() + body + f"L 0 1 {m} 1\n".encode())
                if colors[0] == 0:
                    assignment = [1-c if c < 2 else c for c in colors]
                extra["side"] = "x[0,0] <= 0"
            if (len(assignment) != n or not 0 <= min(assignment) <= max(assignment) < m
                    or any(assignment[i] == assignment[j] for i, j in edges)
                    or (variant == "side" and assignment[0] == 0) or rows > 100000):
                raise ValueError(f"Bad coloring or size for {name}")
            entries.append(dict(
                name=name, file=dest.name, family="color", group=group, graph=graph,
                variant=variant, sha256=digest(dest), graph_sha256=graph_hash, **meta, **extra,
                n=n, columns=m, variables=size, main_rows=rows, cuts=0, edges=len(edges),
                edge_records=len(edges), lb=lb, forced=lb == m,
                certificate=dict(kind="clique", vertices=[i+1 for i in clique]),
                details=dict(assignment=assignment, ub_value=ub, lb_value=lb,
                             edges=len(edges), edge_records=len(edges))))
    if len({r["sha256"] for r in entries}) != 103 or len({r["graph"] for r in entries}) != 32:
        raise ValueError("Incomplete blind cohort")
    return entries


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scip", type=Path, default=SCIP)
    ap.add_argument("--models", type=Path, default=ROOT / "build/slack-inputs")
    ap.add_argument("--manifest", type=Path, default=HERE / "manifest.json")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()
    entries = create(args.scip, args.models)
    if args.write_manifest:
        with args.manifest.open("x") as f:
            print(json.dumps(entries, indent=2), file=f)
    elif entries != json.loads(args.manifest.read_text()):
        raise ValueError("Source, witnesses or generated input differ from manifest")
    print(f"{len(entries)} models from 32 graphs in {args.models}")


if __name__ == "__main__":
    main()
