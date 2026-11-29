"""Reduce covering MPS models whose binary columns form disjoint at-most-one groups."""

import argparse
from collections import defaultdict
from decimal import Decimal
from functools import reduce
import json
from math import gcd, isfinite
from pathlib import Path

from doon_clocks import read, row_terms, verify


def extract(rows, columns, rhs, bounds, integers):
    objective, = (r for r, kind in rows.items() if kind == 'N')
    demands = {r: int(rhs[r]) for r, kind in rows.items() if kind == 'G'}
    groups = {r: [] for r, kind in rows.items() if kind == 'L'}
    if (len(rows) != 1 + len(demands) + len(groups) or objective in rhs
            or not demands or not groups or set(columns) != integers
            or any(b <= 0 for b in demands.values())
            or any(int(rhs[r]) != 1 for r in groups)):
        raise ValueError('expected positive coverage demands and at-most-one binary groups')

    coverage = {}
    cost = {}
    owner = {}
    clipped = 0
    for var, col in columns.items():
        if bounds[var] != [('UP', '1')]:
            raise ValueError(f'expected a binary column for {var}')
        group, = (r for r in col if r in groups)
        if int(col[group]) != 1 or any(r not in demands and r not in (objective, group) for r in col):
            raise ValueError(f'unexpected group structure for {var}')
        owner[var] = group
        groups[group].append(var)
        cents = Decimal(col.get(objective, 0)) * 100
        if cents < 0 or cents != int(cents):
            raise ValueError(f'expected a nonnegative cost in cents for {var}')
        cost[var] = int(cents)
        terms = {}
        for r in demands.keys() & col.keys():
            amount = int(col[r])
            if amount <= 0:
                raise ValueError(f'expected positive coverage in row {r} column {var}')
            clipped += amount > demands[r]
            terms[r] = min(amount, demands[r])
        coverage[var] = terms
    if any(not group for group in groups.values()):
        raise ValueError('expected nonempty at-most-one groups')
    return objective, demands, groups, owner, coverage, cost, clipped


def remove_dominated(groups, coverage, cost):
    retained = set()
    for group in groups.values():
        choices = []
        for var in sorted(group, key=lambda v: (cost[v], -sum(coverage[v].values()), v)):
            terms = coverage[var]
            if not any(all(coverage[other].get(row, 0) >= a for row, a in terms.items())
                       for other in choices):
                retained.add(var)
                choices.append(var)
    return retained


def coverage_rows(demands, columns, retained):
    terms = {row: {} for row in demands}
    for var, col in columns.items():
        if var in retained:
            for row, amount in col.items():
                terms[row][var] = amount
    return terms


def maximum_by_group(row, owner):
    maxima = defaultdict(int)
    for var, amount in row.items():
        group = owner[var]
        maxima[group] = max(maxima[group], amount)
    return maxima


def propagate(demands, groups, columns, owner, retained):
    required = set()
    while True:
        removed = set()
        for row, terms in coverage_rows(demands, columns, retained).items():
            maxima = maximum_by_group(terms, owner)
            available = sum(maxima.values())
            if available < demands[row]:
                raise ValueError(f'group maxima cannot meet row {row}')
            for group, maximum in maxima.items():
                minimum = demands[row] - (available - maximum)
                if minimum > 0:
                    required.add(group)
                    removed.update(v for v in groups[group] if terms.get(v, 0) < minimum)
        removed &= retained
        if not removed:
            return required
        retained -= removed


def group_cover_cuts(terms, demands, groups, owner, limit, lp_values=None):
    if limit == 0:
        return []
    cuts = []
    candidates = []
    for row, values in terms.items():
        demand = demands[row]
        maxima = maximum_by_group(values, owner)
        # Compute each capped LP activity once, then omit one group's activity.
        activities = {}
        if lp_values is not None:
            for residual in {demand - m for m in maxima.values() if m < demand}:
                activity = defaultdict(float)
                for var, amount in values.items():
                    activity[owner[var]] += min(amount, residual) * lp_values[var]
                activities[residual] = (sum(activity.values()), activity)
        for group, maximum in maxima.items():
            if maximum >= demand:
                continue
            residual = demand - maximum
            violation = 0.0
            if lp_values is not None:
                total, activity = activities[residual]
                violation = residual - (total - activity[group])
                if violation <= 1e-7:
                    continue
            candidates.append((-violation / residual, len(values), residual, -len(groups[group]), row, group))
    seen = set()
    for _, _, residual, _, row, group in sorted(candidates):
        coeff = {v: min(a, residual) for v, a in terms[row].items() if owner[v] != group}
        if not any(a > residual for v, a in terms[row].items() if owner[v] != group):
            continue  # The at-most-one row and the original cover already imply this in the LP.
        signature = residual, tuple(coeff.items())
        if signature not in seen:
            seen.add(signature)
            cuts.append((residual, coeff))
            if len(cuts) == limit:
                break
    return cuts


def write_mps(output, name, objective, rows, columns, upper):
    with output.open('w', encoding='ascii') as file:
        def emit(line):
            print(line, file=file)

        emit(f'NAME {name}')
        emit('ROWS')
        emit(f' N {objective}')
        for row, (kind, _) in rows.items():
            emit(f' {kind} {row}')
        emit('COLUMNS')
        emit("    MARK0000 'MARKER' 'INTORG'")
        for var, terms in columns.items():
            for row, amount in terms.items():
                emit(f'    {var} {row} {amount}')
        emit("    MARK0001 'MARKER' 'INTEND'")
        emit('RHS')
        for row, (_, demand) in rows.items():
            emit(f'    rhs {row} {demand}')
        emit('BOUNDS')
        for var, bound in upper.items():
            emit(f' UP bnd {var} {bound}')
        emit('ENDATA')


def write_model(source, output, cut_limit, lp_response):
    objective, demands, groups, owner, coverage, cost, clipped = extract(*read(source))
    retained = remove_dominated(groups, coverage, cost)
    dominated = len(cost) - len(retained)
    required = propagate(demands, groups, coverage, owner, retained)
    lp_values = None
    if lp_response is not None:
        response = json.loads(lp_response.read_text())
        if response['status'] != 'MPSOLVER_OPTIMAL':
            raise ValueError('expected an optimal LP point for cut selection')
        lp_values = dict(zip(cost, response['variable_value'], strict=True))
        if not all(isfinite(value) for value in lp_values.values()):
            raise ValueError('expected finite LP values')
    cuts = group_cover_cuts(coverage_rows(demands, coverage, retained), demands, groups, owner,
                            cut_limit, lp_values)
    extra = defaultdict(dict)
    rows = {r: ('G', d) for r, d in demands.items()}
    rows.update({r: ('E' if r in required else 'L', 1) for r in groups})
    for i, (rhs, coeff) in enumerate(cuts, 1):
        row = f'GC{i}'
        if row in rows or row == objective:
            raise ValueError(f'generated row name already exists: {row}')
        rows[row] = ('G', rhs)
        for var, amount in coeff.items():
            extra[var][row] = amount
    scale = reduce(gcd, (cost[v] for v in retained), 0) or 1
    columns = {
        v: {objective: cost[v] // scale, owner[v]: 1,
            **dict(sorted(coverage[v].items())), **extra[v]}
        for v in cost if v in retained
    }
    write_mps(output, 'GROUPED_COVER', objective, rows, columns, dict.fromkeys(columns, 1))
    print(f'{len(demands)} coverage rows, {len(groups)} groups, {len(required)} required groups, '
          f'{clipped} capped coefficients, {dominated} dominated columns, '
          f'{len(cost) - len(retained) - dominated} further fixed columns, {len(cuts)} group cover cuts')
    print(f'Objective unit {Decimal(scale) / 100}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--cuts', type=int, default=0)
    parser.add_argument('--lp-values', type=Path, help='Rank cuts by violation of this original-model LP point')
    parser.add_argument('--verify-csv', action='store_true', help='Verify the given assignment on the source MPS')
    args = parser.parse_args()
    if args.cuts < 0:
        parser.error('--cuts must be nonnegative')
    if args.verify_csv:
        rows, columns, rhs, bounds, integers = read(args.source)
        verify(rows, row_terms(columns), rhs, bounds, integers, args.output)
    else:
        write_model(args.source, args.output, args.cuts, args.lp_values)


if __name__ == '__main__':
    main()
