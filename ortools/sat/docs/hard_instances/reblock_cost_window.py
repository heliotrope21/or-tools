"""Generate an exact decimal cutoff and a priced budget for reblock schedules."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal, ROUND_FLOOR, localcontext
from filecmp import cmp
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from doon_components import write_augmented_mps
from reblock_closures import read, strengthen
from reblock_schedule import SCALE, additional_rows, generate, verify


class PriceBudget(NamedTuple):
    costs: list[list[int]]
    limit: int
    forbidden: list[tuple[int, int]]
    precedences: list[tuple[int, int, int, int]]


def by_time(weights, blocks, periods):
    return [[sum(weights.get(f'X_{b}_{t}', 0) for t in range(s, periods))
             for s in range(periods + 1)] for b in range(blocks)]


def timeline_expression(table):
    # The coefficient changes telescope for start <= t, leaving the one
    # entry indexed by the selected mining period.
    terms = [str(sum(row[-1] for row in table))]
    for i, row in enumerate(table):
        for t, (entry, following) in enumerate(zip(row, row[1:])):
            if entry != following:
                terms.append(f'({entry - following} * bool2int(mined[{i},{t}]))')
    return ' + '.join(terms)


def event_expression(table):
    terms = [f'({cost} * bool2int(mine_on[{b},{t}]))'
             for b, row in enumerate(table) for t, cost in enumerate(row) if cost]
    return ' + '.join(terms) or '0'


def incumbent_dates(incumbent, blocks, periods):
    dates = [periods] * blocks
    with incumbent.open(encoding='ascii', newline='') as file:
        for var, value in csv.reader(file):
            if Decimal(value):
                _, b, t = var.split('_')
                b = int(b)
                dates[b] = min(dates[b], int(t))
    return dates


def exact_objective(costs, cutoff, strict, expression=timeline_expression):
    precision = max(len(str(SCALE)) - 1,
                    max(-Decimal(c).as_tuple().exponent for row in costs for c in row))
    exact_scale = 10**precision
    digit_base = exact_scale // SCALE
    if digit_base * 2 * len(costs) >= 1 << 62:
        raise ValueError('the sum of objective remainders exceeds the integer range')
    digits = [[divmod(int(c * exact_scale), digit_base) for c in row] for row in costs]
    high = [[q for q, _ in row] for row in digits]
    low = [[r for _, r in row] for row in digits]
    upper_high, upper_low = divmod(int(cutoff * exact_scale) - strict, digit_base)
    lines = [f'var 0..{len(costs)-1}: carry;', f'var 0..{digit_base-1}: objective_tail;',
             f'constraint {expression(low)} = {digit_base} * carry + objective_tail;',
             f'var int: objective = {expression(high)} + carry;',
             f'constraint objective <= {upper_high};',
             f'constraint objective = {upper_high} -> objective_tail <= {upper_low};']
    print(f'Exact cutoff at precision {precision}, coarse scale {SCALE}, remainder base {digit_base}')
    return lines


def floor_scaled(number):
    return int((Decimal(number) * SCALE).to_integral_value(rounding=ROUND_FLOOR))


def column_weights(costs):
    return {f'X_{i}_{t}': a - b for i, row in enumerate(costs)
            for t, (a, b) in enumerate(zip(row, row[1:]))}


def write_rounded_mps(strengthened, output, costs, cutoff, priced=None):
    rounded = [[floor_scaled(c) for c in row] for row in costs]
    weights = column_weights(rounded)
    intermediate = strengthened.with_name('rounded.mps')
    seen = set()
    section = None
    with strengthened.open(encoding='ascii') as src, intermediate.open('w', encoding='ascii') as dest:
        for line in src:
            words = line.split()
            if words and not line[0].isspace():
                section = words[0]
            if section == 'COLUMNS' and len(words) == 3 and words[1] == 'obj':
                var = words[0]
                seen.add(var)
                dest.write(f'    {var} obj {weights[var]}\n')
            else:
                dest.write(line)
    if seen != weights.keys():
        raise ValueError('expected an objective coefficient for every original mining column')
    row = 'ROUNDED_COST_LIMIT'
    rows = {row: (floor_scaled(cutoff), weights)}
    if priced:
        budget_row = column_weights(priced.costs)
        for b, p, t, penalty in priced.precedences:
            if penalty > priced.limit:
                rows[f'PRICE_TIGHT_{b}_{p}_{t}'] = (0, {f'X_{p}_{t}': 1, f'X_{b}_{t}': -1})
            else:
                budget_row[f'X_{p}_{t}'] += penalty
                budget_row[f'X_{b}_{t}'] -= penalty
        offset = sum(row[-1] for row in priced.costs)
        rows['PRICE_BUDGET'] = (priced.limit - offset, budget_row)
        periods = len(costs[0]) - 1
        for b, t in priced.forbidden:
            terms = {}
            if t != periods:
                terms[f'X_{b}_{t}'] = 1
            if t:
                terms[f'X_{b}_{t-1}'] = -1
            rows[f'PRICE_DATE_{b}_{t}'] = (-1 if t == periods else 0, terms)
    terms = defaultdict(dict)
    for row, (_, coefficients) in rows.items():
        for var, coefficient in coefficients.items():
            if coefficient:
                terms[var][row] = coefficient
    write_augmented_mps(intermediate, output, terms, {r: rhs for r, (rhs, _) in rows.items()},
                        dict.fromkeys(rows, 'L'), 'rhs')
    print(f'Rounded block objective at scale {SCALE}, upper cutoff {floor_scaled(cutoff)}')


def prune_priced_dates(costs, domains, budget, edges):
    """Bound the priced objective after conditioning on each proposed date."""
    ancestors = [set() for _ in domains]
    for block, required, period, _ in edges:
        if period == 0:
            ancestors[block].add(required)
    for intermediate in range(len(domains)):
        for required in ancestors:
            if intermediate in required:
                required.update(ancestors[intermediate])
    descendants = [{b for b, required in enumerate(ancestors) if a in required}
                   for a in range(len(domains))]
    priced = [(b, p, t, penalty) for b, p, t, penalty in edges if penalty]

    def supported(block, date):
        bounds = []
        residual = 0
        for i, choices in enumerate(domains):
            allowed = choices
            if i == block:
                allowed = [date]
            elif i in ancestors[block]:
                allowed = [t for t in choices if t <= date]
            elif i in descendants[block]:
                allowed = [t for t in choices if t >= date]
            if not allowed:
                return False
            bounds.append((allowed[0], allowed[-1]))
            residual += min(costs[i][t] for t in allowed)
        residual += sum(penalty for b, p, t, penalty in priced if bounds[p][1] <= t < bounds[b][0])
        return residual <= budget

    while True:
        reduced = [[t for t in choices if supported(b, t)] for b, choices in enumerate(domains)]
        if any(not choices for choices in reduced):
            raise ValueError('priced precedence propagation contradicts the verified cutoff')
        if reduced == domains:
            return reduced
        domains = reduced


def priced_budget(strengthened, response_path, cutoff, blocks, periods, precedence_slacks):
    rows, columns, rhs = read(strengthened, allow_zero_fixing=True)
    response = json.loads(response_path.read_text(), parse_float=Decimal)
    if response['status'] != 'MPSOLVER_OPTIMAL' or 'obj' in rhs:
        raise ValueError('expected GLOP row prices and a zero objective offset')
    if any(kind != 'L' for r, kind in rows.items() if r != 'obj'):
        raise ValueError('expected only upper-bound resource and precedence rows')
    prices = dict(zip((r for r in rows if r != 'obj'),
                      (min(0, value) for value in response['dual_value']), strict=True))
    reduced = {v: Decimal(co.get('obj', 0)) - sum(Decimal(a)*prices[r] for r, a in co.items() if r != 'obj')
               for v, co in columns.items()}
    _, _, fixed = additional_rows(strengthened)
    earliest = [0] * blocks
    for v in fixed:
        _, b, t = v.split('_')
        earliest[int(b)] = max(earliest[int(b)], int(t) + 1)
    costs = by_time(reduced, blocks, periods)
    minima = [min(row[earliest[b]:]) for b, row in enumerate(costs)]
    offset = sum(minima) + sum(Decimal(rhs.get(r, 0)) * price for r, price in prices.items())
    budget = floor_scaled(cutoff - offset)
    if budget < 0:
        raise ValueError('the priced budget contradicts a verified incumbent')

    # For feasible schedules, omitted row slack contributions are nonnegative.
    rounded = [[floor_scaled(c - minima[b]) if t >= earliest[b] else 0
                for t, c in enumerate(row)] for b, row in enumerate(costs)]
    domains = [[t for t in range(earliest[b], periods + 1) if row[t] <= budget]
               for b, row in enumerate(rounded)]
    active = []
    if precedence_slacks:
        edges = [(*map(int, row.split('_')[1:]), floor_scaled(-price))
                 for row, price in prices.items() if row.startswith('PREC_')]
        count = sum(map(len, domains))
        domains = prune_priced_dates(rounded, domains, budget, edges)
        active = [(b, p, t, penalty) for b, p, t, penalty in edges if penalty > 0]
        fixed = sum(penalty > budget for _, _, _, penalty in active)
        print(f'Priced precedences: {len(active)} weighted slacks, {fixed} tight, '
              f'{count - sum(map(len, domains))} additional dates excluded')
    forbidden = [(b, t) for b, choices in enumerate(domains)
                 for t in range(earliest[b], periods + 1) if t not in choices]
    print(f'Integer priced budget {budget}; common cost {offset}; excluded {len(forbidden)} mining dates')
    return PriceBudget(rounded, budget, forbidden, active)


def price_constraints(priced, expression):
    lines = []
    terms = [expression(priced.costs)]
    for b, p, t, penalty in priced.precedences:
        if penalty > priced.limit:
            lines.append(f'constraint mined[{p},{t}] = mined[{b},{t}];')
        else:
            terms.append(f'{penalty} * (bool2int(mined[{p},{t}]) - bool2int(mined[{b},{t}]))')
    lines.append(f'constraint {" + ".join(terms)} <= {priced.limit};')
    lines.extend(f'constraint start[{b}] != {t};' for b, t in priced.forbidden)
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('strengthened', type=Path)
    parser.add_argument('cover_point', type=Path)
    parser.add_argument('incumbent', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--prices', type=Path)
    parser.add_argument('--priced-precedences', action='store_true',
                        help='Include precedence slacks in the price budget and propagate conditional dates')
    parser.add_argument('--strict', action='store_true')
    parser.add_argument('--rounded-mps', action='store_true', help='Generate the rounded per-block objective in MPS')
    parser.add_argument('--events', action='store_true',
                        help='Express the resource loads and the objective in terms of mining dates')
    parser.add_argument('--rounded-events', action='store_true',
                        help='Use the rounded per-block MiniZinc objective with --events')
    parser.add_argument('--single-move', action='store_true',
                        help='Require that no improving single-block move is feasible')
    parser.add_argument('--hint', action='store_true', help='Provide the verified incumbent as a MiniZinc hint')
    parser.add_argument('--changes', type=int, nargs=2, metavar=('MIN', 'MAX'),
                        help='Restrict the number of blocks with a different mining date from the incumbent')
    args = parser.parse_args()
    if args.rounded_mps and (args.strict or args.events or args.hint):
        parser.error('--rounded-mps uses an inclusive cutoff without MiniZinc options')
    if (args.rounded_events or args.single_move or args.changes) and not args.events:
        parser.error('--rounded-events, --single-move, and --changes require --events')
    if args.rounded_events and args.strict:
        parser.error('--rounded-events uses an inclusive cutoff')
    if args.priced_precedences and args.prices is None:
        parser.error('--priced-precedences requires --prices')
    with localcontext(prec=60), TemporaryDirectory() as directory:
        checked = Path(directory) / 'lifted.mps'
        strengthen(args.source, checked, True, args.cover_point, lifted_covers=True)
        if not cmp(checked, args.strengthened, shallow=False):
            raise ValueError('the strengthened model must match the certified capacity cuts')
        _, columns, _ = read(args.source)
        indices = [tuple(map(int, v.split('_')[1:])) for v in columns]
        blocks = max(b for b, _ in indices) + 1
        periods = max(t for _, t in indices) + 1
        costs = by_time({v: Decimal(co.get('obj', 0)) for v, co in columns.items()}, blocks, periods)
        cutoff = verify(args.source, args.incumbent, True)
        priced = None
        if args.prices is not None:
            priced = priced_budget(checked, args.prices, cutoff, blocks, periods, args.priced_precedences)
        if args.rounded_mps:
            write_rounded_mps(checked, args.output, costs, cutoff, priced)
            return
        expression = event_expression if args.events else timeline_expression
        if args.rounded_events:
            rounded = [[floor_scaled(value) for value in row] for row in costs]
            lines = [f'var int: objective = {expression(rounded)};',
                     f'constraint objective <= {floor_scaled(cutoff)};']
        else:
            lines = exact_objective(costs, cutoff, args.strict, expression)
        if priced:
            lines.extend(price_constraints(priced, expression))
        dates = incumbent_dates(args.incumbent, blocks, periods) if args.hint or args.changes else None
        change_window = None
        if args.changes:
            lower, upper = args.changes
            if not 0 <= lower <= upper <= blocks:
                parser.error('the change interval must lie between zero and the number of blocks')
            change_window = (lower, upper, dates)
        hint = ''
        if args.hint:
            hint = f' :: warm_start(array1d(start), {dates})'
        lines.append(f'solve{hint} minimize objective;')
        generate(args.source, args.output, checked, reuse_strengthened=True, objective_lines=lines,
                 event_capacities=args.events, no_improving_moves=args.single_move, change_window=change_window)


if __name__ == '__main__':
    main()
