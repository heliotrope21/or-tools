"""Expose reblock's mine-by-time columns as one optional task per block."""

import argparse
from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR
from pathlib import Path
import re

from reblock_closures import read, strengthen


SCALE = 10**4


def additional_rows(strengthened):
    section = None
    rows = defaultdict(list)
    rhs = {}
    zeros = []
    for line in strengthened.read_text(encoding='ascii').splitlines():
        words = line.split()
        if not line[0].isspace():
            section = words[0]
        elif section == 'COLUMNS' and words[1].startswith(('PREFIX_', 'COVER_')):
            name, row, value = words
            rows[row].append((name, int(value)))
        elif section == 'RHS' and words[1] in rows:
            rhs[words[1]] = int(words[2])
        elif section == 'BOUNDS' and words[0] == 'FX':
            _, _, var, value = words
            if value != '0':
                raise ValueError('expected zero fixing')
            zeros.append(var)
    return rows, rhs, zeros


def generate(source, output, strengthened):
    kinds, columns, rhs = read(source)
    if 'obj' in rhs:
        raise ValueError('expected zero objective offset')
    strengthen(source, strengthened, True)
    extra_rows, extra_rhs, zero = additional_rows(strengthened)
    # strengthen() validates capacity, monotonicity, and precedence rows.
    indices = {name: tuple(map(int, name.split('_')[1:])) for name in columns}
    blocks = max(i for i, _ in indices.values()) + 1
    periods = max(t for _, t in indices.values()) + 1

    def name(var):
        i, t = indices[var]
        return f'bool2int(mined[{i},{t}])'

    def expression(terms):
        return ' + '.join(f'({coefficient}) * {name(var)}' for var, coefficient in terms)

    costs = [
        (var, int((Decimal(terms.get('obj', 0)) * SCALE).to_integral_value(rounding=ROUND_FLOOR)))
        for var, terms in columns.items()
    ]
    with output.open('w', encoding='ascii') as out:
        def emit(line):
            print(line, file=out)

        emit('predicate ortools_cumulative_opt(array[int] of var bool: present,')
        emit(' array[int] of var int: start, array[int] of var int: duration,')
        emit(' array[int] of var int: demand, var int: cap);')
        emit(f'set of int: B = 0..{blocks - 1};')
        emit(f'set of int: P = 0..{periods - 1};')
        emit(f'array[B] of var 0..{periods}: start;')
        emit('array[B,P] of var bool: mined = array2d(B,P,[start[b] <= t | b in B, t in P]);')
        emit(f'array[B] of var bool: present = array1d(B,[start[b] < {periods} | b in B]);')
        for row in kinds:
            if row.startswith('PREC_') and row.endswith('_0'):
                _, a, b, _ = row.split('_')
                emit(f'constraint start[{b}] <= start[{a}];')
        for resource in range(2):
            cap = [int(rhs[f'CAP_{resource}_{t}']) for t in range(periods)]
            if len(set(cap)) != 1:
                raise ValueError('expected constant capacity for native cumulative')
            demand = [int(columns[f'X_{b}_0'].get(f'CAP_{resource}_0', 0)) for b in range(blocks)]
            emit(f'constraint ortools_cumulative_opt(present,start,[1 | b in B],{demand},{cap[0]});')
            for t in range(periods):
                row = f'CAP_{resource}_{t}'
                terms = [(var, int(coeffs[row])) for var, coeffs in columns.items() if row in coeffs]
                emit(f'constraint {expression(terms)} <= {cap[t]};')
        for row, terms in extra_rows.items():
            emit(f'constraint {expression(terms)} <= {extra_rhs[row]};')
        for var in zero:
            b, t = indices[var]
            emit(f'constraint not mined[{b},{t}];')
        emit(f'var int: objective = {expression(costs)};')
        emit('solve minimize objective;')
        emit('output [show(start)];')
    print(f'Objective weights rounded downward at scale {SCALE}')


def verify(source, log):
    rows, columns, rhs = read(source)
    matches = re.findall(r'^start = array1d\([^,]+,\s*\[(.*?)\]\);', log.read_text(), re.M | re.S)
    if not matches:
        raise ValueError('no schedule in the FlatZinc output')
    starts = [int(x) for x in matches[-1].split(',')]
    indices = [tuple(map(int, name.split('_')[1:])) for name in columns]
    blocks = max(block for block, _ in indices) + 1
    periods = max(period for _, period in indices) + 1
    if len(starts) != blocks or any(not 0 <= start <= periods for start in starts):
        raise ValueError('schedule does not match the original block and period domains')
    totals = defaultdict(Decimal)
    for var, terms in columns.items():
        _, b, t = var.split('_')
        if starts[int(b)] <= int(t):
            for row, coef in terms.items():
                totals[row] += Decimal(coef)
    for row, kind in rows.items():
        if kind == 'L' and totals[row] > Decimal(rhs.get(row, 0)):
            raise ValueError(f'violated row {row}')
    print(f'Original MPS objective {totals["obj"]}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--strengthened', type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    if args.verify:
        verify(args.source, args.output)
    elif args.strengthened:
        generate(args.source, args.output, args.strengthened)
    else:
        parser.error('generation requires --strengthened')


if __name__ == '__main__':
    main()
