"""Rebuild the fixed coloring chain blind cohort without CP or search replay.

All graph families, sizes, seeds and city ranges are unconditional. Source-order
first fit sizes palettes on unplanted inputs only. The BIPs contain no hints.
"""
import argparse
from decimal import Decimal
import hashlib
from itertools import combinations, count
import json
from pathlib import Path
from random import Random
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RETRY = HERE.parent / "coloring_retry/prepare.py"
CITIES = Path("ortools/routing/parsers/testdata/tsplib_ar9152.tsp")
CITIES_REV = "6560fc2f5e7f4bdd0799c7a839306c13629089c6"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def odd_graph(length, width, hubs):
    # Join K_hubs to a cycle of independent bags. Consecutive bags are fully
    # adjacent. One representative per bag induces an odd cycle, proving that
    # three colors in addition to those of the hubs are necessary.
    cycle = [hubs + i * width for i in range(length)]
    n = hubs + length * width
    edges = [(i, j) for i, j in combinations(range(n), 2)
             if i < hubs or ((j-hubs)//width - (i-hubs)//width) in (1, length-1)]
    colors = list(range(hubs))
    for i in range(length):
        colors.extend([hubs + (2 if i == length-1 else i % 2)] * width)
    return edges, colors, list(range(hubs)) + cycle[:2], cycle


def synthetic():
    retry = runpy.run_path(str(RETRY))
    families = (
        ("planted", (55, 66, 74, 83, 95, 110),
         (.14, .27, .41, .18, .48, .32), (4, 5, 6, 7, 8, 9)),
        ("line", (57, 68, 81, 92, 105, 117), (), (5, 6, 7, 8, 9, 10)),
        ("sparse", (72, 87, 104, 122), (.08, .11, .14, .17), ()),
        ("dense", (51, 54, 59, 63), (.34, .40, .47, .55), ()),
    )
    for g, (group, sizes, probabilities, ks) in enumerate(families):
        for i, n in enumerate(sizes):
            seed = 20281100 + 100*g + i
            make = retry["unconditioned" if group in ("sparse", "dense") else group]
            params = {}
            if probabilities:
                params["probability"] = probabilities[i]
            if ks:
                params["k"] = ks[i]
            edges, colors, clique = make(n, Random(seed), **params)
            yield group, seed, edges, colors, clique, dict(
                generator=str(RETRY.relative_to(ROOT)), generator_sha256=digest(RETRY), **params)

    for i, (length, width, hubs) in enumerate((
            (53, 1, 0), (61, 1, 1), (73, 1, 2), (83, 1, 3), (97, 1, 5), (113, 1, 7),
            (5, 12, 0), (7, 11, 3), (9, 11, 1), (13, 9, 2))):
        group = "join" if width == 1 else "blowup"
        edges, colors, clique, cycle = odd_graph(length, width, hubs)
        yield group, 20281500 + i, edges, colors, clique, dict(
            length=length, width=width, hubs=hubs, odd_cycle=cycle)


def permuted():
    for group, seed, edges, colors, clique, params in synthetic():
        n = len(colors)
        order = list(range(n))
        Random(seed + 10000).shuffle(order)
        edges = sorted(tuple(sorted((order[i], order[j]))) for i, j in edges)
        shuffled = [0] * n
        for i, c in enumerate(colors):
            shuffled[order[i]] = c
        if "odd_cycle" in params:
            params["odd_cycle"] = [order[v]+1 for v in params["odd_cycle"]]
            params["join_clique"] = [order[v]+1 for v in range(params["hubs"])]
        metadata = dict(source="synthetic", source_revision="v1",
                        raw=str(Path(__file__).resolve().relative_to(ROOT)),
                        source_sha256=digest(Path(__file__)), seed=seed,
                        permutation_seed=seed + 10000, **params)
        yield (group, f"chain-{group}-{seed}", edges, shuffled,
               sorted(order[v] for v in clique), metadata)


def crosses(first, second):
    # Proper interior crossings only. Shared endpoints and collinear segments
    # do not conflict, including when cities share coordinates.
    def orient(a, b, p):
        return (b[0]-a[0]) * (p[1]-a[1]) - (b[1]-a[1]) * (p[0]-a[0])

    a, b = first
    c, d = second
    return (orient(a, b, c) * orient(a, b, d) < 0 and
            orient(c, d, a) * orient(c, d, b) < 0)


def crossings():
    # Pair consecutive city IDs into straight links in disjoint city blocks.
    # These hypothetical links are a projection, not recorded journeys.
    lines = (ROOT / CITIES).read_text().split("NODE_COORD_SECTION")[1].splitlines()
    cities = [line.split() for line in lines if len(line.split()) == 3]
    if len(cities) != 9152 or any(int(row[0]) != i+1 for i, row in enumerate(cities)):
        raise ValueError("Unexpected TSPLIB sequence")
    first = 1201
    for n in (61, 70, 79, 88, 97, 106):
        points = [(Decimal(x), Decimal(y)) for _, x, y in cities[first-1:first-1+2*n]]
        links = list(zip(points[::2], points[1::2]))
        edges = [(i, j) for i, j in combinations(range(n), 2) if crosses(links[i], links[j])]
        earlier = [set() for _ in range(n)]
        for i, j in edges:
            earlier[j].add(i)
        colors = []
        for neighbors in earlier:
            taken = {colors[j] for j in neighbors}
            colors.append(next(c for c in count() if c not in taken))
        metadata = dict(source=str(CITIES), raw=CITIES.name, source_revision=CITIES_REV,
                        source_sha256=digest(ROOT / CITIES), first_city=first,
                        last_city=first+2*n-1, projection="consecutive_pair_proper_crossings")
        yield "crossings", f"chain-ar-{first}", edges, colors, list(edges[0]), metadata
        first += 2*n


def previous_shapes():
    prior = runpy.run_path(str(HERE.parent / "slack_primal/prepare.py"))
    shapes = prior["previous_shapes"]()
    for folder in ("slack_primal", "coloring_retry"):
        entries = json.loads((HERE.parent / folder / "manifest.json").read_text())
        shapes.update((e["n"], e["edges"]) for e in entries)
    return shapes


def check_odd(meta, adj, ub):
    cycle = [v-1 for v in meta["odd_cycle"]]
    hubs = [v-1 for v in meta["join_clique"]]
    if (len(set(hubs + cycle)) != len(hubs) + len(cycle) or
            len(cycle) < 5 or len(cycle) % 2 != 1 or len(hubs) + 3 != ub or
            any(j not in adj[i] for i, j in combinations(hubs, 2)) or
            any(j not in adj[i] for i in hubs for j in cycle) or
            any((cycle[j] in adj[cycle[i]]) != (j-i in (1, len(cycle)-1))
                for i, j in combinations(range(len(cycle)), 2))):
        raise ValueError("Invalid joined odd cycle")


def create(folder):
    saved = sys.path.copy()
    try:
        writer = runpy.run_path(str(HERE.parent / "forced_bound/prepare.py"))["write_base"]
    finally:
        sys.path[:] = saved
    shapes = previous_shapes()
    entries, groups = [], set()
    folder.mkdir(parents=True, exist_ok=True)
    for group, graph, edges, colors, clique, metadata in (*permuted(), *crossings()):
        n, lb, ub = len(colors), len(clique), max(colors) + 1
        if (n, len(edges)) in shapes or n > 128 or edges != sorted(set(edges)) or not edges:
            raise ValueError(f"Duplicate shape or invalid graph {graph}")
        shapes.add((n, len(edges)))
        adj = [set() for _ in range(n)]
        for i, j in edges:
            if not 0 <= i < j < n:
                raise ValueError(f"Invalid edge {graph}")
            adj[i].add(j)
            adj[j].add(i)
        if (not 2 <= lb <= ub or ub < 3 or len(set(clique)) != lb or
                any(j not in adj[i] for i, j in combinations(clique, 2)) or
                (group in ("line", "planted") and lb != ub)):
            raise ValueError(f"Invalid clique {graph}")
        if "odd_cycle" in metadata:
            check_odd(metadata, adj, ub)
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
            if (set(witness) != set(range(ub)) or rows > 55000 or
                    any(witness[i] == witness[j] for i, j in edges) or (side and witness[0] == 0)):
                raise ValueError(f"Invalid assignment or model size {name}: {rows} rows")
            # Keep the manifest's lower bound tied to the clique certificate.
            # The joined odd cycle, if present, independently proves lb + 1.
            entries.append(dict(
                name=name, file=path.name, family="color", group=group, graph=graph,
                variant=variant, sha256=digest(path), graph_sha256=graph_hash,
                **metadata, **side, n=n, columns=m, variables=size, main_rows=rows,
                cuts=0, edges=len(edges), edge_records=len(edges), lb=lb, forced=lb == m,
                certificate=dict(kind="clique", vertices=[v+1 for v in clique]),
                details=dict(assignment=witness, ub_value=ub, lb_value=lb,
                             edges=len(edges), edge_records=len(edges))))
    if len({e["sha256"] for e in entries}) != 79 or len({e["graph"] for e in entries}) != 36:
        raise ValueError("Incomplete cohort")
    return entries


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", type=Path, default=ROOT / "build/chain-inputs")
    ap.add_argument("--manifest", type=Path, default=HERE / "manifest.json")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()
    data = create(args.models)
    if args.write_manifest:
        with args.manifest.open("x") as out:
            print(json.dumps(data, indent=2), file=out)
    elif data != json.loads(args.manifest.read_text()):
        raise ValueError("Generated inputs differ from frozen manifest")
    print(f"{len(data)} models from 36 distinct graphs in {args.models}")
