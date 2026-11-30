"""Test early mining choices against a restricted integer objective range."""

import argparse
from collections import defaultdict
from decimal import Decimal
from filecmp import cmp
from itertools import product
import json
from pathlib import Path
import re

from doon_components import write_augmented_mps
from reblock_closures import read
from reblock_schedule import additional_rows
from reblock_terminal import verified_bound


LOWER_ROW = 'TERMINAL_OBJECTIVE_LOWER'
UPPER_ROW = 'ROUNDED_COST_LIMIT'


def write_target(base, target, lower, upper):
    replacements = {LOWER_ROW: -lower, UPPER_ROW: upper}

    def replace(match):
        name, previous = match.groups()
        if replacements[name] > int(previous):
            raise ValueError('objective range would relax a previously certified bound')
        return f'    rhs {name} {replacements.pop(name)}'

    rows = '|'.join(replacements)
    text = re.sub(rf'^    rhs ({rows}) (-?\d+)$', replace, base.read_text(), flags=re.M)
    if replacements or lower > upper:
        raise ValueError('missing objective range rows or an empty new range')
    target.write_text(text)


def write_anchor_branches(base, directory, anchors):
    for values in product((0, 1), repeat=len(anchors)):
        bits = ''.join(map(str, values))
        terms = defaultdict(dict)
        rhs = {}
        for b, bit in zip(anchors, values):
            row = f'PREFIX_AT_ZERO_{b}'
            terms[f'X_{b}_0'][row] = -1 if bit else 1
            rhs[row] = -bit
        write_augmented_mps(base, directory / f'prefix-{bits}.mps', terms, rhs,
                            dict.fromkeys(rhs, 'L'), 'rhs')


def combine_prefix_bounds(models, logs):
    """Combine the restricted search intervals and their uncovered upper tail."""
    _, _, rhs = read(models / 'target.mps', allow_zero_fixing=True)
    lower, upper = -int(rhs[LOWER_ROW]), int(rhs[UPPER_ROW])
    bounds = [upper + 1]
    for bits in ('00', '01', '10', '11'):
        name = f'prefix-{bits}'
        answer = json.loads((logs / f'{name}-run/result.json').read_text())
        if answer['returncode'] != 0 or not cmp(models / f'{name}.mps',
                                               Path(answer['instance']), shallow=False):
            raise ValueError(f'expected a completed run of the generated {name} model')
        if answer['status'] == 'INFEASIBLE':
            continue
        if answer['status'] not in ('UNKNOWN', 'FEASIBLE', 'OPTIMAL'):
            raise ValueError(f'unexpected solver status in {name}')
        bound = lower
        if answer['bound'] is not None:
            value = Decimal(answer['bound'])
            if not lower <= value <= upper or value != value.to_integral_value():
                raise ValueError(f'integer bound outside the tested interval in {name}')
            bound = int(value)
        bounds.append(bound)
    return min(bounds)


def first_period_data(columns, rows, rhs):
    blocks = max(int(var.split('_')[1]) for var in columns) + 1
    periods = max(int(var.rsplit('_', 1)[1]) for var in columns) + 1
    predecessors = [set() for _ in range(blocks)]
    for row in rows:
        if row.startswith('PREC_') and row.endswith('_0'):
            _, block, required, _ = row.split('_')
            predecessors[int(block)].add(int(required))
    demands = [tuple(int(columns[f'X_{b}_0'].get(f'CAP_{r}_0', 0)) for r in range(2))
               for b in range(blocks)]
    capacity = [int(rhs[f'CAP_{r}_0']) for r in range(2)]
    profitable = [b for b in range(blocks)
                  if all(Decimal(columns[f'X_{b}_{t}']['obj']) < 0 for t in range(periods - 1))]
    return predecessors, demands, capacity, profitable


def eligible_blocks(profitable, demands, slack):
    return {b for b in profitable if all(d <= s for d, s in zip(demands[b], slack))}


def slack_frontier(predecessors, demands, capacity, profitable):
    frontier = []
    levels = [sorted({d[r] for d in demands}) for r in range(2)]
    for slack in product(*levels):
        if any(a <= slack[0] and b <= slack[1] for a, b, _, _ in frontier):
            continue
        eligible = eligible_blocks(profitable, demands, slack)
        forced = set()
        # Each already forced predecessor makes the next negative-cost block eligible.
        while ready := {b for b in eligible - forced if predecessors[b] <= forced}:
            forced.update(ready)
        load = tuple(sum(demands[b][r] for b in forced) for r in range(2))
        if any(a > c - s for a, c, s in zip(load, capacity, slack)):
            frontier.append((*slack, len(forced), load))
    return frontier


def linear_constraint(name, coefficients, lower, upper, enforce=None):
    enforcement = f'enforcement_literal: {enforce} ' if enforce is not None else ''
    return (f'constraints {{ name: {json.dumps(name)} {enforcement}'
            f'linear {{ vars: {list(coefficients)} coeffs: {list(coefficients.values())} '
            f'domain: [{lower}, {upper}] }} }}')


def clause(literals):
    return f'constraints {{ bool_or {{ literals: {list(literals)} }} }}'


def write_frontier_check(output, frontier, predecessors, demands, capacity, profitable):
    blocks = len(demands)
    block_vars = [f'variables {{ name: "first_{b}" domain: [0, 1] }}' for b in range(blocks)]
    selectors = range(blocks, blocks + len(frontier))
    selector_vars = [f'variables {{ name: "profile_{s}" domain: [0, 1] }}' for s in selectors]
    loads = [{b: d[r] for b, d in enumerate(demands) if d[r]} for r in range(2)]
    constraints = [clause(selectors)]
    for b, needed in enumerate(predecessors):
        for p in sorted(needed):
            constraints.append(clause([b, -p - 1]))
    for selector, (first, second, _, _) in zip(selectors, frontier):
        slack = (first, second)
        for r, cap in enumerate(capacity):
            constraints.append(linear_constraint(f'free_{selector}_{r}', loads[r], 0,
                                                 cap - slack[r], selector))
        for b in sorted(eligible_blocks(profitable, demands, slack)):
            # A move into period zero would reduce cost whenever its predecessors are there.
            guards = [-p - 1 for p in sorted(predecessors[b])]
            constraints.append(clause([-selector - 1, b, *guards]))
    output.write_text('\n'.join([*block_vars, *selector_vars, *constraints]) + '\n')


def write_native(model, output, frontier=()):
    rows, columns, rhs = read(model, allow_zero_fixing=True)
    if any(k != 'L' for row, k in rows.items() if row != 'obj') or 'obj' in rhs:
        raise ValueError('expected upper-bounded rows and a zero objective offset')
    index = {var: i for i, var in enumerate(columns)}
    coefficients = defaultdict(dict)
    for var, entries in columns.items():
        for row, amount in entries.items():
            value = int(amount)
            if value:
                coefficients[row][index[var]] = value
    objective = coefficients['obj']
    if coefficients[UPPER_ROW] != objective or coefficients[LOWER_ROW] != {
            var: -a for var, a in objective.items()}:
        raise ValueError('the objective rows must use the same integer coefficients as the objective')
    _, _, fixed = additional_rows(model)
    fixed = set(fixed)
    variables = [f'variables {{ name: {json.dumps(v)} domain: [0, {int(v not in fixed)}] }}'
                 for v in columns]
    constraints = []
    for row in rows:
        if row in ('obj', LOWER_ROW, UPPER_ROW):
            continue
        terms = coefficients[row]
        lower = sum(min(0, a) for a in terms.values())
        upper = int(rhs.get(row, 0))
        if lower > upper:
            constraints.append('constraints { bool_or {} }')
        else:
            constraints.append(linear_constraint(row, terms, lower, upper))
    literals = {}
    for first, second, _, _ in frontier:
        blockers = []
        for r, slack in enumerate((first, second)):
            if not slack:
                continue
            if (r, slack) not in literals:
                name = f'PREFIX_SLACK_{r}_LT_{slack}'
                lit = len(variables)
                literals[r, slack] = lit
                variables.append(f'variables {{ name: {json.dumps(name)} domain: [0, 1] }}')
                row = f'CAP_{r}_0'
                cap = int(rhs[row])
                terms = coefficients[row]
                constraints.append(linear_constraint(name, terms, cap - slack + 1, cap, lit))
                constraints.append(linear_constraint(name, terms, 0, cap - slack, -lit - 1))
            blockers.append(literals[r, slack])
        constraints.append(clause(blockers))
    objective_line = (f'objective {{ vars: {list(objective)} coeffs: {list(objective.values())} '
                      f'domain: [{-int(rhs[LOWER_ROW])}, {int(rhs[UPPER_ROW])}] }}')
    output.write_text('\n'.join([f'name: {json.dumps(output.stem)}', *variables, *constraints,
                                  objective_line]) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'all_mined', 'prior_result', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--upper', type=int, required=True)
    parser.add_argument('--anchors', type=int, nargs=2, required=True)
    args = parser.parse_args()
    rows, columns, rhs = read(args.source)
    model_rows, model_columns, model_rhs = read(args.all_mined, allow_zero_fixing=True)
    if (not rows.items() <= model_rows.items() or not rhs.items() <= model_rhs.items()
        or columns.keys() != model_columns.keys()
        or any({r: c for r, c in terms.items() if r != 'obj'} !=
               {r: c for r, c in model_columns[v].items() if r in rows and r != 'obj'}
               for v, terms in columns.items())):
        raise ValueError('the all-mined geometry must retain every original row and coefficient')
    if len(set(args.anchors)) != 2 or any(f'X_{b}_0' not in columns for b in args.anchors):
        parser.error('expected two distinct blocks from the original model')
    lower = verified_bound(args.all_mined, args.prior_result)
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / 'target.mps'
    write_target(args.all_mined, target, lower, args.upper)
    write_anchor_branches(target, args.output, args.anchors)
    period = first_period_data(columns, rows, rhs)
    frontier = slack_frontier(*period)
    for first, second, count, load in frontier:
        print(f'Forbidden unused capacity >= ({first}, {second}): {count} forced blocks, load {load}')
    write_native(target, args.output / 'native.pbtxt')
    write_native(target, args.output / 'native-stationary.pbtxt', frontier)
    if frontier:
        write_frontier_check(args.output / 'frontier-check.pbtxt', frontier, *period)


if __name__ == '__main__':
    main()
