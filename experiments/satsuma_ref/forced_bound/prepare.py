"""Build the fixed 22-graph holdout from unmodified CMU COLOR .col files."""
import argparse
import itertools
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "holdout"))
import models


GRAPHS = (
    *(f"mulsol.i.{i}" for i in range(1, 6)),
    *(f"zeroin.i.{i}" for i in range(1, 4)),
    "games120",
    *(f"miles{d}" for d in (250, 500, 750, 1000, 1500)),
    "queen8_12",
    *(f"queen{i}_{i}" for i in range(11, 17)),
    "myciel7",
)


def read_graph(path):
    """Validate DIMACS record counts before collapsing repeated edge pairs."""
    n = declared = None
    records = 0
    edges = set()
    for lineno, line in enumerate(path.read_text(encoding="latin1").splitlines(), 1):
        fields = line.split()
        if not fields or fields[0] == "c":
            continue
        if n is None and len(fields) == 4 and fields[:2] == ["p", "edge"]:
            n, declared = map(int, fields[2:])
            if n <= 0 or declared < 0:
                raise ValueError(f"{path}:{lineno}: invalid graph dimensions")
            continue
        if n is None or fields[0] != "e" or len(fields) != 3:
            raise ValueError(f"{path}:{lineno}: unexpected record {line!r}")
        i, j = sorted(int(x) - 1 for x in fields[1:])
        if not 0 <= i < j < n:
            raise ValueError(f"{path}:{lineno}: loop or out-of-range edge {line!r}")
        records += 1
        edges.add((i, j))
    if records != declared:
        raise ValueError(f"{path}: {records} edge records, expected {declared}")
    adj = [set() for _ in range(n)]
    for i, j in edges:
        adj[i].add(j)
        adj[j].add(i)
    return adj, sorted(edges), records


def certificate(adj, groups):
    """Return a checkable lower bound with 1-based DIMACS vertex numbers."""
    cliques = [q for q, k in groups if k == 1]
    if cliques:
        vertices = max(cliques, key=len)
        if any(j not in adj[i] for i, j in itertools.combinations(vertices, 2)):
            raise ValueError("Invalid clique")
        bound, kind = len(vertices), "clique"
    elif groups:
        # The previous generator stores sets. A shortest odd cycle is chordless
        # and therefore has a recoverable cyclic order in the induced graph.
        q = min((q for q, _ in groups), key=len)
        remaining = set(q[1:])
        vertices = [q[0]]
        while remaining:
            v = min(remaining & adj[vertices[-1]], default=None)
            if v is None:
                raise ValueError("Disconnected cycle")
            vertices.append(v)
            remaining.remove(v)
        if len(vertices) % 2 == 0 or vertices[0] not in adj[vertices[-1]]:
            raise ValueError("Invalid odd cycle")
        bound, kind = 3, "odd_cycle"
    else:
        raise ValueError("Expected a clique or odd cycle in this cohort")
    return bound, dict(kind=kind, vertices=[i + 1 for i in vertices])


def write_base(path, adj, edges, m):
    """Stream holdout/models.py's base rows in their original order, no extras."""
    n = len(adj)
    size = (n + 1) * m
    rows = n + m * (len(edges) + sum(not nbrs for nbrs in adj))
    with path.open("w", encoding="ascii", newline="\n") as out:
        print(size, rows, 0, file=out)
        print(*([1] * size), file=out)
        print(*([1] * m + [0] * (n * m)), file=out)
        for i in range(n):
            terms = " ".join(f"{(i + 1) * m + j} 1" for j in range(m))
            out.write(f"E 1 {m} {terms}\n")
        for i, k in edges:
            for j in range(m):
                out.write(f"L 0 3 {(i + 1)*m + j} 1 {(k + 1)*m + j} 1 {j} -1\n")
        for i, nbrs in enumerate(adj):
            if not nbrs:
                for j in range(m):
                    out.write(f"L 0 2 {(i + 1)*m + j} 1 {j} -1\n")
    return size, rows


def create(raw, folder):
    raw, folder = Path(raw), Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    for name in GRAPHS:
        source = raw / (name + ".col")
        adj, edges, records = read_graph(source)
        assignment = models.color_ub(adj)
        m = 1 + max(assignment)
        if any(assignment[i] == assignment[k] for i, k in edges):
            raise ValueError(f"{name}: invalid DSATUR witness")
        groups = models.color_cuts(adj)
        lb, cert = certificate(adj, groups)
        if lb > m:
            raise ValueError(f"{name}: conflicting certificates")
        dest = folder / (name + ".bip")
        size, rows = write_base(dest, adj, edges, m)
        details = dict(assignment=assignment, ub_value=m, lb_value=lb,
                       edges=len(edges), edge_records=records,
                       cliques=sum(k == 1 for _, k in groups),
                       odd_cycles=sum(k > 1 for _, k in groups))
        entries.append(dict(name=name, file=dest.name, family="color",
                            sha256=models.digest(dest), raw=source.name,
                            source=models.COLOR + source.name,
                            source_sha256=models.digest(source), n=len(adj),
                            columns=m, variables=size, main_rows=rows, cuts=0,
                            edges=len(edges), edge_records=records, lb=lb,
                            forced=lb == m, certificate=cert, details=details))
    if len({e["sha256"] for e in entries}) != len(GRAPHS):
        raise ValueError("Duplicate model in holdout")
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    entries = create(args.raw, args.models)
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
