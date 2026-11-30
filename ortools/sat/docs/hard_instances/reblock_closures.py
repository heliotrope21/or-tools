"""Derive deadline bounds and capacity cuts from a time-indexed reblock MPS."""

import argparse
from collections import defaultdict
import csv
from functools import lru_cache, reduce
from itertools import combinations
from operator import or_
from pathlib import Path
import re


def read(path, *, allow_zero_fixing=False):
    kinds = {}
    columns = defaultdict(dict)
    rhs = {}
    section = None
    in_integer_section = False
    bounded = set()
    for line in path.read_text(encoding='ascii').splitlines():
        words = line.split()
        if not words or words[0].startswith('*'):
            continue
        if not line[0].isspace():
            section = words[0]
            if section not in ('NAME', 'ROWS', 'COLUMNS', 'RHS', 'BOUNDS', 'ENDATA'):
                raise ValueError(f'unsupported MPS section {section}')
            continue
        if section == 'ROWS':
            kind, row = words
            if row in kinds:
                raise ValueError(f'duplicate row {row}')
            kinds[row] = kind
        elif section == 'COLUMNS':
            if words[1] == "'MARKER'":
                marker = words[-1]
                if marker not in ("'INTORG'", "'INTEND'"):
                    raise ValueError(f'unsupported column marker {marker}')
                in_integer_section = marker == "'INTORG'"
                continue
            if not in_integer_section:
                raise ValueError(f'expected a binary column for {words[0]}')
            x = words[0]
            for row, val in zip(words[1::2], words[2::2], strict=True):
                if row in columns[x]:
                    raise ValueError(f'duplicate coefficient for {x}, {row}')
                columns[x][row] = val
        elif section == 'RHS':
            for row, val in zip(words[1::2], words[2::2], strict=True):
                if row in rhs:
                    raise ValueError(f'duplicate right-hand side for {row}')
                rhs[row] = val
        elif section == 'BOUNDS':
            kind, _, column, value = words
            unit_upper_bound = (kind, value) == ('UP', '1')
            zero_fixing = allow_zero_fixing and (kind, value) == ('FX', '0')
            if not (unit_upper_bound or zero_fixing) or column in bounded:
                raise ValueError(f'expected one Boolean bound for {column}')
            bounded.add(column)
    if not columns or bounded != columns.keys():
        raise ValueError('expected a unit upper bound on every column')
    if not rhs.keys() <= kinds.keys():
        raise ValueError('right-hand side refers to an unknown row')
    if kinds.get('obj') != 'N':
        raise ValueError('missing objective row')
    return kinds, columns, rhs


def separate_lifted_covers(values, closures, period, first_period):
    """Separate capacity covers and a single lifted term at the LP point."""
    candidates = [i for i, value in values.items() if value > 1e-6]
    ranked = sorted(candidates, key=lambda i: (-values[i], i))
    weighted = sorted(candidates, key=lambda i: ((1 - values[i]) / closures[i].bit_count(), i))
    seeds = [i for i in ranked if values[i] < 1 - 1e-6][:24]
    seen = set()
    violations = {}

    def required(items):
        return reduce(or_, (closures[i] for i in items), 0)

    def overloaded(mask):
        return first_period(mask) > period

    def record(items, rhs):
        violation = sum(values[i] for i in items) - rhs
        if violation > 1e-6:
            key = tuple(sorted(items)), rhs
            violations[key] = violation

    for order in (ranked, weighted):
        for seed in (None, *seeds):
            cover = []
            union = 0
            for i in order if seed is None else (seed, *order):
                updated = union | closures[i]
                if updated == union:
                    continue
                union = updated
                cover.append(i)
                if overloaded(union):
                    break
            else:
                continue
            for i in sorted(cover, key=lambda i: (values[i], i)):
                remaining = [j for j in cover if j != i]
                if overloaded(required(remaining)):
                    cover = remaining
            key = tuple(sorted(cover))
            if key in seen:
                continue
            seen.add(key)
            if len(cover) >= 3:
                record(cover, len(cover) - 1)
            if len(cover) < 2:
                continue
            omit_one = [required(j for j in cover if j != i) for i in cover]
            gap = len(cover) - 1 - sum(values[i] for i in cover)
            for j in ranked:
                if values[j] <= gap + 1e-6:
                    break
                if j not in cover and all(overloaded(mask | closures[j]) for mask in omit_one):
                    # If j is mined, even mining all but one cover block
                    # overloads a resource. The lifted coefficient is one.
                    record([*cover, j], len(cover) - 1)
    return violations


def close_requirements(requirements):
    for middle in range(len(requirements)):
        for i, required in enumerate(requirements):
            if required & (1 << middle):
                requirements[i] |= requirements[middle]


def required_loads(mask, demand):
    required = []
    while mask:
        bit = mask & -mask
        required.append(bit.bit_length() - 1)
        mask ^= bit
    return [sum(resource[b] for b in required) for resource in demand]


def strengthen(source, output, add_pairs, lp_values=None, lifted_covers=False):
    kinds, columns, rhs = read(source)
    indices = {}
    for x in columns:
        match = re.fullmatch(r'X_(\d+)_(\d+)', x)
        if match is None:
            raise ValueError(f'unexpected column name {x}')
        indices[tuple(map(int, match.groups()))] = x
    blocks = max(i for i, t in indices) + 1
    periods = max(t for i, t in indices) + 1
    if len(indices) != len(columns) or len(indices) != blocks * periods:
        raise ValueError('expected one column per block and period')
    requirements = [1 << i for i in range(blocks)]
    edge_count = 0
    row_terms = defaultdict(dict)
    for x, terms in columns.items():
        for row, coeff in terms.items():
            if row not in kinds:
                raise ValueError(f'unknown row {row}')
            if row != 'obj':
                row_terms[row][x] = int(coeff)

    demand = [
        [row_terms[f'CAP_{r}_0'].get(indices[i, 0], 0) for i in range(blocks)]
        for r in range(2)
    ]
    caps = [[int(rhs[f'CAP_{r}_{t}']) for t in range(periods)] for r in range(2)]
    if any(min(series) < 0 for series in demand + caps):
        raise ValueError('resource loads and capacities must be nonnegative')
    for row, kind in kinds.items():
        if kind == 'N':
            if row != 'obj':
                raise ValueError(f'unexpected objective row {row}')
            continue
        if kind != 'L':
            raise ValueError(f'expected a less-than row for {row}')
        parts = row.split('_')
        if parts[0] == 'ORD':
            i, t = map(int, parts[1:])
            expected = {indices[i, t]: 1, indices[i, t + 1]: -1}
            if row_terms[row] != expected or int(rhs.get(row, 0)) != 0:
                raise ValueError(f'invalid monotonicity row {row}')
        elif parts[0] == 'PREC':
            a, b, t = map(int, parts[1:])
            expected = {indices[a, t]: 1, indices[b, t]: -1}
            if a == b or row_terms[row] != expected or int(rhs.get(row, 0)) != 0:
                raise ValueError(f'invalid precedence row {row}')
            if t == 0:
                if any(kinds.get(f'PREC_{a}_{b}_{k}') != 'L' for k in range(periods)):
                    raise ValueError(f'precedence {a}, {b} must hold in all periods')
                requirements[a] |= 1 << b
                edge_count += 1
        elif parts[0] == 'CAP':
            r, t = map(int, parts[1:])
            expected = {indices[i, t]: d for i, d in enumerate(demand[r]) if d}
            if t > 0:
                expected.update({indices[i, t - 1]: -d for i, d in enumerate(demand[r]) if d})
            if expected != {x: d for x, d in row_terms[row].items() if d}:
                raise ValueError(f'invalid capacity row {row}')
        else:
            raise ValueError(row)
    if any(kinds.get(f'ORD_{i}_{t}') != 'L' for i in range(blocks) for t in range(periods - 1)):
        raise ValueError('missing monotonicity row')
    if any(kinds.get(f'CAP_{r}_{t}') != 'L' for r in range(2) for t in range(periods)):
        raise ValueError('missing capacity row')
    # A bit set includes the block itself and every required predecessor.
    close_requirements(requirements)
    cumulative = [[sum(series[:t + 1]) for t in range(periods)] for series in caps]

    @lru_cache(maxsize=32768)
    def first_period(mask):
        minimum_loads = required_loads(mask, demand)
        for t in range(periods):
            if all(load <= cumulative[r][t] for r, load in enumerate(minimum_loads)):
                return t
        return periods

    earliest = [first_period(req) for req in requirements]
    new_rows = {}
    new_rhs = {}
    # Summing the period resource rows leaves only the current state.
    for r in range(2):
        for t in range(1, periods):
            row = f'PREFIX_{r}_{t}'
            new_rows[row] = {indices[i, t]: d for i, d in enumerate(demand[r]) if d}
            new_rhs[row] = cumulative[r][t]
    n_pairs = 0
    if add_pairs:
        for i, j in combinations(range(blocks), 2):
            union = requirements[i] | requirements[j]
            if union in (requirements[i], requirements[j]):
                continue
            # The strongest conflicting deadline implies all earlier ones.
            target = min(periods - 1, first_period(union) - 1)
            if target < max(earliest[i], earliest[j]):
                continue
            row = f'COVER_{i}_{j}_{target}'
            new_rows[row] = {indices[i, target]: 1, indices[j, target]: 1}
            new_rhs[row] = 1
            n_pairs += 1
    n_triples = 0
    n_lifted = 0
    if lp_values is not None:
        with lp_values.open(encoding='ascii') as file:
            solution = {name: float(value) for name, value in csv.reader(file)}
        if not columns.keys() <= solution.keys():
            raise ValueError('LP solution must contain every input column')
        violations = {}
        for t in range(periods):
            values = {i: solution[indices[i, t]] for i in range(blocks) if earliest[i] <= t}
            candidates = [i for i, value in values.items() if value > 1e-6]
            for i, j, k in combinations(candidates, 3):
                excess = values[i] + values[j] + values[k] - 2.0
                if excess <= 1e-6:
                    continue
                masks = [requirements[a] for a in (i, j, k)]
                if any(first_period(a | b) > t for a, b in combinations(masks, 2)):
                    continue
                target = first_period(masks[0] | masks[1] | masks[2]) - 1
                if target < t:
                    continue
                key = (i, j, k, target)
                violations[key] = max(excess, violations.get(key, 0.0))
        # Fractional values select the cuts. Integer resource totals certify
        # them independently of the LP numerical tolerances.
        strongest = sorted(violations, key=lambda key: (-violations[key], key))[:512]
        for i, j, k, t in strongest:
            row = f'COVER3_{i}_{j}_{k}_{t}'
            new_rows[row] = {indices[a, t]: 1 for a in (i, j, k)}
            new_rhs[row] = 2
        n_triples = len(strongest)
        if lifted_covers:
            lifted = {}
            for t in range(periods):
                point = {i: solution[indices[i, t]] for i in range(blocks) if earliest[i] <= t}
                for (items, bound), violation in separate_lifted_covers(
                    point, requirements, t, first_period
                ).items():
                    # Every (bound + 1)-subset overloads a resource. The
                    # earliest feasible date over those subsets gives the
                    # strongest deadline at which that claim holds.
                    target = min(
                        first_period(reduce(or_, (requirements[i] for i in subset), 0))
                        for subset in combinations(items, bound + 1)
                    ) - 1
                    key = (target, items, bound)
                    lifted[key] = max(violation, lifted.get(key, 0))
            selected = sorted(lifted, key=lambda key: (-lifted[key], key))[:128]
            existing = {(frozenset(terms.items()), new_rhs[row]) for row, terms in new_rows.items()}
            for t, items, bound in selected:
                terms = {indices[i, t]: 1 for i in items}
                if (frozenset(terms.items()), bound) in existing:
                    continue
                row = f'LCOVER_{n_lifted}_{t}'
                new_rows[row] = terms
                new_rhs[row] = bound
                n_lifted += 1
    for row, terms in new_rows.items():
        kinds[row] = 'L'
        for variable, coefficient in terms.items():
            columns[variable][row] = str(coefficient)
        rhs[row] = str(new_rhs[row])
    with output.open('w', encoding='ascii') as out:
        def emit(line):
            print(line, file=out)

        emit(f'NAME {source.stem}_strengthened')
        emit('ROWS')
        for row, kind in kinds.items():
            emit(f' {kind} {row}')
        emit('COLUMNS')
        emit("    MARK0000  'MARKER'                 'INTORG'")
        for var, terms in columns.items():
            for row, val in terms.items():
                emit(f'    {var} {row} {val}')
        emit("    MARK0001  'MARKER'                 'INTEND'")
        emit('RHS')
        for row, val in rhs.items():
            emit(f'    rhs {row} {val}')
        emit('BOUNDS')
        for (i, t), var in indices.items():
            if t < earliest[i]:
                emit(f' FX bnd {var} 0')
            else:
                emit(f' UP bnd {var} 1')
        emit('ENDATA')
    print(
        f'{source.stem}: {blocks} blocks, {periods} periods, {edge_count} precedences, '
        f'{sum(earliest)} fixed zeros, {n_pairs} pair covers, {n_triples} triple covers, '
        f'{n_lifted} additional covers'
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--pairs', action='store_true')
    parser.add_argument(
        '--lp-values', type=Path, help='CSV from an LP solve for selecting triple covers'
    )
    parser.add_argument('--lifted-covers', action='store_true', help='Separate additional capacity covers')
    args = parser.parse_args()
    if args.lifted_covers and args.lp_values is None:
        parser.error('--lifted-covers requires --lp-values')
    strengthen(args.mps, args.output, args.pairs, args.lp_values, args.lifted_covers)


if __name__ == '__main__':
    main()
