"""Partition the objective cutoff by which reblock blocks are left unmined."""

import argparse
from bisect import bisect_left
from collections import defaultdict
from decimal import Decimal, localcontext
from filecmp import cmp
from functools import cache
from itertools import combinations, product
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from doon_components import write_augmented_mps
from reblock_closures import close_requirements, read, required_loads, strengthen
from reblock_cost_window import (
    by_time,
    floor_scaled,
    price_constraints,
    priced_budget,
    timeline_expression,
    write_rounded_mps,
)
from reblock_schedule import additional_rows, generate, verify


def terminal_domains(blocks, periods, priced, fixed):
    unavailable = set(priced.forbidden)
    for var in fixed:
        _, block, period = var.split('_')
        unavailable.update((int(block), t) for t in range(int(period) + 1))
    optional = [b for b in range(blocks) if (b, periods) not in unavailable]
    domains = [[t for t in range(periods) if (b, t) not in unavailable] for b in range(blocks)]
    return optional, domains


def terminal_patterns(periods, priced, optional, domains, precedences):
    accepted, rejected = [], []
    for values in product((False, True), repeat=len(optional)):
        omitted = frozenset(b for b, value in zip(optional, values) if value)
        if any(p in omitted and b not in omitted for b, p in precedences):
            continue
        conditioned = [[periods] if b in omitted else dates for b, dates in enumerate(domains)]
        if any(not dates for dates in conditioned):
            rejected.append(omitted)
            continue
        # Each block and each unavoidable precedence slack pays independently.
        lower = sum(min(priced.costs[b][t] for t in dates) for b, dates in enumerate(conditioned))
        lower += sum(cost for b, p, t, cost in priced.precedences
                     if conditioned[p][-1] <= t < conditioned[b][0])
        (accepted if lower <= priced.limit else rejected).append(omitted)
    return accepted, rejected


def write_branch(base, output, columns, last, lower, optional, selected, omitted, rejected):
    terms = defaultdict(dict)
    rhs = {'TERMINAL_OBJECTIVE_LOWER': -lower}
    for var, coeffs in columns.items():
        weight = int(coeffs['obj'])
        if weight:
            terms[var]['TERMINAL_OBJECTIVE_LOWER'] = -weight
    if selected:
        name = 'TERMINAL_PREFIX_MINED' if omitted is not None else 'TERMINAL_ALL_MINED'
        rhs[name] = -len(selected)
        for b in selected:
            terms[f'X_{b}_{last}'][name] = -1
    if omitted is not None:
        rhs['TERMINAL_FIRST_OMITTED'] = 0
        terms[f'X_{omitted}_{last}']['TERMINAL_FIRST_OMITTED'] = 1
    for i, missing in enumerate(rejected):
        name = f'TERMINAL_MASK_{i}'
        # The left side reaches its maximum exactly at this rejected mask.
        rhs[name] = len(optional) - len(missing) - 1
        for b in optional:
            terms[f'X_{b}_{last}'][name] = -1 if b in missing else 1
    write_augmented_mps(base, output, terms, rhs, dict.fromkeys(rhs, 'L'), 'rhs')


def write_exclusion_check(source, strengthened, output, last, optional, rejected, priced):
    matches = []
    for omitted in rejected:
        terms = [f'not mined[{b},{last}]' if b in omitted else f'mined[{b},{last}]'
                 for b in optional]
        matches.append('(' + ' /\\ '.join(terms) + ')')
    rows = price_constraints(priced, timeline_expression)
    rows.append('constraint ' + ' \\/ '.join(matches) + ';')
    rows.append('solve satisfy;')
    generate(source, output, strengthened, reuse_strengthened=True, objective_lines=rows)


def write_projected_exclusion(output, periods, priced, optional, domains, precedences, rejected):
    lines = [f'array[0..{len(domains)-1}] of var bool: omitted;']
    terms = []
    for b, dates in enumerate(domains):
        if b not in optional:
            lines.append(f'constraint not omitted[{b}];')
        if not dates:
            lines.append(f'constraint omitted[{b}];')
        minimum = min((priced.costs[b][t] for t in dates), default=0)
        terms.append(f'(if omitted[{b}] then {priced.costs[b][periods]} else {minimum} endif)')
    for b, p in precedences:
        lines.append(f'constraint omitted[{p}] -> omitted[{b}];')
    for b, p, t, penalty in priced.precedences:
        if domains[p] and domains[p][-1] <= t:
            forced = f'not omitted[{p}]'
            if domains[b] and domains[b][0] <= t:
                forced += f' /\\ omitted[{b}]'
            terms.append(f'{penalty} * bool2int({forced})')
    lines.append('constraint ' + ' + '.join(terms) + f' <= {priced.limit};')
    matches = []
    for mask in rejected:
        conditions = [f'omitted[{b}]' if b in mask else f'not omitted[{b}]' for b in optional]
        matches.append('(' + ' /\\ '.join(conditions) + ')')
    lines.append('constraint ' + ' \\/ '.join(matches) + ';')
    lines.append('solve satisfy;')
    output.write_text('\n'.join(lines) + '\n')


def write_insertion_splits(base, output, last, block, guaranteed_mined):
    rows, columns, rhs = read(base, allow_zero_fixing=True)
    required = {int(r.split('_')[2]) for r in rows if r.startswith(f'PREC_{block}_') and r.endswith('_0')}
    if not required <= guaranteed_mined:
        raise ValueError(f'last-period predecessors are not all guaranteed for block {block}')
    for resource in range(2):
        row = f'CAP_{resource}_{last}'
        demand = int(columns[f'X_{block}_0'].get(f'CAP_{resource}_0', 0))
        terms = defaultdict(dict)
        new_rhs = {'INSERTION_BLOCKED': -int(rhs[row]) + demand - 1}
        for var, coefficients in columns.items():
            if row in coefficients:
                terms[var]['INSERTION_BLOCKED'] = -int(coefficients[row])
        if resource == 1:
            earlier = f'CAP_0_{last}'
            first_demand = int(columns[f'X_{block}_0'].get('CAP_0_0', 0))
            new_rhs['INSERTION_RESOURCE_0_AVAILABLE'] = int(rhs[earlier]) - first_demand
            for var, coefficients in columns.items():
                if earlier in coefficients:
                    terms[var]['INSERTION_RESOURCE_0_AVAILABLE'] = int(coefficients[earlier])
        write_augmented_mps(base, output / f'omit-{block}-blocked-{resource}.mps',
                            terms, new_rhs, dict.fromkeys(new_rhs, 'L'), 'rhs')


def write_reverse_covers(base, output, blocks, periods, precedences):
    _, columns, rhs = read(base, allow_zero_fixing=True)
    successors = [1 << b for b in range(blocks)]
    for b, p in precedences:
        successors[p] |= 1 << b
    close_requirements(successors)
    demands = [[int(columns[f'X_{b}_0'].get(f'CAP_{r}_0', 0)) for b in range(blocks)] for r in range(2)]
    capacities = [[int(rhs[f'CAP_{r}_{t}']) for t in range(periods)] for r in range(2)]
    suffix = [[sum(cap[periods-k:]) for k in range(periods + 1)] for cap in capacities]

    @cache
    def periods_required(mask):
        loads = required_loads(mask, demands)
        needed = max(bisect_left(cap, load) for cap, load in zip(suffix, loads))
        if needed > periods:
            raise ValueError('a successor closure cannot fit in the all-mined horizon')
        return needed

    terms = defaultdict(dict)
    upper = {}
    for r, demand in enumerate(demands):
        for t in range(periods - 1):
            bound = suffix[r][periods - 1 - t] - sum(demand)
            if bound >= 0:
                continue
            row = f'SUFFIX_{r}_{t}'
            upper[row] = bound
            for b, weight in enumerate(demand):
                if weight:
                    terms[f'X_{b}_{t}'][row] = -weight
    suffix_rows = len(upper)
    needs = [periods_required(mask) for mask in successors]
    for b, needed in enumerate(needs):
        if needed <= 1:
            continue
        # Only needed - 1 periods remain after this date.
        date = periods - needed
        row = f'REVERSE_DEADLINE_{b}_{date}'
        upper[row] = -1
        terms[f'X_{b}_{date}'][row] = -1
    deadline_rows = sum(needed > 1 for needed in needs)
    for a, b in combinations(range(blocks), 2):
        needed = periods_required(successors[a] | successors[b])
        if needed <= max(needs[a], needs[b]):
            continue
        date = periods - needed
        row = f'REVERSE_COVER_{a}_{b}_{date}'
        upper[row] = -1
        terms[f'X_{a}_{date}'][row] = -1
        terms[f'X_{b}_{date}'][row] = -1
    write_augmented_mps(base, output, terms, upper, dict.fromkeys(upper, 'L'), 'rhs')
    print(f'All mined: {suffix_rows} suffix loads, {deadline_rows} deadlines, '
          f'{len(upper) - suffix_rows - deadline_rows} pair covers')


def verified_bound(model, result_file):
    result = json.loads(result_file.read_text())
    if result['returncode'] != 0 or result['status'] not in ('FEASIBLE', 'OPTIMAL'):
        raise ValueError('expected a completed feasible CP-SAT result')
    if not cmp(model, Path(result['instance']), shallow=False):
        raise ValueError('the bound must be from a byte-identical model')
    bound = Decimal(result['bound'])
    if bound != bound.to_integral_value():
        raise ValueError('expected an integer objective bound')
    return int(bound)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'cover_point', 'incumbent', 'prices'):
        parser.add_argument(name, type=Path)
    parser.add_argument('lower_result', type=Path, nargs='?',
                        help='Prior rounded solve; omit to derive a lower bound directly from date costs')
    parser.add_argument('output', type=Path)
    parser.add_argument('--insertion-splits', type=int, nargs='+', default=[],
                        help='Split these omission cases by which resource blocks insertion at the last period')
    parser.add_argument('--reverse-covers', action='store_true',
                        help='Strengthen the all-mined branch using successor closure and suffix capacity')
    parser.add_argument('--all-omissions', action='store_true',
                        help='Cover every first omission without removing masks by enumeration')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with localcontext(prec=60), TemporaryDirectory() as directory:
        lifted = Path(directory) / 'lifted.mps'
        strengthen(args.source, lifted, True, args.cover_point, lifted_covers=True)
        rows, columns, _ = read(args.source)
        indices = [tuple(map(int, var.split('_')[1:])) for var in columns]
        blocks = max(b for b, _ in indices) + 1
        periods = max(t for _, t in indices) + 1
        cutoff = verify(args.source, args.incumbent, True)
        costs = by_time({v: Decimal(co.get('obj', 0)) for v, co in columns.items()}, blocks, periods)
        if args.lower_result is None:
            lower = sum(min(map(floor_scaled, row)) for row in costs)
        else:
            plain = Path(directory) / 'plain.mps'
            write_rounded_mps(lifted, plain, costs, cutoff)
            lower = verified_bound(plain, args.lower_result)
        priced = priced_budget(lifted, args.prices, cutoff, blocks, periods, True)
        base = Path(directory) / 'priced.mps'
        write_rounded_mps(lifted, base, costs, cutoff, priced)
        _, rounded, _ = read(base, allow_zero_fixing=True)
        _, _, fixed = additional_rows(lifted)
        optional, domains = terminal_domains(blocks, periods, priced, fixed)
        precedences = [tuple(map(int, row.split('_')[1:3]))
                       for row in rows if row.startswith('PREC_') and row.endswith('_0')]
        if args.all_omissions:
            all_mined = True
            first_omissions, rejected = set(optional), []
        else:
            accepted, rejected = terminal_patterns(periods, priced, optional, domains, precedences)
            all_mined = frozenset() in accepted
            first_omissions = {min(mask) for mask in accepted if mask}
            print(f'{len(optional)} optional blocks, {len(accepted)} retained patterns, '
                  f'{len(rejected)} patterns rejected by the priced bound')
        if not set(args.insertion_splits) <= first_omissions:
            parser.error('every insertion split needs a retained first-omitted branch')
        if rejected:
            write_exclusion_check(args.source, lifted, args.output / 'excluded.mzn',
                                  periods - 1, optional, rejected, priced)
            write_projected_exclusion(args.output / 'excluded-projected.mzn', periods, priced,
                                      optional, domains, precedences, rejected)

        if all_mined:
            branch = args.output / 'all-mined.mps'
            write_branch(base, branch, rounded, periods - 1,
                         lower, optional, optional, None, [])
            if args.reverse_covers:
                write_reverse_covers(branch, args.output / 'all-mined-reverse.mps',
                                     blocks, periods, precedences)
        for i, block in enumerate(optional):
            if block not in first_omissions:
                continue
            excluded = [mask for mask in rejected if mask and min(mask) == block]
            branch = args.output / f'omit-{block}.mps'
            write_branch(base, branch, rounded, periods - 1,
                         lower, optional, optional[:i], block, excluded)
            print(f'First omitted block {block}')
            if block in args.insertion_splits:
                if costs[block][periods - 1] >= 0:
                    raise ValueError(f'last-period insertion does not improve the original cost for block {block}')
                guaranteed = set(range(blocks)) - set(optional[i:])
                write_insertion_splits(branch, args.output, periods - 1, block, guaranteed)


if __name__ == '__main__':
    main()
