"""Independently certify a coloring lower bound using only the common graph.

Run this file directly for two in-memory examples. No solver or benchmark
modules are imported. A witness or an incomplete search is a hard error.
"""
from itertools import combinations
from pathlib import Path
from time import monotonic


def get_edges(e, path):
    """Check each edge in every column, ignoring additional restrictions."""
    n, m = e["n"], e["columns"]
    count = e["edges"] if "edges" in e else e["details"]["edges"]
    size = (n + 1) * m
    edges, isolated = set(), set(range(n))
    with Path(path).open() as f:
        def expect(row):
            if f.readline().strip() != row:
                raise ValueError(f"{path}: expected {row[:100]}")

        num_vars, main, cuts = map(int, f.readline().split())
        if num_vars != size or main != e["main_rows"] or cuts < 0 or m < 1:
            raise ValueError(f"{path}: inconsistent BIP header")
        expect(" ".join(["1"] * size))
        expect(" ".join(["1"] * m + ["0"] * (n * m)))
        for i in range(n):
            terms = " ".join(f"{(i+1)*m+j} 1" for j in range(m))
            expect(f"E 1 {m} {terms}")
        for _ in range(count):
            line = f.readline().strip()
            tokens = line.split()
            if len(tokens) != 9:
                raise ValueError(f"{path}: malformed edge row")
            a, b = int(tokens[3]) // m - 1, int(tokens[5]) // m - 1
            if not 0 <= a < b < n or (a, b) in edges:
                raise ValueError(f"{path}: invalid edge {(a, b)}")
            for j in range(m):
                row = f"L 0 3 {(a+1)*m+j} 1 {(b+1)*m+j} 1 {j} -1"
                if (line if j == 0 else f.readline().strip()) != row:
                    raise ValueError(f"{path}: incomplete edge {(a, b)} in column {j}")
            edges.add((a, b))
            isolated.difference_update((a, b))
        for i in sorted(isolated):
            for j in range(m):
                expect(f"L 0 2 {(i+1)*m+j} 1 {j} -1")
        # Side rows and cuts may restrict the coloring further. Discarding
        # them is safe for a lower bound and preserves color interchangeability.
        extra = main - n - m * (count + len(isolated))
        if extra < 0 or sum(1 for _ in f) != extra + cuts:
            raise ValueError(f"{path}: inconsistent row count")
    return edges


def _exclude(adj, seed, k, name, *, node_limit=3_000_000, seconds=120):
    """Exhaust all k-colorings modulo relabeling, propagating singleton domains."""
    deadline = monotonic() + seconds
    nodes = 0
    order = sorted(range(len(adj)), key=lambda i: -len(adj[i]))

    def visit(domains, used, queue):
        nonlocal nodes
        nodes += 1
        if nodes > node_limit or monotonic() >= deadline:
            raise TimeoutError(f"{name}: incomplete exclusion for k={k} after {nodes} nodes")
        while queue:
            v = queue.pop()
            color = domains[v]
            used |= color
            for w in adj[v]:
                if not domains[w] & color:
                    continue
                domains[w] ^= color
                if not domains[w]:
                    return
                if domains[w].bit_count() == 1:
                    queue.append(w)

        # Minimum remaining domain, breaking ties by static graph degree.
        best, vertex = k + 1, None
        for v in order:
            width = domains[v].bit_count()
            if 1 < width < best:
                best, vertex = width, v
                if width == 2:
                    break
        if vertex is None:
            witness = [mask.bit_length() - 1 for mask in domains]
            raise AssertionError(f"{name}: k={k} is colorable, witness {witness}")

        # All unused colors have identical domains. Keep every previously
        # used choice but only the first unused color, up to a permutation.
        available = domains[vertex]
        unused = available & ~used
        choices = (available & used) | (unused & -unused)
        while choices:
            bit = choices & -choices
            choices ^= bit
            branch = domains.copy()
            branch[vertex] = bit
            visit(branch, used, [vertex])

    # Every coloring assigns distinct colors to a clique. Permute the
    # palette to put them in this fixed order before starting propagation.
    domains = [(1 << k) - 1] * len(adj)
    for i, vertex in enumerate(seed):
        domains[vertex] = 1 << i
    visit(domains, 0, list(seed))


def _check_graph(n, edges, seed, lower, name):
    if (not isinstance(lower, int) or not 2 <= len(seed) <= lower <= n
            or len(set(seed)) != len(seed) or any(not 0 <= v < n for v in seed)
            or any(pair not in edges for pair in combinations(sorted(seed), 2))):
        raise ValueError(f"{name}: invalid zero-based seed clique or lower bound")
    adj = [[] for _ in range(n)]
    for a, b in sorted(edges):
        adj[a].append(b)
        adj[b].append(a)
    excluded = []
    for k in range(len(seed), lower):
        _exclude(adj, seed, k, name)
        excluded.append(k)
    return excluded


def check_bound(e, path, seed, lower):
    """Return the proven excluded k values for a zero-based clique and bound."""
    return _check_graph(e["n"], get_edges(e, path), seed, lower, e.get("name", path))


def self_test():
    cycle = {(0, 1), (1, 2), (2, 3), (3, 4), (0, 4)}
    # Mycielski's construction adds five copies and one common apex.
    mycielski = cycle | {(5 + i, 10) for i in range(5)}
    for a, b in cycle:
        mycielski.update(((a, b + 5), (b, a + 5)))
    for n, edges, label, expected in ((5, cycle, "C5", [2]),
                                      (11, mycielski, "Mycielski(C5)", [2, 3])):
        chi = expected[-1] + 1
        if _check_graph(n, edges, [0, 1], chi, label) != expected:
            raise AssertionError(f"{label}: missing exclusion")
        try:
            _check_graph(n, edges, [0, 1], chi + 1, label)
        except AssertionError as exc:
            if f"k={chi} is colorable" not in str(exc):
                raise
        else:
            raise AssertionError(f"{label}: accepted an invalid bound")
        print(label, "excluded", expected, "and found a coloring with", chi, "colors")


if __name__ == "__main__":
    self_test()
