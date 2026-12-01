"""Encode an all-mined reblock model by choosing one date per block."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal
from filecmp import cmp
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from reblock_closures import read
from reblock_prefix import (
    LOWER_ROW,
    UPPER_ROW,
    clause,
    linear_constraint,
    write_anchor_branches,
    write_native,
    write_target,
)
from reblock_schedule import additional_rows, verify


def row_tables(columns, periods):
    rows = defaultdict(lambda: defaultdict(lambda: [0] * periods))
    for var, coefficients in columns.items():
        _, b, t = var.split('_')
        for row, value in coefficients.items():
            if int(value):
                rows[row][int(b)][int(t)] = int(value)
    # X[b,t] is one iff the chosen date is at most t.
    for terms in rows.values():
        for values in terms.values():
            for t in range(periods - 2, -1, -1):
                values[t] += values[t + 1]
    return rows


def date_domains(columns, rows, rhs, fixed, blocks, periods):
    terminal_rows = defaultdict(dict)
    for var, entries in columns.items():
        for name, coefficient in entries.items():
            if name == 'TERMINAL_ALL_MINED' or (
                    name.startswith('PRICE_DATE_') and name.endswith(f'_{periods}')):
                terminal_rows[name][var] = int(coefficient)
    certified = set()
    for row, terms in terminal_rows.items():
        if int(rhs.get(row, 0)) == -len(terms) and all(
                t == -1 and var.endswith(f'_{periods-1}') for var, t in terms.items()):
            certified.update(terms)
    if certified != {f'X_{b}_{periods-1}' for b in range(blocks)}:
        raise ValueError('the input must force every block to be mined by the last period')
    earliest = [0] * blocks
    for var in fixed:
        _, b, t = var.split('_')
        earliest[int(b)] = max(earliest[int(b)], int(t) + 1)
    domains = [list(range(earliest[b], periods)) for b in range(blocks)]
    for name, terms in rows.items():
        if name != 'obj' and len(terms) == 1:
            (b, values), = terms.items()
            upper = int(rhs.get(name, 0))
            domains[b] = [t for t in domains[b] if values[t] <= upper]
    return domains


def normalize(terms, dates, variables):
    offset, maximum = 0, 0
    result = {}
    for b, values in terms.items():
        allowed = [values[t] for t in dates[b]]
        lowest = min(allowed)
        offset += lowest
        maximum += max(allowed) - lowest
        for t, value in zip(dates[b], allowed):
            if value != lowest:
                result[variables[b][t]] = value - lowest
    return result, offset, maximum


def add_cumulative(kinds, columns, rhs, dates, index, variables, constraints, periods):
    intervals = []
    starts = []
    for b, allowed in enumerate(dates):
        domain = []
        for t in allowed:
            if domain and t == domain[-1] + 1:
                domain[-1] = t
            else:
                domain.extend((t, t))
        start = len(variables)
        starts.append(start)
        variables.append(f'variables {{ name: "start_{b}" domain: {domain} }}')
        terms = {index[b][t]: t for t in allowed if t}
        terms[start] = -1
        constraints.append(linear_constraint(f'DATE_CHANNEL_{b}', terms, 0, 0))
        intervals.append(len(constraints))
        expression = f'vars: [{start}] coeffs: [1]'
        constraints.append(f'constraints {{ interval {{ start {{ {expression} }} size {{ offset: 1 }} '
                           f'end {{ {expression} offset: 1 }} }} }}')
    for row in kinds:
        if row.startswith('PREC_') and row.endswith('_0'):
            _, b, p, _ = row.split('_')
            order = {starts[int(p)]: 1, starts[int(b)]: -1}
            constraints.append(linear_constraint(f'DATE_ORDER_{b}_{p}', order, 1 - periods, 0))
    for r in range(2):
        capacities = {int(rhs[f'CAP_{r}_{t}']) for t in range(periods)}
        if len(capacities) != 1:
            raise ValueError('native cumulative requires a constant capacity')
        active = {}
        for b, interval in enumerate(intervals):
            weight = int(columns[f'X_{b}_0'].get(f'CAP_{r}_0', 0))
            if weight:
                active[interval] = weight
        demand = ' '.join(f'demands {{ offset: {weight} }}' for weight in active.values())
        cap, = capacities
        constraints.append(f'constraints {{ cumulative {{ capacity {{ offset: {cap} }} '
                           f'intervals: {list(active)} {demand} }} }}')


def write_dates(model, output, scheduling=False):
    kinds, columns, rhs = read(model, allow_zero_fixing=True)
    if any(kind != 'L' for name, kind in kinds.items() if name != 'obj') or 'obj' in rhs:
        raise ValueError('expected upper-bounded rows and a zero objective offset')
    blocks = max(int(var.split('_')[1]) for var in columns) + 1
    periods = max(int(var.rsplit('_', 1)[1]) for var in columns) + 1
    rows = row_tables(columns, periods)
    for name in kinds:
        rows.setdefault(name, {})
    if rows[UPPER_ROW] != rows['obj'] or rows[LOWER_ROW] != {
            b: [-value for value in values] for b, values in rows['obj'].items()}:
        raise ValueError('the objective rows do not match the integer objective')
    dates = date_domains(columns, rows, rhs, additional_rows(model)[2], blocks, periods)
    if not all(dates):
        output.write_text('constraints { bool_or {} }\n')
        return
    variables = []
    index = []
    constraints = []
    for b, allowed in enumerate(dates):
        group = {}
        for t in allowed:
            group[t] = len(variables)
            variables.append(f'variables {{ name: "D_{b}_{t}" domain: [0, 1] }}')
        index.append(group)
        constraints.append(f'constraints {{ exactly_one {{ literals: {list(group.values())} }} }}')
    amo = 0
    for name, entries in rows.items():
        if name in ('obj', LOWER_ROW, UPPER_ROW):
            continue
        terms, offset, maximum = normalize(entries, dates, index)
        upper = int(rhs.get(name, 0)) - offset
        if upper < 0:
            constraints.append(clause([]))
        elif upper < maximum:
            if upper == 1 and all(value == 1 for value in terms.values()):
                constraints.append(f'constraints {{ name: {json.dumps(name)} '
                                   f'at_most_one {{ literals: {list(terms)} }} }}')
                amo += 1
            else:
                constraints.append(linear_constraint(name, terms, 0, upper))
    cost, offset, maximum = normalize(rows['obj'], dates, index)
    if max(abs(offset), abs(offset + maximum)) >= 1 << 53:
        raise ValueError('the objective cannot be reported as an exact integer')
    lower, upper = -int(rhs[LOWER_ROW]) - offset, int(rhs[UPPER_ROW]) - offset
    objective = (f'objective {{ vars: {list(cost)} coeffs: {list(cost.values())} '
                 f'offset: {offset} domain: [{lower}, {upper}] }}')
    number_of_dates = len(variables)
    if scheduling:
        add_cumulative(kinds, columns, rhs, dates, index, variables, constraints, periods)
    output.write_text('\n'.join([f'name: {json.dumps(output.stem)}', *variables, *constraints,
                                  objective]) + '\n')
    print(f'{output.name}: {number_of_dates} feasible-date literals, {amo} at-most-one constraints, '
          f'{len(constraints)} total constraints')


def inherit_native_bound(base, tested, prior_result):
    result = json.loads(prior_result.read_text())
    _, _, rhs = read(tested, allow_zero_fixing=True)
    low, high = -int(rhs[LOWER_ROW]), int(rhs[UPPER_ROW])
    with TemporaryDirectory() as folder:
        replay = Path(folder) / 'target.mps'
        write_target(base, replay, low, high)
        if not cmp(replay, tested, shallow=False):
            raise ValueError('the previous experiment must use only a changed objective interval')
        model = Path(result['instance'])
        regenerated = Path(folder) / model.name
        write_native(tested, regenerated)
        if not cmp(model, regenerated, shallow=False):
            raise ValueError('the previous experiment must use the native unpartitioned model')
    if result['returncode'] != 0 or result['status'] != 'UNKNOWN':
        raise ValueError('expected a completed native run with a remaining gap')
    bound = Decimal(result['bound'])
    response = (prior_result.parent / result['response']).read_text()
    field = re.search(r'^best_objective_bound:\s*(\S+)', response, re.M)
    if not field or bound != Decimal(field[1]) or not low <= bound <= high or bound != int(bound):
        raise ValueError('expected a verified integer bound inside the previous interval')
    return int(bound)


def checked_hint(model, solution):
    rows, columns, rhs = read(model, allow_zero_fixing=True)
    with solution.open(newline='') as stream:
        values = {var: Decimal(v) for var, v in csv.reader(stream)}
    if values.keys() != columns.keys() or any(v not in (0, 1) for v in values.values()):
        raise ValueError('a hint must provide every original binary column')
    if any(values[v] for v in additional_rows(model)[2]):
        raise ValueError('hint contradicts a fixed column')
    totals = defaultdict(int)
    dates = {}
    for var, entries in columns.items():
        if values[var]:
            _, b, t = var.split('_')
            dates[b] = min(dates.get(b, int(t)), int(t))
            for row, value in entries.items():
                totals[row] += int(value)
    if any(kind == 'L' and totals[row] > int(rhs.get(row, 0)) for row, kind in rows.items()):
        raise ValueError('the hint must satisfy the full target model')
    return values, dates


def add_hint(model, values, dates):
    text = model.read_text()
    names = re.findall(r'^variables \{ name: "([^"]+)" domain:', text, re.M)
    assignment = []
    for var in names:
        if var in values:
            assignment.append(int(values[var]))
        elif var.startswith('D_'):
            _, b, t = var.split('_')
            assignment.append(int(int(t) == dates[b]))
        else:
            assignment.append(dates[var.removeprefix('start_')])
    model.write_text(text + f'solution_hint {{ vars: {list(range(len(names)))} values: {assignment} }}\n')


def verify_native_solution(original, model, response, *, output=None):
    names = re.findall(r'^variables \{ name: "([^"]+)" domain:', model.read_text(), re.M)
    solution = list(map(int, re.findall(r'^solution:\s*(-?\d+)$', response.read_text(), re.M)))
    if len(names) != len(solution) or not names:
        raise ValueError('expected a complete native solution in model variable order')
    values = dict(zip(names, solution))
    _, columns, _ = read(original)
    if not columns.keys() <= values.keys():
        dates = {}
        for var, bit in values.items():
            if var.startswith('D_') and bit:
                _, b, t = var.split('_')
                if b in dates:
                    raise ValueError('multiple mining dates for one block')
                dates[b] = int(t)
        for var in columns:
            _, b, t = var.split('_')
            values[var] = int(dates[b] <= int(t))
        if any(values.get(f'start_{b}', t) != t for b, t in dates.items()):
            raise ValueError('a native start does not match its selected date')
    with TemporaryDirectory() as folder:
        csv_path = Path(folder) / 'solution.csv'
        with csv_path.open('w', newline='') as stream:
            csv.writer(stream).writerows((v, values[v]) for v in columns)
        cost = verify(original, csv_path, True)
        if output is not None:
            output.write_bytes(csv_path.read_bytes())
        return cost


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('all_mined', 'tested', 'prior_result', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--upper', type=int, required=True)
    parser.add_argument('--scheduling', action='store_true',
                        help='Also generate native cumulative variants of both date models')
    parser.add_argument('--hint', type=Path, help='Use a feasible CSV assignment as a hint for the unpartitioned models')
    args = parser.parse_args()
    lower = inherit_native_bound(args.all_mined, args.tested, args.prior_result)
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / 'target.mps'
    write_target(args.all_mined, target, lower, args.upper)
    write_anchor_branches(target, args.output, (29, 103))
    branch = args.output / 'prefix-01.mps'
    write_native(branch, args.output / 'native-01.pbtxt')
    write_native(target, args.output / 'native.pbtxt')
    write_dates(target, args.output / 'dates.pbtxt')
    write_dates(branch, args.output / 'dates-01.pbtxt')
    if args.scheduling:
        write_dates(target, args.output / 'dates-cumulative.pbtxt', scheduling=True)
        write_dates(branch, args.output / 'dates-01-cumulative.pbtxt', scheduling=True)
    if args.hint:
        values, dates = checked_hint(target, args.hint)
        names = ['native', 'dates']
        if args.scheduling:
            names.append('dates-cumulative')
        for name in names:
            add_hint(args.output / f'{name}.pbtxt', values, dates)


if __name__ == '__main__':
    main()
