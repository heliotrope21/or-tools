"""Independent bin packing and identical-machine makespan holdouts."""

from decimal import Decimal
from math import gcd
from pathlib import Path


RAW = Path(__file__).resolve().parent / "raw"


def _ceil(a, b):
    return (a + b - 1) // b


def _instances(path):
    tokens = iter(path.read_text().split())
    if int(next(tokens)) < 8:
        raise ValueError(f"Expected at least eight instances in {path}")
    for order in range(1, 9):
        name, capacity = next(tokens), Decimal(next(tokens))
        n = int(next(tokens))
        next(tokens)  # Ignore the published solution when building the model.
        values = [capacity] + [Decimal(next(tokens)) for _ in range(n)]
        scale = 10 ** max(0, max(-v.as_tuple().exponent for v in values))
        cap, *weights = (int(v * scale) for v in values)
        if n < 3 or not all(0 < w <= cap for w in weights):
            raise ValueError(f"Invalid weights in {name}")
        yield order, name, cap, weights, scale


def _witness(weights, capacity, machines=None):
    # Both heuristics keep original item indices for solution verification.
    loads = [0] * (machines or 0)
    assignment = [0] * len(weights)
    for i in sorted(range(len(weights)), key=lambda i: -weights[i]):
        if machines is None:
            j = next((j for j, load in enumerate(loads)
                      if load + weights[i] <= capacity), len(loads))
            if j == len(loads):
                loads.append(0)
        else:
            j = min(range(machines), key=loads.__getitem__)
        loads[j] += weights[i]
        assignment[i] = j
    return assignment, loads


def _assignment_rows(n, m, offset):
    return [("E", 1, [(offset + i * m + j, 1) for j in range(m)])
            for i in range(n)]


def _column_rows(coeffs, m, limit=None):
    # Each bin or machine receives the same inequality, preserving permutations.
    # Without a fixed bin limit, compare each load to the common makespan T.
    offset = 1 if limit is None else m
    terms = [(offset + i * m, w) for i, w in enumerate(coeffs) if w]
    for j in range(m):
        lhs = [(0, -1)] if limit is None else [(j, -limit)]
        lhs.extend((i + j, w) for i, w in terms)
        yield "L", 0, lhs


def _packing_cuts(weights, capacity, m):
    def signature(coeffs, limit):
        common = gcd(limit, *coeffs)
        return limit // common, tuple(w // common for w in coeffs)

    bounds = {"volume": _ceil(sum(weights), capacity)}
    extra = []
    seen = {signature(weights, capacity)}

    def add_pattern(coeffs, limit, label):
        bounds[label] = _ceil(sum(coeffs), limit)
        key = signature(coeffs, limit)
        # A pattern of total mass <= limit follows directly from x[i,j] <= y[j].
        if key in seen or sum(coeffs) <= limit:
            return
        seen.add(key)
        extra.extend(_column_rows(coeffs, m, limit))

    # An item heavier than C-t excludes all companions of weight >= t.
    # Without such an item the transformed weights never increase.
    def transformed(t):
        return [capacity if w > capacity - t else 0 if w < t else w
                for w in weights]

    if capacity >= 2:
        threshold = max(range(1, capacity // 2 + 1),
                        key=lambda t: sum(transformed(t)))
        add_pattern(transformed(threshold), capacity, "threshold")
    else:
        threshold = None
    for k in range(1, 7):
        # k+1 such items in one bin would exceed its capacity.
        add_pattern([int((k + 1) * w > capacity) for w in weights], k, f"large_{k}")
    for bound in sorted(set(bounds.values()) - {0}):
        extra.append(("G", bound, [(j, 1) for j in range(m)]))
    return extra, bounds, threshold


def _load_bounds(weights, m):
    desc = sorted(weights, reverse=True)
    bounds = {"average": _ceil(sum(weights), m), "largest": desc[0]}
    for k in range(1, (len(weights) - 1) // m + 1):
        # Among the largest k*m+1 jobs, one machine receives at least k+1.
        end = k * m + 1
        bounds[f"pigeonhole_{k}"] = sum(desc[end - (k + 1):end])
    return bounds


def cases():
    """Yield (id, family, file, n, m, ub, cost, rows, extra, details)."""
    for filename in ("binpack1.txt", "binpack5.txt"):
        for order, name, capacity, weights, scale in _instances(RAW / filename):
            if order == 5:
                continue
            n = len(weights)
            if order <= 4:
                family = "packing"
                assignment, loads = _witness(weights, capacity)
                m = upper = len(loads)
                ub = [1] * (m + n * m)
                cost = [1] * m + [0] * (n * m)
                rows = _assignment_rows(n, m, m)
                rows.extend(_column_rows(weights, m, capacity))
                rows.extend(("L", 0, [(j, -1), (m + i * m + j, 1)])
                            for i in range(n) for j in range(m))
                extra, bounds, threshold = _packing_cuts(weights, capacity, m)
                info = dict(heuristic="FFD", threshold=threshold)
            else:
                name, family = "load_" + name, "load"
                m = n // 3
                assignment, loads = _witness(weights, capacity, m)
                upper = max(loads)
                ub = [upper] + [1] * (n * m)
                cost = [1] + [0] * (n * m)
                rows = _assignment_rows(n, m, 1)
                rows.extend(_column_rows(weights, m))
                bounds = _load_bounds(weights, m)
                extra = [("G", max(bounds.values()), [(0, 1)])]
                info = dict(heuristic="LPT", capacity_is_source_only=True)
            lower = max(bounds.values())
            if lower > upper:
                raise ValueError(f"Inconsistent bounds in {name}")
            details = dict(info, assignment=assignment, ub_value=upper,
                           lb_value=lower, bounds=bounds, weights=weights,
                           capacity=capacity, scale=scale, source_order=order)
            yield name, family, filename, n, m, ub, cost, rows, extra, details
