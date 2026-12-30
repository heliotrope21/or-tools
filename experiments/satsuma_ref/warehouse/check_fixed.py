"""Replay Warehouse lower bounds from the five pinned FlatZinc inputs.

Only the original cost, cardinality and activation rows are used. Dropping
set membership, disjointness and ordering constraints is a relaxation.
"""
from pathlib import Path
import re


def _cover(demand, capacities, fees):
    """Minimum opening cost using each facility at most once."""
    inf = 1 + sum(fees)
    previous = [0] + [inf] * demand
    for cap, fee in zip(capacities, fees, strict=True):
        # Read a separate preceding DP layer, including when fee is zero.
        previous = [min(v, fee + previous[max(0, t - cap)])
                    for t, v in enumerate(previous)]
    assert previous[-1] < inf
    return previous[-1]


def _data(path):
    text = Path(path).read_text()
    assert re.search(r"^solve .* minimize objective;$", text, re.M)
    domain = {v: (int(lo), int(hi)) for lo, hi, v in re.findall(
        r"^var (-?\d+)\.\.(-?\d+): (\w+)", text, re.M)}
    arrays = {}
    for size, kind, key, values in re.findall(
            r"^array \[1\.\.(\d+)\] of (int|var int|var bool): (\w+)[^=\n]*"
            r"= \[([\w,-]+)\];$", text, re.M):
        assert key not in arrays
        fields = values.split(",")
        assert len(fields) == int(size)
        arrays[key] = list(map(int, fields)) if kind == "int" else fields

    def rows(pattern):
        return re.findall(r"^constraint " + pattern + r"\)(?::: [^;\n]+)?;$", text, re.M)

    # closed=false still covers every item: the index domain is exactly 1..m.
    (values,) = rows(r"ortools_global_cardinality\(token_facility,(\w+),open_facility,false")
    items, counts = arrays["token_facility"], arrays["open_facility"]
    n, m = len(items), len(counts)
    assert n == len(set(items)) and m == len(set(counts))
    assert arrays[values] == list(range(1, m + 1))
    assert all(domain[x] == (1, m) for x in items)
    elements = rows(r"ortools_array_int_element\((\w+),1\.\.(\d+),(\w+),(\w+)")
    assert len(elements) == n and [x for x, _, _, _ in elements] == items
    costs, targets = [], []
    for _, size, key, target in elements:
        row = arrays[key]
        assert int(size) == len(row) == m and domain[target][0] == min(row)
        costs.append(row)
        targets.append(target)
    assert len(set(targets)) == n

    # The objective equality must account for every cost and opening flag.
    ((coeffs, names),) = rows(r"int_lin_eq\(\[([-\d,]+)\],\[([\w,]+)\],0")
    terms = dict(zip(names.split(","), map(int, coeffs.split(",")), strict=True))
    assert len(terms) == len(names.split(",")) == n + m + 1
    assert terms.pop("objective") == -1 and all(terms.pop(t) == 1 for t in targets)
    bindings = rows(r"bool2int\((\w+),(\w+)")
    assert len(bindings) == len(dict(bindings)) == m
    opened = [dict(bindings)[b] for b in arrays["is_open"]]
    assert len(opened) == m and set(opened) == set(terms)
    assert all(domain[y] == (0, 1) and terms[y] > 0 for y in opened)
    fees = [terms[y] for y in opened]

    # Verify count[j] <= cap[j]*open[j] before assigning discounts to sites.
    pairs = {(i, j): arrays[key] for key, i, j in rows(
        r"int_lin_le\((\w+),\[(\w+),(\w+)\],0")}
    capacities = []
    for card, y in zip(counts, opened, strict=True):
        lo, cap = domain[card]
        assert lo == 0 and cap > 0 and pairs[card, y] == [1, -cap]
        capacities.append(cap)
    basic = sum(map(min, costs))
    assert domain["objective"][0] == basic
    totals = {tuple(arrays[v]): (arrays[k], int(rhs)) for k, v, rhs in rows(
        r"int_lin_le\((\w+),(\w+),(-?\d+)")}
    assert totals[tuple(opened)] == ([-u for u in capacities], -n)
    assert totals[tuple(targets)] == ([-1] * n, -basic)
    return costs, capacities, fees, basic


def verify_fixed(path, r):
    """Recompute the certificates without relying on a solver or its trace."""
    if not __debug__:
        raise RuntimeError("Enable assertions for certificate checks")
    costs, capacities, fees, basic = _data(path)
    n, m = len(costs), len(fees)
    cover = basic + _cover(n, capacities, fees)
    share = [fee // cap for fee, cap in zip(fees, capacities, strict=True)]
    prices = [min(x + s for x, s in zip(row, share, strict=True)) for row in costs]
    residual = []
    for j, cap in enumerate(capacities):
        # At most cap items can claim a discount at an open facility.
        gains = sorted((p - row[j] for p, row in zip(prices, costs, strict=True)
                        if p > row[j]), reverse=True)
        remaining = fees[j] - sum(gains[:cap])
        assert remaining >= 0
        residual.append(remaining)
    dual = sum(prices) + _cover(n, capacities, residual)
    strong = max(cover, dual)
    if r["wh_bounds"]:
        expected = dict(wh_n=n, wh_m=m, wh_basic=basic, wh_cover=cover,
                        wh_bound=strong, wh_dual=dual)
        for k, value in expected.items():
            assert r[k] == value, (path, k, r[k], value)
    return dict(n=n, m=m, basic=basic, cover=cover, dual=dual, strong=strong)


def pricing(path):
    """Check the weighted implementation against individual-job scores.

    Use all rows for each certificate, even in the compressed tail. Only
    iterate unique rows to find tie prices. Each capacity slot is explicitly
    accounted for, unlike the grouped scan in C++.
    """
    from collections import Counter
    data = verify_fixed(path, {"wh_bounds": 0})
    costs, cap, fee, _ = _data(path)
    n, m = data["n"], data["m"]
    counts = Counter(map(tuple, costs))
    rows = list(counts)
    w = list(counts.values())
    h = len(rows)
    data.update(rows=h, columns=len(set(zip(cap, fee, zip(*costs)))))
    price = [min(32 * v + 32 * f // c for v, f, c in zip(row, fee, cap)) for row in rows]
    best = data["strong"]
    history = [best]
    for t in range(min(64, 2000000 // (h * m))):
        score = sum(p * mult for p, mult in zip(price, w))
        served = [0] * h
        for j, capacity in enumerate(cap):
            eligible = [(p - 32 * row[j], i) for i, (row, p) in enumerate(zip(rows, price))
                        if p > 32 * row[j]]
            slots = sorted((gain for gain, i in eligible for _ in range(w[i])), reverse=True)
            discount = sum(slots[:capacity]) - 32 * fee[j]
            if discount <= 0:
                continue
            score -= discount
            threshold = slots[capacity - 1] if len(slots) >= capacity else 0
            if threshold:
                tied = 1024 * slots[:capacity].count(threshold) // slots.count(threshold)
            for gain, i in eligible:
                if gain >= threshold:
                    served[i] += 1024 if gain > threshold else tied
        best = max(best, -(-score // 32))
        history.append(best)
        step = max(1, 64 // (t + 2))
        for i, reach in enumerate(served):
            delta = step * (1024 - reach)
            change = abs(delta) // max(1024, reach)
            price[i] += change if delta > 0 else -change
    data["history"] = history
    return data


def check_pricing(data, r):
    """Check the native counter, common rounds, certificate and reported bound."""
    n, m, history = data["n"], data["m"], data["history"]
    compressed = r["mask"] & 131072 and r["symmetry_level"] > 0
    expected_rows = data["rows"] if compressed else n
    assert r["wh_rows"] in (0, expected_rows)
    assert 0 <= r["wh_rounds"] <= min(64, 2000000 // (expected_rows * m))
    same = min(r["wh_rounds"], 2000000 // (n * m))
    assert r["wh_common"] == history[same]
    assert r["wh_price"] == history[r["wh_rounds"]]
    assert r["bound"] is not None and r["bound"] >= r["wh_price"]
    for key in ("n", "m", "basic", "cover", "dual"):
        assert r["wh_" + key] == data[key]
    assert r["wh_bound"] == data["strong"]
