"""Fixed formulations for the external, previously unused test set."""
from collections import deque
import hashlib
import itertools
import json
from pathlib import Path

import packing

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAW = HERE / "raw"
GRAPHS = (["myciel4", "myciel5", "myciel6"] + [f"queen{i}_{i}" for i in range(5, 11)]
          + ["anna", "david", "huck", "jean"])
CONTROLS = ["examples/flatzinc/" + f + ".fzn" for f in (
    "coloring_ip", "lichtenstein_coloring", "assignment5", "assignment6",
    "bin_packing_me", "bin_packing2")] + [
        "datasets/selected-cp-sat/fzn/team-assignment-data2_6_15.fzn",
        "datasets/selected-cp-sat/fzn/team-assignment-data3_5_31.fzn",
        "datasets/selected-cp-sat/mps/fhnw-binpack4-48.mps",
        "../benchmark/assign1-5-8.mps"]
COLOR = "https://mat.tepper.cmu.edu/COLOR/instances/"
ORLIB = "https://people.brunel.ac.uk/~mastjjb/jeb/orlib/files/"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def color_ub(adj):
    # DSATUR, deterministic tie-breaking. The witness is not a solver hint.
    assignment = [-1] * len(adj)
    forbidden = [set() for _ in adj]
    for _ in adj:
        i = max((i for i, c in enumerate(assignment) if c == -1),
                key=lambda i: (len(forbidden[i]), len(adj[i]), -i))
        c = next(c for c in itertools.count() if c not in forbidden[i])
        assignment[i] = c
        for j in adj[i]:
            forbidden[j].add(c)
    return assignment


def color_cuts(adj):
    # One greedy clique per starting vertex. In triangle-free graphs also
    # extract simple odd cycles from BFS trees, at most one per root.
    cuts = set()
    for start in range(len(adj)):
        clique = [start]
        candidates = set(adj[start])
        while candidates:
            i = max(candidates, key=lambda v: (len(candidates & adj[v]), len(adj[v]), -v))
            clique.append(i)
            candidates.intersection_update(adj[i])
        if len(clique) >= 3:
            cuts.add((tuple(sorted(clique)), 1))
    if cuts:
        return sorted(cuts)
    for root in range(len(adj)):
        path = {root: [root]}
        queue = deque([root])
        found = False
        while queue and not found:
            i = queue.popleft()
            for j in sorted(adj[i]):
                if j not in path:
                    path[j] = path[i] + [j]
                    queue.append(j)
                elif len(path[i]) == len(path[j]):
                    a, b = path[i], path[j]
                    k = next(u for u in range(len(a)) if a[u] != b[u])
                    cycle = a[k - 1:] + b[k:][::-1]
                    assert len(set(cycle)) == len(cycle) and len(cycle) % 2 == 1
                    assert all(y in adj[x] for x, y in zip(cycle, cycle[1:] + cycle[:1]))
                    cuts.add((tuple(sorted(cycle)), len(cycle) // 2))
                    found = True
                    break
    return sorted(cuts)


def graph(name):
    filename = name + ".col"
    edges = set()
    count = 0
    for line in (RAW / filename).read_text(encoding="latin1").splitlines():
        fields = line.split()
        if not fields or fields[0] == "c":
            continue
        if fields[0] == "p":
            n, declared = map(int, fields[2:4])
        else:
            assert fields[0] == "e", line
            i, k = sorted(int(x) - 1 for x in fields[1:3])
            assert 0 <= i < k < n
            edges.add((i, k))
            count += 1
    assert count == declared
    adj = [set() for i in range(n)]
    for i, k in sorted(edges):
        adj[i].add(k)
        adj[k].add(i)
    assignment = color_ub(adj)
    m = 1 + max(assignment)
    ub = [1] * ((n + 1) * m)
    cost = [1] * m + [0] * (n * m)
    # y[j] precedes x[i,j]. The base already uses the edge activation inequality.
    def x(i, j):
        return (i + 1) * m + j
    rows = [("E", 1, [(x(i, j), 1) for j in range(m)]) for i in range(n)]
    rows.extend(("L", 0, [(x(i, j), 1), (x(k, j), 1), (j, -1)])
                for i, k in sorted(edges) for j in range(m))
    rows.extend(("L", 0, [(x(i, j), 1), (j, -1)])
                for i in range(n) if not adj[i] for j in range(m))
    cuts = color_cuts(adj)
    lower = max([(len(q) + k - 1) // k for q, k in cuts] + [2 if edges else 1])
    extra = [("L", 0, [(x(i, j), 1) for i in q] + [(j, -k)])
             for q, k in cuts for j in range(m)]
    extra.append(("G", lower, [(j, 1) for j in range(m)]))
    details = dict(assignment=assignment, ub_value=m, lb_value=lower, edges=len(edges),
                   edge_records=declared, cliques=sum(k == 1 for q, k in cuts),
                   odd_cycles=sum(k > 1 for q, k in cuts))
    return name, "color", filename, n, m, ub, cost, rows, extra, details


def covers(weights, cap):
    # Every subset exceeding a particular agent's budget excludes selecting
    # all its members. Only these local exclusions are added, never a cost bound.
    result = set()
    for i in range(len(weights)):
        cover = []
        total = 0
        for j in [i] + sorted((j for j in range(len(weights)) if j != i),
                              key=lambda j: -weights[j]):
            total += weights[j]
            cover.append(j)
            if total > cap:
                break
        if total <= cap:
            continue
        for j in sorted(cover, key=weights.__getitem__):
            if total - weights[j] > cap:
                total -= weights[j]
                cover.remove(j)
        assert sum(weights[k] for k in cover) > cap
        result.add(tuple(sorted(cover)))
    return sorted(result)


def gap_cases():
    for group in (1, 5, 9):
        filename = f"gap{group}.txt"
        it = iter(map(int, (RAW / filename).read_text().split()))
        assert next(it) == 5
        for pos in range(1, 3):
            m, n = next(it), next(it)
            profit = [[next(it) for _ in range(n)] for _ in range(m)]
            w = [[next(it) for _ in range(n)] for _ in range(m)]
            cap = [next(it) for _ in range(m)]
            assert all(min(v) > 0 for v in w)
            ub = [1] * (m * n)
            cost = [-profit[j][i] for i in range(n) for j in range(m)]
            rows = [("E", 1, [(i*m+j, 1) for j in range(m)]) for i in range(n)]
            rows.extend(("L", cap[j], [(i*m+j, w[j][i]) for i in range(n)]) for j in range(m))
            extra = [("L", len(q)-1, [(i*m+j, 1) for i in q])
                     for j in range(m) for q in covers(w[j], cap[j])]
            yield (f"gap{group}_{pos}", "gap", filename, n, m, ub, cost, rows, extra,
                   dict(source_order=pos, minimize_negative_profit=True))


def check_vector(ub, cost, rows, values):
    assert len(values) == len(ub) == len(cost)
    assert all(0 <= v <= limit and type(v) is int for v, limit in zip(values, ub))
    for op, rhs, lhs in rows:
        s = sum(values[i] * a for i, a in lhs)
        assert (s == rhs if op == "E" else s <= rhs if op == "L" else s >= rhs)
    return sum(v*c for v, c in zip(values, cost))


def create(folder):
    folder.mkdir(exist_ok=True, parents=True)
    entries = []
    # Reuse only the eligible *fingerprints* from the previous experiments.
    previous = [json.loads(line) for line in
                (HERE.parent / "results/structural/screen/results.jsonl").read_text().splitlines()]
    seen = {r["sha256"] for r in previous}
    seen_names = {Path(r["file"]).stem for r in previous}
    cases = itertools.chain(map(graph, GRAPHS), packing.cases(), gap_cases())
    for name, family, filename, n, m, ub, cost, rows, extra, details in cases:
        if family != "gap":
            values = [0] * len(ub)
            start = 1 if family == "load" else m
            if family == "load":
                values[0] = details["ub_value"]
            for i, j in enumerate(details["assignment"]):
                values[start+i*m+j] = 1
                if family != "load":
                    values[j] = 1
            assert check_vector(ub, cost, rows + extra, values) == details["ub_value"]
        path = folder / (name + ".bip")
        with path.open("w") as f:
            print(len(ub), len(rows), len(extra), file=f)
            print(*ub, file=f)
            print(*cost, file=f)
            for op, rhs, lhs in rows + extra:
                assert len({i for i, _ in lhs}) == len(lhs) and lhs
                print(op, rhs, len(lhs), *(v for term in lhs for v in term), file=f)
        entries.append(dict(name=name, family=family, file=path.name, sha256=digest(path),
                            raw=filename, source=(COLOR if family == "color" else ORLIB) + filename,
                            source_sha256=digest(RAW / filename), n=n, columns=m, variables=len(ub),
                            main_rows=len(rows), cuts=len(extra), details=details))
    for name in CONTROLS:
        path = ROOT / name
        entries.append(dict(name=path.stem, family="native", file=name, sha256=digest(path)))
    assert len({e["sha256"] for e in entries}) == len(entries) == 43
    assert not seen.intersection(e["sha256"] for e in entries)
    assert not seen_names.intersection(e["name"] for e in entries)
    return entries


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    entries = create(args.folder)
    manifest = HERE / "manifest.json"
    text = json.dumps(entries, indent=2) + "\n"
    if manifest.exists() and manifest.read_text() != text:
        raise ValueError("Pinned input or formulation changed")
    if not manifest.exists():
        manifest.write_text(text)
    print(len(entries), "models, all distinct from CP-SAT2027")
