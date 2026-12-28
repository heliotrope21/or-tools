"""Build the retry blind cohort without running any CP search or retry policy.

The six families and all seeds are fixed. A vertex count disjoint from every
previous graph and every other new graph rules out relabeled duplicates.
Witnesses certify the input sizes and are kept out of solver input files.
"""
import argparse
import hashlib
from itertools import combinations, count
import json
from pathlib import Path
from random import Random
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
WINDOWS = Path("ortools/routing/parsers/testdata/pdptw_LRC2_10_6.txt")
WINDOWS_REV = "6560fc2f5e7f4bdd0799c7a839306c13629089c6"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dag(n, rng, probability):
    # Edges of the comparability graph are the transitive closure. Longest
    # paths to sinks give both a proper coloring and a matching clique.
    reach, paths = [set() for _ in range(n)], [[] for _ in range(n)]
    for i in reversed(range(n)):
        children = [j for j in range(i + 1, n) if rng.random() < probability]
        reach[i] = set(children).union(*(reach[j] for j in children))
        paths[i] = [i] + max((paths[j] for j in children), key=len, default=[])
    edges = [(i, j) for i in range(n) for j in reach[i]]
    return edges, [len(p) - 1 for p in paths], max(paths, key=len)


def planted(n, rng, probability, k):
    # Independently sampled cross-class conflicts plus a transversal clique.
    colors = list(range(k)) + [rng.randrange(k) for _ in range(n-k)]
    edges = [(i, j) for i, j in combinations(range(n), 2)
             if colors[i] != colors[j] and (j < k or rng.random() < probability)]
    return edges, colors, list(range(k))


def line(n, rng, k):
    # Distinct cyclic shifts give k disjoint matchings in a bipartite graph.
    # Keep one complete star, sample the remaining edges, then take its line
    # graph. The matchings certify k colors and the star certifies a k-clique.
    width = (n + k - 1) // k + 2
    shifts = rng.sample(range(width), k)
    pairs = [(0, shift) for shift in shifts]
    pairs += rng.sample([(i, shift) for i in range(1, width) for shift in shifts], n-k)
    endpoints = [(i, (i + shift) % width) for i, shift in pairs]
    edges = [(i, j) for i, j in combinations(range(n), 2)
             if any(endpoints[i][a] == endpoints[j][a] for a in (0, 1))]
    return edges, [shifts.index(shift) for _, shift in pairs], list(range(k))


def unconditioned(n, rng, probability):
    # No rejection sampling. Size the palette by first fit in source order.
    # The clique is just a lower bound, not necessarily the chromatic number.
    edges = [(i, j) for i, j in combinations(range(n), 2) if rng.random() < probability]
    earlier = [set() for _ in range(n)]
    for i, j in edges:
        earlier[j].add(i)
    colors, clique = [], []
    for i in range(n):
        taken = {colors[j] for j in earlier[i]}
        colors.append(next(c for c in count() if c not in taken))
        if all(j in earlier[i] for j in clique):
            clique.append(i)
    return edges, colors, clique if len(clique) >= 2 else list(edges[0])


def synthetic():
    families = (
        ("dag", dag, (65, 71, 77, 83, 89, 94, 101, 107),
         (.045, .055, .065, .073, .036, .046, .056, .066), ()),
        ("planted", planted, (62, 68, 78, 82, 85, 91, 98, 102, 108, 113),
         (.12, .24, .36, .48, .16, .26, .34, .43, .19, .31), (4, 5, 6, 7, 8, 5, 6, 7, 8, 9)),
        ("line", line, (67, 72, 79, 84, 92, 99, 103, 109), (), (5, 6, 7, 8, 9, 7, 9, 10)),
        ("sparse", unconditioned, (69, 86, 97, 111), (.07, .10, .13, .16), ()),
        ("dense", unconditioned, (58, 61, 66, 70), (.32, .39, .46, .53), ()),
    )
    for group_id, (group, make, sizes, probs, ks) in enumerate(families):
        for i, n in enumerate(sizes):
            seed = 20280100 + group_id * 100 + i
            params = {}
            if probs:
                params["probability"] = probs[i]
            if ks:
                params["k"] = ks[i]
            edges, colors, clique = make(n, Random(seed), **params)
            # Independent label permutations conceal construction order.
            order = list(range(n))
            Random(seed + 10000).shuffle(order)
            edges = [tuple(sorted((order[a], order[b]))) for a, b in edges]
            shuffled = [0] * n
            for j in range(n):
                shuffled[order[j]] = colors[j]
            meta = dict(source="synthetic", source_revision="v1", seed=seed,
                        permutation_seed=seed + 10000, **params)
            yield (group, f"retry-{group}-{seed}", sorted(edges), shuffled,
                   sorted(order[v] for v in clique), meta)


def windows():
    # Project service windows onto half-open intervals [ready, due + duration).
    # This measures overlap of possible service periods, not a routing model.
    lines = (ROOT / WINDOWS).read_text().splitlines()
    jobs = [list(map(int, line.split())) for line in lines[1:] if line.strip()]
    if len(jobs) != 1009 or any(len(r) != 9 or r[0] != i for i, r in enumerate(jobs)):
        raise ValueError("Unexpected pickup/delivery source")
    first = 1
    for n in (63, 93, 104, 106, 112, 114):
        spans = [(r[4], r[5] + r[6]) for r in jobs[first:first+n]]
        if any(a >= b for a, b in spans):
            raise ValueError("Nonpositive interval")
        edges = [(i, j) for i, j in combinations(range(n), 2)
                 if max(spans[i][0], spans[j][0]) < min(spans[i][1], spans[j][1])]
        colors, ends = [0] * n, []
        for i in sorted(range(n), key=lambda j: spans[j][0]):
            a, b = spans[i]
            c = next((c for c, end in enumerate(ends) if end <= a), len(ends))
            if c == len(ends):
                ends.append(b)
            else:
                ends[c] = b
            colors[i] = c
        clique = max(([j for j, (a, b) in enumerate(spans) if a <= t < b]
                      for t, _ in spans), key=len)
        meta = dict(source=str(WINDOWS), raw=WINDOWS.name, source_revision=WINDOWS_REV,
                    source_sha256=digest(ROOT / WINDOWS), first_customer=first)
        yield "windows", f"retry-lrc2-{first}", edges, colors, clique, meta
        first += n


def create(folder):
    saved = sys.path.copy()
    try:
        prior = runpy.run_path(str(HERE.parent / "slack_primal/prepare.py"))
        writer = runpy.run_path(str(HERE.parent / "forced_bound/prepare.py"))["write_base"]
    finally:
        sys.path[:] = saved
    sizes = {n for n, _ in prior["previous_shapes"]()}
    sizes.update(e["n"] for e in json.loads((HERE.parent / "slack_primal/manifest.json").read_text()))
    entries, groups = [], set()
    folder.mkdir(parents=True, exist_ok=True)
    for group, graph, edges, colors, clique, metadata in (*synthetic(), *windows()):
        n, lb, ub = len(colors), len(clique), max(colors) + 1
        if n in sizes or edges != sorted(set(edges)) or not edges:
            raise ValueError(f"Duplicate size or malformed graph {graph}")
        sizes.add(n)
        adj = [set() for _ in range(n)]
        for i, j in edges:
            if not 0 <= i < j < n:
                raise ValueError(f"Invalid edge {graph}")
            adj[i].add(j)
            adj[j].add(i)
        if (not 2 <= lb <= ub or ub < 3 or len(set(clique)) != lb or
                any(j not in adj[i] for i, j in combinations(clique, 2)) or
                (group not in ("sparse", "dense") and lb != ub)):
            raise ValueError(f"Invalid lower certificate {graph}")
        code = json.dumps([n, edges], separators=(",", ":")).encode()
        graph_hash = hashlib.sha256(code).hexdigest()
        variants = [("base", ub), ("plus2", ub + 2)]
        if group not in groups:
            groups.add(group)
            variants.append(("side", ub))
        for variant, m in variants:
            name = f"{graph}-{variant}"
            path = folder / (name + ".bip")
            size, rows = writer(path, adj, edges, m)
            witness = colors
            side = {}
            if variant == "side":
                rows += 1
                body = path.read_bytes().split(b"\n", 1)[1]
                path.write_bytes(f"{size} {rows} 0\n".encode() + body + f"L 0 1 {m} 1\n".encode())
                if colors[0] == 0:
                    witness = [1-c if c < 2 else c for c in colors]
                side["side"] = "x[0,0] <= 0"
            if (min(witness) < 0 or max(witness) + 1 != ub or rows > 60000 or
                    any(witness[i] == witness[j] for i, j in edges) or (side and witness[0] == 0)):
                raise ValueError(f"Invalid assignment or model size {name}: {rows} rows")
            entries.append(dict(
                name=name, file=path.name, family="color", group=group, graph=graph,
                variant=variant, sha256=digest(path), graph_sha256=graph_hash,
                **metadata, **side, n=n, columns=m, variables=size, main_rows=rows,
                cuts=0, edges=len(edges), edge_records=len(edges), lb=lb, forced=lb == m,
                certificate=dict(kind="clique", vertices=[v+1 for v in clique]),
                details=dict(assignment=witness, ub_value=ub, lb_value=lb,
                             edges=len(edges), edge_records=len(edges))))
    if len({e["sha256"] for e in entries}) != 86 or len({e["graph"] for e in entries}) != 40:
        raise ValueError("Incomplete cohort")
    return entries


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", type=Path, default=ROOT / "build/retry-inputs")
    ap.add_argument("--manifest", type=Path, default=HERE / "manifest.json")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()
    data = create(args.models)
    if args.write_manifest:
        with args.manifest.open("x") as out:
            print(json.dumps(data, indent=2), file=out)
    elif data != json.loads(args.manifest.read_text()):
        raise ValueError("Generated inputs differ from frozen manifest")
    print(f"{len(data)} models from 40 distinct graphs in {args.models}")
