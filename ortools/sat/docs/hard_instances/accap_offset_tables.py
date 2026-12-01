"""Expand small connected sets of overlapping flights into airline-offset tables."""

import argparse
from itertools import combinations
import json
from pathlib import Path


def components(edges):
    unseen = set(edges)
    while unseen:
        component = {min(unseen)}
        frontier = list(component)
        for flight in frontier:
            for neighbor in sorted(edges[flight] - component):
                component.add(neighbor)
                frontier.append(neighbor)
        unseen -= component
        yield sorted(component)


def add_patterns(rows, flights, edges, demand, width, limit):
    order = sorted(flights, key=lambda f: (-len(edges[f]), -demand[f], f))
    assignment = {}
    visits = 0

    def visit(index):
        nonlocal visits
        visits += 1
        if visits > limit * len(flights) * 4:
            return False
        if index == len(order):
            rows.append((width - 1, *(assignment[f] for f in flights)))
            return len(rows) <= limit
        flight = order[index]
        for pos in range(width + 1 - demand[flight]):
            if any(pos + demand[flight] > assignment[other] and assignment[other] + demand[other] > pos
                   for other in edges[flight] & assignment.keys()):
                continue
            assignment[flight] = pos
            if not visit(index + 1):
                return False
            del assignment[flight]
        return True

    return visit(0)


def write_tables(data, output, limit):
    starts, duration, demand = (data[name] for name in ('xCoor', 'opDur', 'cNum'))
    n = len(starts)
    groups = [[f - 1 for f in group['set']] for group in data['FA']]
    if (len(demand) != n or len(duration) != n or min(demand) <= 0 or min(duration) <= 0
            or any(not group for group in groups) or sorted(f for group in groups for f in group) != list(range(n))):
        raise ValueError('expected positive flight widths and an airline partition')
    ends = [s + delta for s, delta in zip(starts, duration, strict=True)]
    lines = [
        'include "accap_counter_branch.mzn";',
        'include "table.mzn";',
        'constraint assert(slack <= 2, "The improvement cutoff allows at most one extra band counter");',
    ]
    table_count = row_count = 0
    for airline, group in enumerate(groups, 1):
        edges = {f: {g for g in group if f != g and starts[f] < ends[g] and starts[g] < ends[f]}
                 for f in group}
        loads = [[demand[f] for f in group if starts[f] <= t < ends[f]] for t in {starts[g] for g in group}]
        spread = max([0, *((demand[f] + demand[g] - 1) // 2 for f, g in combinations(group, 2)),
                      *(sum(load) - 1 for load in loads if len(load) > 1)])
        if spread + 1 < max(demand[f] for f in group):
            raise ValueError('the airline must admit the compact band representation')
        lines.append(f'constraint assert(spread_lower[{airline}] = {spread}, "Airline width mismatch");')
        for flights in components(edges):
            if len(flights) < 2:
                continue
            rows = []
            if not all(add_patterns(rows, flights, edges, demand, width, limit) for width in (spread + 1, spread + 2)):
                continue
            if not rows:
                raise ValueError('no local packing for either branch width')
            columns = [f'S[{airline}]', *(f'yCoor[{f+1}]-first_counter[{airline}]' for f in flights)]
            entries = ','.join(str(v) for row in rows for v in row)
            lines.append(f'constraint table([{", ".join(columns)}], '
                         f'array2d(1..{len(rows)}, 1..{len(columns)}, [{entries}]));')
            table_count += 1
            row_count += len(rows)
    output.write_text('\n'.join(lines) + '\n')
    print(f'{table_count} overlap components, {row_count} offset tuples')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--limit', type=int, default=4096)
    args = parser.parse_args()
    if args.limit < 1:
        parser.error('the table limit must be positive')
    write_tables(json.loads(args.source.read_text()), args.output, args.limit)
