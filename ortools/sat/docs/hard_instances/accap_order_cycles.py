"""Generate valid counter-order clauses from infeasible difference constraints."""

import argparse
from collections import Counter, deque
from itertools import combinations
import json
from pathlib import Path
import random
import re


def reconstruct_cycle(predecessor, node):
    path = []
    indices = {}
    while node not in indices:
        indices[node] = len(path)
        edge = predecessor[node]
        if edge is None:
            return None
        path.append(edge)
        node = edge[0]
    cycle = path[indices[node]:]
    return cycle if sum(edge[2] for edge in cycle) < 0 else None


def bellman_ford(edges, vertices):
    distance = [0] * vertices
    predecessor = [None] * vertices
    for _ in range(vertices):
        changed = None
        for edge in edges:
            source, target, length, _ = edge
            proposed = distance[source] + length
            if proposed < distance[target]:
                distance[target] = proposed
                predecessor[target] = edge
                changed = target
        if changed is None:
            return None
    cycle = reconstruct_cycle(predecessor, changed)
    if cycle is None:
        raise ValueError("expected a negative cycle")
    return cycle


def find_negative_cycle(edges, vertices):
    edges_from = [[] for _ in range(vertices)]
    for edge in edges:
        edges_from[edge[0]].append(edge)
    distance = [0] * vertices
    depth = [0] * vertices
    predecessor = [None] * vertices
    pending = deque(range(vertices))
    queued = [True] * vertices
    while pending:
        source = pending.popleft()
        queued[source] = False
        for edge in edges_from[source]:
            _, target, length, _ = edge
            proposed = distance[source] + length
            if proposed >= distance[target]:
                continue
            distance[target] = proposed
            predecessor[target] = edge
            depth[target] = depth[source] + 1
            if depth[target] >= vertices:
                cycle = reconstruct_cycle(predecessor, target)
                return cycle if cycle is not None else bellman_ford(edges, vertices)
            if not queued[target]:
                pending.append(target)
                queued[target] = True
    return None


def generate(data, seed, counters):
    start = data["xCoor"]
    length = data["opDur"]
    demand = data["cNum"]
    groups = [[f - 1 for f in group["set"]] for group in data["FA"]]
    flights = len(start)
    stop = [s + d for s, d in zip(start, length, strict=True)]
    peak = max(sum(demand[f] for f in range(flights) if start[f] <= t < stop[f])
               for t in set(start))
    if counters not in (peak, peak + 1):
        raise ValueError("expected the peak or one additional counter")
    match = re.fullmatch(
        r'\s*incumbent_y\s*=\s*\[([\d,\s]+)\]\s*;\s*',seed
    )
    if match is None:
        raise ValueError("expected a single incumbent assignment")
    reference = [int(value) for value in match[1].split(",")]
    if len(reference) != flights or len(demand) != flights:
        raise ValueError("unexpected flight array length")
    if (min(reference) < 1 or any(v <= 0 for v in length + demand)
            or any(not group for group in groups)
            or sorted(f for group in groups for f in group) != list(range(flights))):
        raise ValueError("expected a valid counter domain and a partition by airline")

    fixed = []
    zero = flights + len(groups)
    for f in range(flights):
        fixed.extend([(zero, f, counters - demand[f] + 1, 0), (f, zero, -1, 0)])
    spreads = []
    incumbent_spreads = []
    for a, group in enumerate(groups, start=1):
        lower = max(
            max([0] + [(demand[i] + demand[j] - 1) // 2 for i, j in combinations(group, 2)]),
            max([0] + [sum(demand[f] for f in group if start[f] <= t < stop[f]) - 1
                       for t in {start[f] for f in group}
                       if sum(start[f] <= t < stop[f] for f in group) >= 2]),
        )
        spreads.append(lower)
        if lower < max(demand[f] - 1 for f in group):
            raise ValueError("the airline band must cover each individual flight")
        base = flights + a - 1
        for f in group:
            fixed.extend([(base, f, lower - demand[f] + 1, -a), (f, base, 0, 0)])
        incumbent_spreads.append(
            max(reference[f] + demand[f] - 1 for f in group) - min(reference[f] for f in group)
        )
    incumbent_cost = max(y + d - 1 for y, d in zip(reference, demand)) + sum(incumbent_spreads)
    if incumbent_cost != peak + sum(spreads) + 2:
        raise ValueError("the incumbent must be two points above the capacity and spread bound")
    orientations = []
    edges = []
    for i, j in combinations(range(flights), 2):
        if start[i] >= stop[j] or start[j] >= stop[i]:
            continue
        before, after = (i, j) if reference[i] < reference[j] else (j, i)
        if reference[before] + demand[before] > reference[after]:
            raise ValueError(f"overlapping reference flights {i + 1} and {j + 1}")
        orientations.append((before + 1, after + 1))
        edges.append((after, before, -demand[before], len(edges) + 1))
    clauses = set()
    backbones = []
    for iteration in range(6):
        rng = random.Random(iteration)
        active = edges.copy()
        rng.shuffle(active)
        removed = set()
        for _ in range(18):
            cycle = find_negative_cycle(fixed + active, zero + 1)
            if cycle is None:
                backbones.append(removed)
                break
            order = tuple(sorted({tag for _, _, _, tag in cycle if tag > 0}))
            if not order:
                raise ValueError("the fixed difference constraints have a negative cycle")
            # Summed difference inequalities have zero left-hand side. In
            # the peak branch, at most one airline can increase its bound
            # by one. Keep only airlines that can cancel the full deficit.
            slack = ()
            if counters == peak:
                deficit = -sum(weight for _, _, weight, _ in cycle)
                occurrences = Counter(-tag for _, _, _, tag in cycle if tag < 0)
                slack = tuple(sorted(a for a, count in occurrences.items() if count >= deficit))
            clauses.add((order, slack))
            drop = rng.choice(order)
            removed.add(drop)
            active = [edge for edge in active if edge[3] != drop]
    smallest = min(backbones, key=lambda items: (len(items), sorted(items))) if backbones else set()
    return orientations, sorted(clauses), sorted(smallest), sum(spreads)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("incumbent", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--counters", type=int, required=True)
    args = parser.parse_args()
    orders, clauses, relaxed, spreads = generate(json.loads(args.data.read_text()),
                                                args.incumbent.read_text(), args.counters)
    pairs = ", ".join(f"{a}, {b}" for a, b in orders)
    orders_by_cycle = ", ".join("{" + ", ".join(map(str, row)) + "}" for row, _ in clauses)
    slack_by_cycle = ", ".join("{" + ", ".join(map(str, row)) + "}" for _, row in clauses)
    args.output.write_text(
        f"reference_order = array2d(1..{len(orders)}, 1..2, [{pairs}]);\n"
        f"order_cycles = [{orders_by_cycle}];\n"
        f"slack_cycle_airlines = [{slack_by_cycle}];\n"
        f"small_repair = {{{', '.join(map(str, relaxed))}}};\n"
        f"has_repair = {'true' if relaxed or not clauses else 'false'};\n"
        f"cycle_counters = {args.counters};\n",
        encoding="ascii",
    )
    print(f"{len(orders)} incumbent orders, {len(clauses)} certified cycles, "
          f"{len(relaxed)} released orders in the smallest difference-constraint repair, "
          f"sum of individual lower bounds {spreads}")


if __name__ == "__main__":
    main()
