"""Expose discounted prefix values with an exact integer objective residual."""

import argparse
from collections import defaultdict
from decimal import Decimal, localcontext
from filecmp import cmp
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from reblock_closures import read
from reblock_dates import checked_hint, date_domains, row_tables
from reblock_prefix import LOWER_ROW, UPPER_ROW, linear_constraint, write_native
from reblock_schedule import additional_rows
from reblock_terminal import write_reverse_covers


def factors(original, blocks, periods):
    _, columns, _ = read(original)
    with localcontext(prec=60):
        first = [Decimal(columns[f'X_{b}_0']['obj']) for b in range(blocks)]
        reference = max(range(blocks), key=lambda b: abs(first[b]))
        if not first[reference]:
            raise ValueError('the discount model needs a nonzero first-period coefficient')
        factors = [round(10000 * Decimal(columns[f'X_{reference}_{t}']['obj']) / first[reference])
                   for t in range(periods)]
    if min(factors) <= 0:
        raise ValueError('the prefix factors must be positive')
    return [round(value) for value in first], factors


def projected_rows(rows, columns, rhs, expected):
    lines = []
    using = defaultdict(dict)
    for var, coefficients in columns.items():
        for row, amount in coefficients.items():
            if int(amount):
                using[row][var] = int(amount)
    for row in rows:
        terms = using[row]
        if row == 'obj' or not terms or not terms.keys() <= expected.keys():
            continue
        coefficients = {expected[var]: a for var, a in terms.items()}
        low = sum(min(a, 0) for a in coefficients.values())
        high = int(rhs.get(row, 0))
        if high < low:
            lines.append('constraints { bool_or {} }')
        else:
            lines.append(linear_constraint(row, coefficients, low, high))
    return lines


def prefix_model(filename, rows, columns, rhs, dates, values, time):
    lines = [f'name: "discount-prefix-{time}"']
    for b, available in enumerate(dates):
        lower = int(available[-1] <= time)
        upper = int(available[0] <= time)
        lines.append(f'variables {{ name: "prefix_{b}" domain: [{lower}, {upper}] }}')
    expected = {f'X_{b}_{time}': b for b in range(len(dates))}
    lines.extend(projected_rows(rows, columns, rhs, expected))
    costs = {b: v for b, v in enumerate(values) if v}
    lines.append(f'objective {{ vars: {list(costs)} coeffs: {list(costs.values())} }}')
    filename.write_text('\n'.join(lines) + '\n')


def window_model(filename, rows, columns, rhs, dates, values, weights, start):
    lines = [f'name: "discount-window-{start}"']
    expected = {}
    cost = {}
    for t in range(start, start + 2):
        for b, allowed in enumerate(dates):
            var = f'X_{b}_{t}'
            index = len(expected)
            expected[var] = index
            lower, upper = int(allowed[-1] <= t), int(allowed[0] <= t)
            lines.append(f'variables {{ name: "{var}" domain: [{lower}, {upper}] }}')
            if values[b]:
                cost[index] = values[b] * weights[t]
    lines.extend(projected_rows(rows, columns, rhs, expected))
    lines.append(f'objective {{ vars: {list(cost)} coeffs: {list(cost.values())} }}')
    filename.write_text('\n'.join(lines) + '\n')


def prepare(original, target, output, windows=False):
    rows, columns, rhs = read(target, allow_zero_fixing=True)
    blocks = max(int(v.split('_')[1]) for v in columns) + 1
    periods = max(int(v.rsplit('_', 1)[1]) for v in columns) + 1
    original_rows, original_columns, original_rhs = read(original)
    if (original_columns.keys() != columns.keys() or not original_rows.items() <= rows.items()
            or not original_rhs.items() <= rhs.items()
            or any({r: c for r, c in terms.items() if r != 'obj'} !=
                   {r: c for r, c in columns[v].items() if r in original_rows and r != 'obj'}
                   for v, terms in original_columns.items())):
        raise ValueError('the target must retain the original scheduling rows')
    # Check the all-mined assumption before deriving successor deadlines.
    date_domains(columns, row_tables(columns, periods), rhs, additional_rows(target)[2],
                 blocks, periods)
    graph = [tuple(map(int, row.split('_')[1:3])) for row in rows
             if row.startswith('PREC_') and row.endswith('_0')]
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as directory:
        reverse = Path(directory) / 'reverse.mps'
        write_reverse_covers(target, reverse, blocks, periods, graph)
        reverse_rows, reverse_columns, reverse_rhs = read(reverse, allow_zero_fixing=True)
        dates = date_domains(reverse_columns, row_tables(reverse_columns, periods), reverse_rhs,
                             additional_rows(reverse)[2], blocks, periods)
        if not all(dates):
            raise ValueError('the all-mined scheduling domains must be nonempty')
        values, weights = factors(original, blocks, periods)
        for t in range(periods - 1):
            prefix_model(output / f'prefix-{t}.pbtxt', reverse_rows, reverse_columns,
                         reverse_rhs, dates, values, t)
        if windows:
            for t in range(periods - 2):
                window_model(output / f'window-{t}.pbtxt', reverse_rows, reverse_columns,
                             reverse_rhs, dates, values, weights, t)
    return columns, rhs, dates, values, weights


def verified_integer_bound(expected, report, minimum, maximum):
    result = json.loads(report.read_text())
    valid_codes = {'OPTIMAL': 10, 'FEASIBLE': 10, 'UNKNOWN': 0}
    if (result['status'] not in valid_codes or result['returncode'] != valid_codes[result['status']]
            or not cmp(expected, Path(result['instance']), shallow=False)):
        raise ValueError('expected a completed solve of the regenerated model')
    if result['bound'] is None:
        return minimum
    bound = Decimal(result['bound'])
    content = (report.parent / result['response']).read_text()
    field = re.search(r'^best_objective_bound:\s*(\S+)', content, re.M)
    if not field or bound != Decimal(field[1]) or not minimum <= bound <= maximum or bound != int(bound):
        raise ValueError('expected an integer bound in its activity range')
    return int(bound)


def score_domains(audit, logs, dates, values, hint_dates, periods, box_bounds):
    scores = []
    for t in range(periods):
        value = sum(values[b] for b in range(len(dates)) if hint_dates[str(b)] <= t)
        lower = sum(v for b, v in enumerate(values) if dates[b][-1] <= t
                    or (dates[b][0] <= t and v < 0))
        upper = sum(v for b, v in enumerate(values) if dates[b][-1] <= t
                    or (dates[b][0] <= t and v > 0))
        if t < periods - 1 and not box_bounds:
            lower = verified_integer_bound(audit / f'prefix-{t}.pbtxt',
                                            logs / f'prefix-{t}-run/result.json', lower, upper)
        if not lower <= value <= upper:
            raise ValueError('the original checked schedule must obey every prefix bound')
        print(f'Prefix {t}: [{lower}, {upper}]')
        scores.append((lower, upper, value))
    return scores


def write_factor_model(target, output, audit, logs, solution, columns, rhs, dates, values, weights,
                       *, box_bounds=False, prefix_cuts=False, window_logs=None):
    write_native(target, output)
    lines = output.read_text().splitlines()
    index = {name: i for i, name in enumerate(columns)}
    periods = len(weights)
    hint_values, hint_dates = checked_hint(target, solution)
    hint = [int(hint_values[v]) for v in columns]
    scores = score_domains(audit, logs, dates, values, hint_dates, periods, box_bounds)
    if prefix_cuts:
        for t, (lower, upper, _) in enumerate(scores[:-1]):
            terms = {index[f'X_{b}_{t}']: v for b, v in enumerate(values) if v}
            lines.append(linear_constraint(f'PREFIX_VALUE_BOUND_{t}', terms, lower, upper))
        lines.append(f'solution_hint {{ vars: {list(range(len(hint)))} values: {hint} }}')
        output.write_text('\n'.join(lines) + '\n')
        return
    lines = [line for line in lines if not line.startswith('objective {')]
    obj = {}
    residual, residual_bounds = {}, [0, 0]
    for b, allowed in enumerate(dates):
        difference = [int(columns[f'X_{b}_{t}']['obj']) - values[b] * weights[t]
                      for t in range(periods)]
        for t, delta in enumerate(difference):
            if delta:
                residual[index[f'X_{b}_{t}']] = delta
        date_costs = [sum(difference[t:]) for t in allowed]
        residual_bounds[0] += min(date_costs)
        residual_bounds[1] += max(date_costs)
    print(f'Exact residual domain {residual_bounds}, discount factors {weights}')
    for t, (weight, (lower, upper, value)) in enumerate(zip(weights, scores, strict=True)):
        score = len(hint)
        hint.append(value)
        obj[score] = weight
        lines.append(f'variables {{ name: "prefix_value_{t}" domain: [{lower}, {upper}] }}')
        terms = {index[f'X_{b}_{t}']: v for b, v in enumerate(values) if v}
        terms[score] = -1
        lines.append(linear_constraint(f'PREFIX_VALUE_{t}', terms, 0, 0))
    residue = len(hint)
    hint.append(sum(delta * hint[i] for i, delta in residual.items()))
    obj[residue] = 1
    lines.append(f'variables {{ name: "discount_residual" domain: {residual_bounds} }}')
    residual[residue] = -1
    lines.append(linear_constraint('DISCOUNT_RESIDUAL', residual, 0, 0))
    if window_logs is not None:
        boxes = score_domains(audit, logs, dates, values, hint_dates, periods, True)
        for t in range(periods - 2):
            periods_in_window = (t, t + 1)
            lower = sum(weights[i] * scores[i][0] for i in periods_in_window)
            upper = sum(weights[i] * scores[i][1] for i in periods_in_window)
            box_lower = sum(weights[i] * boxes[i][0] for i in periods_in_window)
            bound = verified_integer_bound(audit / f'window-{t}.pbtxt',
                                            window_logs / f'window-{t}-run/result.json', box_lower, upper)
            if bound > lower:
                hint_cost = sum(weights[i] * scores[i][2] for i in periods_in_window)
                if hint_cost < bound:
                    raise ValueError('the checked schedule must obey every window bound')
                print(f'Window {t}..{t+1}: joint lower bound {bound}, independent lower bound {lower}')
                terms = {len(columns) + i: weights[i] for i in periods_in_window}
                lines.append(linear_constraint(f'JOINT_PREFIX_{t}', terms, bound, upper))
    lower, upper = -int(rhs[LOWER_ROW]), int(rhs[UPPER_ROW])
    lines.append(f'objective {{ vars: {list(obj)} coeffs: {list(obj.values())} domain: [{lower}, {upper}] }}')
    lines.append(f'solution_hint {{ vars: {list(range(len(hint)))} values: {hint} }}')
    output.write_text('\n'.join(lines) + '\n')


def tighten_window_model(model, output, prior_model, prior_result):
    before = prior_model.read_text().splitlines()[1:]
    text = model.read_text()
    without_windows = [line for line in text.splitlines()[1:]
                       if not line.startswith('constraints { name: "JOINT_PREFIX_')]
    if before != without_windows:
        raise ValueError('the window model must retain the previous model and objective')
    match = re.search(r'^objective \{.*domain: \[(-?\d+), (-?\d+)\] \}$', text, re.M)
    if not match:
        raise ValueError('expected the exact objective interval')
    lower = verified_integer_bound(prior_model, prior_result, int(match[1]), int(match[2]))
    output.write_text(text[:match.start(1)] + str(lower) + text[match.end(1):])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('original', 'target', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--logs', type=Path, help='Prefix subproblem results for the exact factor model')
    parser.add_argument('--hint', type=Path)
    parser.add_argument('--windows', action='store_true', help='Also generate adjacent-prefix subproblems')
    parser.add_argument('--window-logs', type=Path, help='Use proved adjacent-prefix bounds in the factor model')
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument('--box-bounds', action='store_true',
                         help='Use the exact factor model with only independent activity bounds')
    variant.add_argument('--prefix-cuts', action='store_true',
                         help='Keep the direct objective and add the proved prefix bounds as rows')
    args = parser.parse_args()
    if (args.logs is None) != (args.hint is None):
        parser.error('the factor model requires both --logs and --hint')
    if args.logs is None and (args.box_bounds or args.prefix_cuts):
        parser.error('select a factor variant when generating the full target model')
    if args.window_logs is not None and (args.logs is None or args.box_bounds or args.prefix_cuts):
        parser.error('window results require the factor model with proved prefix bounds')
    if args.logs is None:
        prepare(args.original, args.target, args.output, windows=args.windows)
    else:
        with TemporaryDirectory() as directory:
            checked = Path(directory)
            data = prepare(args.original, args.target, checked, windows=args.window_logs is not None)
            write_factor_model(args.target, args.output, checked, args.logs, args.hint, *data,
                               box_bounds=args.box_bounds, prefix_cuts=args.prefix_cuts,
                               window_logs=args.window_logs)


if __name__ == '__main__':
    main()
