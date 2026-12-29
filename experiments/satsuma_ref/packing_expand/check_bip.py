"""Verify integer bounds from the input BIP without using the native solver.

The earlier offline checker supplies the exact arithmetic for capacity
thresholds, machine load exclusions and 0/1 column pricing. Here all rows
are decoded independently of the generator and its heuristic witness.
"""
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from packing_assignment.certificate import _bins, _ceil, _knapsack, _makespan


def _read(e, path):
    family, n, m = e["family"], e["n"], e["columns"]
    variant = e["variant"]
    assert variant in ("base", "reverse", "order", "side", "slack")
    assert variant != "order" or family == "packing"
    assert variant != "slack" or family in ("packing", "gap")
    offset = {"packing": m, "load": 1, "gap": 0}[family]
    stop = offset + n*m
    size = stop + (m if variant == "slack" else 0)
    sign = -1 if variant == "reverse" else 1
    with Path(path).open() as stream:
        variables, rows, cuts = map(int, next(stream).split())
        assert variables == size == e["variables"] and rows == e["main_rows"]
        assert cuts == e["cuts"] == 0
        ub = list(map(int, next(stream).split()))
        cost = list(map(int, next(stream).split()))
        assert len(ub) == len(cost) == size and min(ub) > 0
        start = int(family == "load")
        assert ub[start:stop] == [1] * (stop - start)
        assert not any(cost[stop:])
        if family != "gap":
            assert cost[:stop] == [1] * offset + [0] * (stop - offset)

        def row(expected):
            tag, rhs, count, *items = next(stream).split()
            terms = dict(zip(map(int, items[::2]), map(int, items[1::2])))
            assert tag == expected and len(items) == 2 * len(terms) == 2 * int(count)
            return int(rhs), terms

        for i in range(n):
            assert row("E") == (sign, {offset + i*m + j: sign for j in range(m)})
        columns = []
        for j in range(m):
            rhs, terms = row({"reverse": "G", "slack": "E"}.get(variant, "L"))
            rhs *= sign
            terms = {x: sign * v for x, v in terms.items()}
            if family == "packing":
                assert rhs == 0
                capacity = -terms.pop(j)
            elif family == "load":
                assert rhs == 0 and terms.pop(0) == -1
                capacity = ub[0]
            else:
                capacity = rhs
            if variant == "slack":
                # Eliminating an unpriced nonnegative slack relaxes to <=.
                assert terms.pop(stop+j) == 1 and ub[stop+j] == capacity
            cells = range(offset+j, stop, m)
            assert set(terms) == set(cells) and min(terms.values()) > 0 and capacity > 0
            columns.append((tuple(cost[x] for x in cells),
                            tuple(terms[x] for x in cells), capacity))

        # Positive integral weights imply these links. Check all extra rows
        # before claiming that a column swap preserves the suffix problem.
        extras = rows - n - m
        forbidden = [None] * m
        if variant == "side":
            extras -= 1
        elif variant == "order":
            extras -= m - 1
        assert extras == 0 or (family == "packing" and extras == n*m)
        if extras:
            for i in range(n):
                for j in range(m):
                    assert row("L") == (0, {j: -1, offset+i*m+j: 1})
        if variant == "order":
            # The chain constrains open bins to a prefix. It does not
            # distinguish assignments within the same open prefix.
            for j in range(m-1):
                assert row("G") == (0, {j: 1, j+1: -1})
        elif variant == "side":
            rhs, terms = row("L")
            assert rhs == 0 and len(terms) == 1
            x, value = next(iter(terms.items()))
            assert offset <= x < stop and value == 1
            i, j = divmod(x - offset, m)
            forbidden[j] = i
        assert next(stream, None) is None
    if family in ("packing", "load"):
        assert len(set(columns)) == 1
    # Retain the mask when testing column equivalence.
    groups = sum(k >= 2 for k in Counter(zip(columns, forbidden)).values())
    return columns, groups, forbidden


def _matching_penalties(columns, price):
    penalties = []
    available = 0
    for costs, weights, capacity in columns:
        assert len(set(weights)) == 1
        slots = capacity // weights[0]
        available += slots
        gains = sorted((p - c for p, c in zip(price, costs) if p > c), reverse=True)
        penalties.append(sum(gains[:slots]))
    assert available >= len(price)
    return penalties


def verify_certificate(e, path, r):
    """Return recomputed certificate data, or {} for an unrecognized input."""
    if not __debug__:
        raise RuntimeError("Run the certificate checker with assertions enabled")
    if not r["pa_kind"]:
        assert not (r["pa_early"] or r["pa_sym"] or r["pa_match"] or r["pa_price"])
        return {}
    family, n, m = e["family"], e["n"], e["columns"]
    assert r["pa_kind"] == {"packing": 1, "load": 2, "gap": 3}[family]
    columns, groups, forbidden = _read(e, path)
    assert r["pa_group"] == groups and (not r["pa_sym"] or groups > 0)
    price = r["pa_price"]
    assert isinstance(price, list) and all(type(a) is int for a in price)
    assert len(price) == (n if family == "gap" and r["pa_bounds"] else 0)
    assert not r["pa_match"] or price
    penalties = []
    if family == "gap":
        # A forbidden edge cannot set the row minimum or earn any discount.
        # Use a cost strictly above every actual price and assignment cost.
        ceiling = 1 + max([max(c) for c, _, _ in columns] + price)
        columns = [(tuple(ceiling if i == banned else x for i, x in enumerate(c)), w, cap)
                   for (c, w, cap), banned in zip(columns, forbidden)]
        basic = sum(min(row) for row in zip(*(c for c, _, _ in columns)))
        strong = basic
        if price:
            # Any integer prices, including row minima when pricing was
            # skipped, yield a bound via the exact per-column discounts.
            penalties = (_matching_penalties(columns, price) if r["pa_match"] else
                         [_knapsack(column, price) for column in columns])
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
        e["name"], (basic, strong), (r["pa_basic"], r["pa_strong"], r["pa_bound"]))
    if r["pa_early"]:
        assert r["status"] == "OPTIMAL" and r["objective"] == r["bound"] == strong
    if r.get("objective") is not None:
        assert r["objective"] >= strong
    return dict(basic=basic, strong=strong, groups=groups, penalties=penalties)
