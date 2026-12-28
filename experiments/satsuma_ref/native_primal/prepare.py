"""Rebuild the native primal blind set locally. No solver or hints are used.

PSPLIB and bus inputs are projections onto conflict graphs, not full schedules.
For each perfect graph the clique and coloring prove the palette size before
adding a second model with one spare column. General graphs use first-fit in
file order only. Certificates stay in the manifest, never in the BIP files.
"""

import argparse
import ast
import hashlib
import itertools
import json
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCIP = Path.home() / "Desktop/HybirdSolver/third_party/scip"
SCIP_REV = "0c80fdd8e91d7d9f23c0c7a55b68884209d5f27c"
BUS_REV = "2d3079bd336bf4b767842dce7431b8aa1240e799"
BUS = Path("examples/python/bus_driver_scheduling_sat.py")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def project(path, n):
    """Delete dummy jobs. Comparable pairs conflict, longest paths give colors."""
    section = path.read_text().split("PRECEDENCE RELATIONS:")[1].split("***")[0]
    rows = section.strip().splitlines()[1:]
    if len(rows) != n + 2:
        raise ValueError(f"{path}: unexpected job count")
    reachable = [set() for _ in range(n)]
    chains = [[] for _ in range(n)]
    for pos in reversed(range(n + 2)):
        job, modes, count, *successors = map(int, rows[pos].split())
        if (job != pos + 1 or modes != 1 or count != len(set(successors))
                or count != len(successors) or any(
                    not job < k <= n + 2 for k in successors)):
            raise ValueError(f"{path}: invalid precedence row {rows[pos]!r}")
        if job in (1, n + 2):
            continue
        i = job - 2
        children = [k - 2 for k in successors if k != n + 2]
        reachable[i] = set(children).union(*(reachable[k] for k in children))
        chains[i] = [i] + max((chains[k] for k in children), key=len, default=[])
    edges = sorted((i, j) for i in range(n) for j in reachable[i])
    return edges, max(chains, key=len), [len(chain) - 1 for chain in chains]


def bus_blocks(path):
    """Partition the single large sample by source index, using half-open shifts."""
    tree = ast.parse(path.read_text(encoding="utf8"))
    shifts, = [ast.literal_eval(stmt.value) for stmt in tree.body
               if isinstance(stmt, ast.Assign) and any(
                   isinstance(t, ast.Name) and t.id == "SAMPLE_SHIFTS_LARGE"
                   for t in stmt.targets)]
    if len(shifts) != 1356 or any(r[0] != i or r[3] >= r[4] or r[4] - r[3] != r[5]
                                 for i, r in enumerate(shifts)):
        raise ValueError(f"{path}: inconsistent shifts")
    for start in range(0, len(shifts), 128):
        block = shifts[start:start + 128]
        intervals = [(r[3], r[4]) for r in block]
        starts = [a for a, _ in intervals]
        if starts != sorted(starts):
            raise ValueError(f"{path}: expected nondecreasing shift starts")
        edges = [(i, j) for i, j in itertools.combinations(range(len(block)), 2)
                 if starts[j] < intervals[i][1]]
        clique = max(([i for i, (a, b) in enumerate(intervals) if a <= t < b]
                      for t in starts), key=len)
        yield start, len(block), edges, clique


def mann_edges(path):
    """Recover the graph from Zimpl's one pairwise exclusion per nonedge."""
    lp = path.read_text()
    variables = [int(v) for v in re.findall(r"x#(\d+)", lp.split("General")[1])]
    section = lp.split("Subject to")[1].split("Bounds")[0]
    nonedges = {(int(u) - 1, int(v) - 1)
                for u, v in re.findall(r"\+ x#(\d+) \+ x#(\d+) <= 1", section)}
    pairs = set(itertools.combinations(range(45), 2))
    if (variables != list(range(1, 46)) or len(nonedges) != 72
            or section.count("connected_") != 72 or not nonedges <= pairs):
        raise ValueError(f"{path}: invalid MANN_a9 complement")
    return sorted(pairs - nonedges)


def first_fit(adj):
    colors = []
    for i, neighbors in enumerate(adj):
        used = {colors[j] for j in neighbors if j < i}
        colors.append(next(c for c in itertools.count() if c not in used))
    return colors


def create(scip, folder):
    # Load by filename to avoid importing this script as "prepare". Restore the
    # search path modified by the previous cohort's standalone script.
    old_path = sys.path.copy()
    try:
        base = runpy.run_path(str(HERE.parent / "forced_bound/prepare.py"))
    finally:
        sys.path[:] = old_path
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    graphs = set()

    def add(group, graph, source, n, edges, clique=None, colors=None,
            with_side=False, **extra):
        if tuple(edges) in graphs:
            raise ValueError(f"{graph}: duplicate input graph")
        graphs.add(tuple(edges))
        adj = [set() for _ in range(n)]
        for u, v in edges:
            adj[u].add(v)
            adj[v].add(u)
        if colors is None:
            colors = first_fit(adj)
        if clique is None:
            clique = []
            for i in range(n):
                if all(v in adj[i] for v in clique):
                    clique.append(i)
        lb, ub = len(clique), max(colors) + 1
        if (len(colors) != n or min(colors) < 0 or lb > ub
                or any(colors[i] == colors[j] for i, j in edges)
                or any(j not in adj[i] for i, j in itertools.combinations(clique, 2))
                or (group != "dimacs" and lb != ub)):
            raise ValueError(f"{graph}: invalid certificates")
        root, rev = (ROOT, BUS_REV) if group == "bus" else (scip, SCIP_REV)
        variants = [("general", ub)] if group == "dimacs" else [
            ("tight", ub), ("plus1", ub + 1)]
        if with_side:
            variants.append(("side", ub))
        for variant, m in variants:
            name = f"{graph}-{variant}"
            dest = folder / (name + ".bip")
            size, rows = base["write_base"](dest, adj, edges, m)
            assignment = colors
            metadata = extra
            if variant == "side":
                # x[0,0] follows the m activation variables. This is a base
                # constraint, not a cut. Keep a feasible witness under relabeling.
                rows += 1
                body = dest.read_bytes().split(b"\n", 1)[1]
                dest.write_bytes(f"{size} {rows} 0\n".encode() + body
                                 + f"L 0 1 {m} 1\n".encode())
                if colors[0] == 0:
                    assignment = [1 - c if c in (0, 1) else c for c in colors]
                if assignment[0] == 0 or max(assignment) >= m:
                    raise ValueError(f"{name}: invalid side-condition witness")
                metadata = dict(extra, side="x[0,0] <= 0")
            entries.append(dict(
                name=name, file=dest.name, family="color", group=group,
                graph=graph, variant=variant, sha256=digest(dest),
                raw=source.name, source=str(source.relative_to(root)),
                source_revision=rev, source_sha256=digest(source), **metadata,
                n=n, columns=m, variables=size, main_rows=rows, cuts=0,
                edges=len(edges), edge_records=len(edges), lb=lb, forced=lb == m,
                certificate=dict(kind="clique", vertices=[i + 1 for i in clique]),
                details=dict(assignment=assignment, ub_value=ub, lb_value=lb,
                             edges=len(edges), edge_records=len(edges))))

    for n in (30, 60, 90, 120):
        for i in range(1, 11):
            source = scip / f"applications/Scheduler/data/j{n}1_{i}.sm"
            add("psplib", source.stem, source, n, *project(source, n), with_side=i <= 3)
    for start, n, edges, clique in bus_blocks(ROOT / BUS):
        add("bus", f"bus-{start:04d}", ROOT / BUS, n, edges, clique,
            shift_start=start, shift_stop=start + n)
    source = scip / "applications/Coloring/data/1-FullIns_3.col"
    adj, edges, records = base["read_graph"](source)
    if (len(adj), len(edges), records) != (30, 100, 100):
        raise ValueError(f"{source}: unexpected dimensions")
    add("dimacs", source.stem, source, len(adj), edges)
    source = scip / "check/instances/MIP/MANN_a9.clq.lp"
    add("dimacs", "MANN_a9", source, 45, mann_edges(source))
    if len(graphs) != 53 or len({e["sha256"] for e in entries}) != 116:
        raise ValueError("Incomplete or duplicated cohort")
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scip", type=Path, default=SCIP)
    parser.add_argument("--models", type=Path, default=ROOT / "build/native-primal-inputs")
    parser.add_argument("--manifest", type=Path, default=HERE / "manifest.json")
    parser.add_argument("--write-manifest", action="store_true",
                        help="Create a new manifest instead of checking the frozen one")
    args = parser.parse_args()
    entries = create(args.scip, args.models)
    if args.write_manifest:
        with args.manifest.open("x", encoding="utf8") as f:
            f.write(json.dumps(entries, indent=2) + "\n")
    elif entries != json.loads(args.manifest.read_text(encoding="utf8")):
        raise ValueError("Source, certificate or BIP differs from frozen manifest")
    print(f"{len(entries)} models from 53 graphs in {args.models}")


if __name__ == "__main__":
    main()
