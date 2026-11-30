"""Generate an exact decimal cutoff and a priced budget for reblock schedules."""

import argparse
from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR, localcontext
from filecmp import cmp
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from doon_components import write_augmented_mps
from reblock_closures import read, strengthen
from reblock_schedule import SCALE, additional_rows, generate, verify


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


def exact_objective(costs, cutoff, strict):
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
             f'constraint {timeline_expression(low)} = {digit_base} * carry + objective_tail;',
             f'var int: objective = {timeline_expression(high)} + carry;',
             f'constraint objective <= {upper_high};',
             f'constraint objective = {upper_high} -> objective_tail <= {upper_low};']
    print(f'Exact cutoff at precision {precision}, coarse scale {SCALE}, remainder base {digit_base}')
    return lines


def floor_scaled(number):
    return int((Decimal(number) * SCALE).to_integral_value(rounding=ROUND_FLOOR))


def write_rounded_mps(strengthened, output, costs, cutoff):
    rounded = [[floor_scaled(c) for c in row] for row in costs]
    weights = {f'X_{i}_{t}': a - b for i, row in enumerate(rounded)
               for t, (a, b) in enumerate(zip(row, row[1:]))}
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
    terms = defaultdict(dict, {v: {row: a} for v, a in weights.items() if a})
    write_augmented_mps(intermediate, output, terms, {row: floor_scaled(cutoff)}, {row: 'L'}, 'rhs')
    print(f'Rounded block objective at scale {SCALE}, upper cutoff {floor_scaled(cutoff)}')


def priced_budget(strengthened, response_path, cutoff, blocks, periods):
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
    lines = [f'constraint {timeline_expression(rounded)} <= {budget};']
    for b, row in enumerate(rounded):
        for t in range(earliest[b], periods + 1):
            if row[t] > budget:
                lines.append(f'constraint start[{b}] != {t};')
    print(f'Integer priced budget {budget}; common cost {offset}; excluded {len(lines)-1} mining dates')
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('strengthened', type=Path)
    parser.add_argument('cover_point', type=Path)
    parser.add_argument('incumbent', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--prices', type=Path)
    parser.add_argument('--strict', action='store_true')
    parser.add_argument('--rounded-mps', action='store_true', help='Generate the rounded per-block objective in MPS')
    args = parser.parse_args()
    if args.rounded_mps and (args.prices is not None or args.strict):
        parser.error('--rounded-mps uses an inclusive cutoff and no priced budget')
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
        if args.rounded_mps:
            write_rounded_mps(checked, args.output, costs, cutoff)
            return
        lines = exact_objective(costs, cutoff, args.strict)
        if args.prices is not None:
            lines.extend(priced_budget(checked, args.prices, cutoff, blocks, periods))
        lines.append('solve minimize objective;')
        generate(args.source, args.output, checked, reuse_strengthened=True, objective_lines=lines)


if __name__ == '__main__':
    main()
