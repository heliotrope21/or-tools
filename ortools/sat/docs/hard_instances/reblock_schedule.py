"""Expose reblock's mine-by-time columns as one optional task per block."""

import argparse
from collections import defaultdict
import csv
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
        elif section == 'COLUMNS' and words[1].startswith(('PREFIX_', 'COVER_', 'COVER3_', 'LCOVER_')):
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


def single_move_constraints(columns, precedences, demand, capacity, periods, change_window):
    predecessors = defaultdict(list)
    successors = defaultdict(list)
    for block, required in precedences:
        predecessors[block].append(required)
        successors[required].append(block)
    for b in range(len(demand[0])):
        weights = [Decimal(columns[f'X_{b}_{t}'].get('obj', 0)) for t in range(periods)]
        earlier = all(weight < 0 for weight in weights)
        later = all(weight > 0 for weight in weights)
        if not earlier and not later:
            continue
        targets = range(periods) if earlier else range(1, periods + 1)
        for t in targets:
            # An optimum must have a reason why the improving move is blocked.
            if earlier:
                conditions = [f'mined[{b},{t}]']
                conditions.extend(f'not mined[{p},{t}]' for p in predecessors[b])
            else:
                conditions = [f'not mined[{b},{t-1}]']
                conditions.extend(f'mined[{s},{t-1}]' for s in successors[b])
            if t < periods:
                conditions.extend(f'load[{r},{t}] > {capacity[r] - loads[b]}'
                                  for r, loads in enumerate(demand) if loads[b])
            if change_window:
                lower, upper, dates = change_window
                # Returning to the reference date removes one change. Moving
                # away from that date adds one, if it was still unchanged.
                if t == dates[b] and lower > 0:
                    conditions.append(f'changes = {lower}')
                elif t != dates[b] and upper < len(dates):
                    conditions.append(f'changes = {upper} /\\ mine_on[{b},{dates[b]}]')
            yield 'constraint ' + ' \\/ '.join(f'({condition})' for condition in conditions) + ';'


def generate(source, output, strengthened, *, reuse_strengthened=False, objective_lines=None,
             event_capacities=False, no_improving_moves=False, change_window=None):
    if (no_improving_moves or change_window) and not event_capacities:
        raise ValueError('move constraints require mining date indicators')
    kinds, columns, rhs = read(source)
    if 'obj' in rhs:
        raise ValueError('expected zero objective offset')
    if not reuse_strengthened:
        strengthen(source, strengthened, True)
    extra_rows, extra_rhs, zero = additional_rows(strengthened)
    # strengthen() validates capacity, monotonicity, and precedence rows.
    indices = {name: tuple(map(int, name.split('_')[1:])) for name in columns}
    blocks = max(i for i, _ in indices.values()) + 1
    periods = max(t for _, t in indices.values()) + 1
    precedences = [tuple(map(int, row.split('_')[1:3])) for row in kinds
                   if row.startswith('PREC_') and row.endswith('_0')]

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
        if event_capacities:
            emit(f'set of int: D = 0..{periods};')
            emit('array[B,D] of var bool: mine_on = array2d(B,D,[start[b] = t | b in B, t in D]);')
            emit('constraint forall(b in B)(sum(t in D)(bool2int(mine_on[b,t])) = 1);')
            emit('constraint forall(b in B)(mine_on[b,0] = mined[b,0]);')
            emit('constraint forall(b in B, t in 1..max(P))('
                 'bool2int(mined[b,t]) = bool2int(mined[b,t-1]) + bool2int(mine_on[b,t]));')
            emit(f'constraint forall(b in B)(mine_on[b,{periods}] = not mined[b,{periods-1}]);')
            emit('array[0..1,P] of var int: load;')
            if change_window:
                lower, upper, dates = change_window
                emit(f'array[B] of int: reference = array1d(B, {dates});')
                emit(f'var {lower}..{upper}: changes = '
                     'sum(b in B)(bool2int(not mine_on[b,reference[b]]));')
        for a, b in precedences:
            emit(f'constraint start[{b}] <= start[{a}];')
        demands = []
        capacities = []
        for resource in range(2):
            cap = [int(rhs[f'CAP_{resource}_{t}']) for t in range(periods)]
            if len(set(cap)) != 1:
                raise ValueError('expected constant capacity for native cumulative')
            demand = [int(columns[f'X_{b}_0'].get(f'CAP_{resource}_0', 0)) for b in range(blocks)]
            demands.append(demand)
            capacities.append(cap[0])
            emit(f'constraint ortools_cumulative_opt(present,start,[1 | b in B],{demand},{cap[0]});')
            for t in range(periods):
                if event_capacities:
                    terms = ' + '.join(f'{weight} * bool2int(mine_on[{b},{t}])'
                                       for b, weight in enumerate(demand) if weight) or '0'
                    emit(f'constraint load[{resource},{t}] = {terms};')
                    emit(f'constraint load[{resource},{t}] <= {cap[t]};')
                else:
                    row = f'CAP_{resource}_{t}'
                    terms = [(var, int(coeffs[row])) for var, coeffs in columns.items() if row in coeffs]
                    emit(f'constraint {expression(terms)} <= {cap[t]};')
        if no_improving_moves:
            for line in single_move_constraints(columns, precedences, demands, capacities, periods,
                                                change_window):
                emit(line)
        for row, terms in extra_rows.items():
            emit(f'constraint {expression(terms)} <= {extra_rhs[row]};')
        for var in zero:
            b, t = indices[var]
            emit(f'constraint not mined[{b},{t}];')
        if objective_lines is None:
            emit(f'var int: objective = {expression(costs)};')
            emit('solve minimize objective;')
        else:
            for line in objective_lines:
                emit(line)
        emit('output [show(start)];')
    if objective_lines is None:
        print(f'Objective weights rounded downward at scale {SCALE}')


def verify(source, solution, is_csv):
    rows, columns, rhs = read(source)
    if is_csv:
        with solution.open(encoding='ascii', newline='') as file:
            values = {name: Decimal(value) for name, value in csv.reader(file)}
        if values.keys() != columns.keys() or any(value not in (0, 1) for value in values.values()):
            raise ValueError('CSV must assign a Boolean value to every column')
    else:
        matches = re.findall(
            r'^(?:start|X_INTRODUCED_\d+_) = array1d\([^,]+,\s*\[([\d,\s]+)\]\);$',
            solution.read_text(),
            re.M,
        )
        if not matches:
            raise ValueError('no schedule in the FlatZinc output')
        starts = [int(x) for x in matches[-1].split(',')]
        indices = {name: tuple(map(int, name.split('_')[1:])) for name in columns}
        blocks = max(block for block, _ in indices.values()) + 1
        periods = max(period for _, period in indices.values()) + 1
        if len(starts) != blocks or any(not 0 <= start <= periods for start in starts):
            raise ValueError('schedule does not match the original block and period domains')
        values = {name: starts[block] <= period for name, (block, period) in indices.items()}
    totals = defaultdict(Decimal)
    for var, terms in columns.items():
        if values[var]:
            for row, coef in terms.items():
                totals[row] += Decimal(coef)
    for row, kind in rows.items():
        if kind == 'L' and totals[row] > Decimal(rhs.get(row, 0)):
            raise ValueError(f'violated row {row}')
    print(f'Original MPS objective {totals["obj"]}')
    return totals['obj']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--strengthened', type=Path)
    verification = parser.add_mutually_exclusive_group()
    verification.add_argument('--verify', action='store_true', help='Check a FlatZinc output log')
    verification.add_argument('--verify-csv', action='store_true', help='Check a solver CSV')
    args = parser.parse_args()
    if args.verify or args.verify_csv:
        verify(args.source, args.output, args.verify_csv)
    elif args.strengthened:
        generate(args.source, args.output, args.strengthened)
    else:
        parser.error('generation requires --strengthened')


if __name__ == '__main__':
    main()
