"""Reconstruct BIP column permutations and integer lower bounds offline.

Use the base constraints in the input file, never the manifest's witness,
published optimum, generated cuts, or CP-SAT's own objective bound.
"""
from bisect import bisect_right
from collections import Counter
from pathlib import Path


def _read(e, path):
    family, n, m = e["family"], e["n"], e["columns"]
    offset = {"packing": m, "load": 1, "gap": 0}[family]
    size = offset + n * m
    with Path(path).open() as stream:
        variables, rows, cuts = map(int, next(stream).split())
        assert variables == size and rows >= n + m and cuts >= 0
        assert rows == e["main_rows"] and cuts == e.get("cuts", cuts)
        ub = list(map(int, next(stream).split()))
        cost = list(map(int, next(stream).split()))
        assert len(ub) == len(cost) == size
        boolean_start = int(family == "load")
        assert ub[boolean_start:] == [1] * (size - boolean_start)
        if family != "gap":
            assert ub[0] > 0 and cost == [1] * offset + [0] * (size - offset)

        def row(op):
            tag, rhs, count, *items = next(stream).split()
            terms = dict(zip(map(int, items[::2]), map(int, items[1::2])))
            assert tag == op and len(items) == 2 * len(terms) == 2 * int(count)
            return int(rhs), terms

        for i in range(n):
            assert row("E") == (1, {offset + i*m + j: 1 for j in range(m)})
        columns = []
        for j in range(m):
            rhs, terms = row("L")
            if family == "packing":
                assert rhs == 0
                capacity = -terms.pop(j)
            elif family == "load":
                assert rhs == 0 and terms.pop(0) == -1
                capacity = ub[0]
            else:
                capacity = rhs
            cells = range(offset + j, size, m)
            assert set(terms) == set(cells) and min(terms.values()) > 0 and capacity > 0
            columns.append((tuple(cost[x] for x in cells),
                            tuple(terms[x] for x in cells), capacity))
        for _ in range(rows - n - m):
            # Redundant links x[i,j] <= y[j] follow from positive weights.
            # An arbitrary side constraint could invalidate an exchange.
            rhs, terms = row("L")
            assert family == "packing" and rhs == 0 and len(terms) == 2
            j, x = sorted(terms)
            assert m <= x < size and j == x % m and terms == {j: -1, x: 1}
        assert sum(1 for _ in stream) == cuts
    if family in ("packing", "load"):
        assert len(set(columns)) == 1
    return columns


def _ceil(a, b):
    return -(-a // b)


def _bins(weights, capacity):
    """Threshold weights and limits on the count of large items per bin."""
    best = _ceil(sum(weights), capacity)
    # The transformed sum can only *increase* when an item first becomes
    # incompatible with every other retained item of weight >= t.
    for t in {capacity + 1 - w for w in weights}:
        if 1 <= t <= capacity // 2:
            total = sum(w if w <= capacity - t else capacity
                        for w in weights if w >= t)
            best = max(best, _ceil(total, capacity))
    ordered = sorted(weights)
    for k in range(1, min(len(weights), 16) + 1):
        count = len(ordered) - bisect_right(ordered, capacity // (k + 1))
        best = max(best, _ceil(count, k))
    return best


def _makespan(weights, m, basic):
    desc = sorted(weights, reverse=True)
    lower = basic
    # Among the first h*m+1 jobs at least h+1 share a machine.
    for end in range(m + 1, len(desc) + 1, m):
        h = (end - 1) // m
        lower = max(lower, sum(desc[end - h - 1:end]))
    upper = sum(weights)
    while lower < upper:
        t = (lower + upper) // 2
        if _bins(weights, t) > m:
            # Infeasibility at t excludes all smaller makespans. Passing
            # this test only shortens the probe interval, never proves a fit.
            lower = t + 1
        else:
            upper = t
    return lower


def _knapsack(column, price):
    """Exact 0/1 pricing, using a fresh row for each accepted item."""
    costs, weights, capacity = column
    capacity = min(capacity, sum(weights))
    previous = [0] * (capacity + 1)
    for a, cost, w in zip(price, costs, weights):
        if a <= cost or w > capacity:
            continue
        previous = previous[:w] + [max(x, y + a - cost)
                                   for x, y in zip(previous[w:], previous)]
    return previous[-1]


def verify_certificate(e, path, r):
    """Return recomputed certificate data, or {} for an unrecognized input."""
    if not __debug__:
        raise RuntimeError("Run the certificate checker with assertions enabled")
    if not r["pa_kind"]:
        assert not (r["pa_early"] or r["pa_sym"] or r["pa_match"] or r["pa_price"])
        return {}
    family, n, m = e["family"], e["n"], e["columns"]
    assert r["pa_kind"] == {"packing": 1, "load": 2, "gap": 3}[family]
    columns = _read(e, path)
    groups = sum(count >= 2 for count in Counter(columns).values())
    assert r["pa_group"] == groups and (not r["pa_sym"] or groups > 0)
    price = r["pa_price"]
    assert isinstance(price, list) and all(type(a) is int for a in price)
    assert len(price) == (n if family == "gap" and r["pa_bounds"] else 0)
    if r["pa_match"]:
        assert price and n <= m
        assert all(cap == 1 and set(w) == {1} for _, w, cap in columns)
    penalties = []
    if family == "gap":
        basic = sum(min(row) for row in zip(*(c for c, _, _ in columns)))
        strong = basic
        if price:
            # Each chosen column consumes at most its independently
            # recomputed maximum discount. Every job is used exactly once.
            penalties = [_knapsack(column, price) for column in columns]
            strong = max(basic, sum(price) - sum(penalties))
    else:
        _, weights, capacity = columns[0]
        if family == "packing":
            basic = _ceil(sum(weights), capacity)
            strong = _bins(weights, capacity) if r["pa_bounds"] else basic
        else:
            basic = max(max(weights), _ceil(sum(weights), m))
            strong = _makespan(weights, m, basic) if r["pa_bounds"] else basic
    assert r["pa_basic"] == basic and r["pa_strong"] == r["pa_bound"] == strong, (
        e.get("name", path), (basic, strong), (r["pa_basic"], r["pa_strong"], r["pa_bound"]))
    if r["pa_early"]:
        assert r["status"] == "OPTIMAL" and r["objective"] == r["bound"] == strong
    if r.get("objective") is not None:
        assert r["objective"] >= strong
    return dict(basic=basic, strong=strong, groups=groups, penalties=penalties)
