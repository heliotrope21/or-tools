"""Independent integer checks for the small facility and assignment trials."""
from collections import deque
from itertools import combinations


def _data(e):
    d = e["details"]
    cost, cap, fees = d["costs"], d["capacity"], d["opening"]
    n, m = len(cost), len(cap)
    if (not n or not m or m != len(fees) or any(len(row) != m for row in cost)
            or min(cap) <= 0 or sum(cap) < n or min(fees) < 0):
        raise ValueError("Invalid dimensions, capacities or opening fees")
    return n, m, cost, cap, fees


def _cover(n, cap, fees):
    """Cheapest subset with at least n slots, saturating the last DP state."""
    if min(fees) < 0:
        raise ValueError("Negative residual fee")
    dp = [0] + [sum(fees) + 1] * n
    for slots, fee in zip(cap, fees):
        for used in range(n - 1, -1, -1):
            dest = min(n, used + slots)
            dp[dest] = min(dp[dest], dp[used] + fee)
    return dp[n]


def calculate(e):
    """Reconstruct both certificates without consulting a witness or target."""
    n, m, cost, cap, fees = _data(e)
    basic = sum(map(min, cost))
    cover = basic + _cover(n, cap, fees)
    unit = [f // c for f, c in zip(fees, cap)]
    prices = [min(c + u for c, u in zip(row, unit)) for row in cost]
    residual = []
    for j in range(m):
        savings = sorted((max(0, p - row[j]) for p, row in zip(prices, cost)),
                         reverse=True)
        residual.append(fees[j] - sum(savings[:cap[j]]))
    dual = sum(prices) + _cover(n, cap, residual)
    return dict(n=n, m=m, basic=basic, cover=cover, dual=dual, bound=max(cover, dual))


def _transport(cost, cap, active, lower, cutoff):
    """Successive shortest augmentations with a facility vertex per column.

    Lower includes the open fees and the cheapest active edge for every job.
    Each augmentation adds only the excess over that job's cheapest edge.
    """
    assigned = [[] for _ in cap]
    for i, row in enumerate(cost):
        first = min(active, key=row.__getitem__)
        if len(assigned[first]) < cap[first]:
            assigned[first].append(i)
            continue

        # Contract each reverse facility-to-job arc with the next forward
        # job-to-facility arc. The prefix is optimal, so there are no negative
        # cycles. Label correction handles signed costs without potentials.
        dist = row.copy()
        parent = [None] * len(cap)
        queue = deque(active)
        queued = set(active)
        while queue:
            j = queue.popleft()
            queued.remove(j)
            for old in assigned[j]:
                previous = cost[old]
                offset = dist[j] - previous[j]
                for k in active:
                    candidate = offset + previous[k]
                    if candidate < dist[k]:
                        dist[k] = candidate
                        parent[k] = (j, old)
                        if k not in queued:
                            queue.append(k)
                            queued.add(k)

        dest = min((j for j in active if len(assigned[j]) < cap[j]),
                   key=dist.__getitem__)
        lower += dist[dest] - row[first]
        # Removing any future jobs leaves a feasible allocation of the prefix.
        # Thus future augmentation excesses cannot lower this bound.
        if lower >= cutoff:
            return cutoff
        while parent[dest] is not None:
            src, old = parent[dest]
            assigned[src].remove(old)
            assigned[dest].append(old)
            dest = src
        assigned[dest].append(i)
    return lower


def exact_relaxation(e):
    """Exact integer optimum after dropping only the optional disequality."""
    n, m, cost, cap, fees = _data(e)
    all_columns = tuple(range(m))
    best = sum(map(max, cost)) + sum(fees) + 1
    if not any(fees):
        return _transport(cost, cap, all_columns, sum(map(min, cost)), best)

    # Enumerate open subsets, screening each with a capacity-free cost bound.
    # Running the cheapest bounds first usually avoids most flow computations.
    candidates = []
    for count in range(1, m + 1):
        for active in combinations(all_columns, count):
            if sum(cap[j] for j in active) < n:
                continue
            lower = sum(fees[j] for j in active)
            lower += sum(min(row[j] for j in active) for row in cost)
            candidates.append((lower, active))
    for lower, active in sorted(candidates):
        if lower >= best:
            break
        best = _transport(cost, cap, active, lower, best)
    return best


def check_choice(e, choice, objective):
    """Check zero-based choices with exactly the occupied facilities open."""
    n, m, cost, cap, fees = _data(e)
    if len(choice) != n or any(type(j) is not int or not 0 <= j < m for j in choice):
        raise ValueError("Invalid choice vector")
    if e.get("variant") == "side" and choice[0] == choice[1]:
        raise ValueError("Violated side disequality")
    load = [0] * m
    total = 0
    for row, j in zip(cost, choice):
        if load[j] == 0:
            total += fees[j]
        load[j] += 1
        total += row[j]
    if any(a > b for a, b in zip(load, cap)):
        raise ValueError("Exceeded facility capacity")
    if total != objective:
        raise ValueError(f"Objective mismatch: {total} versus {objective}")
    return total
