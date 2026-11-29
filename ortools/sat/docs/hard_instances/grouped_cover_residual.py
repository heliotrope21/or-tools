"""Shift a grouped covering objective with verified costs and integer row prices."""

import argparse
from decimal import Decimal
import json
from pathlib import Path

from doon_clocks import read, row_terms, verify
from grouped_cover import coverage_rows, extract, maximum_by_group, write_mps


def write_residual(source, dual_path, incumbent, output, hint):
    original = read(source)
    rows, raw_columns, rhs, bounds, integers = original
    objective, demands, groups, owner, coverage, cost, _ = extract(*original)
    value, values = verify(rows, row_terms(raw_columns), rhs, bounds, integers, incumbent)
    picked = {v for v, x in values.items() if x}
    selected = {owner[v] for v in picked}

    response = json.loads(dual_path.read_text(), parse_float=Decimal)
    if response['status'] != 'MPSOLVER_OPTIMAL':
        raise ValueError('expected LP row prices for the original model')
    prices = {
        row: max(0, int(round(100 * price)))
        for row, price in zip((r for r in rows if r != objective), response['dual_value'], strict=True)
        if row in demands
    }
    net = {v: cost[v] - sum(prices[r] * a for r, a in col.items()) for v, col in coverage.items()}
    base = {g: min(0, min(net[v] for v in group)) for g, group in groups.items()}
    offset = sum(prices[r] * d for r, d in demands.items()) + sum(base.values())
    budget = int(100 * value) - offset
    if budget < 0:
        raise ValueError('objective shift contradicts the verified incumbent')

    residual = {v: net[v] - base[owner[v]] for v in cost}
    retained = {v for v, amount in residual.items() if amount <= budget}
    new_columns = {v: {objective: residual[v], owner[v]: 1, **dict(sorted(coverage[v].items()))}
                   for v in cost if v in retained}
    upper = dict.fromkeys(new_columns, 1)
    new_rows = {r: ('E' if prices[r] else 'G', d) for r, d in demands.items()}
    new_rows.update({g: ('E', 1) for g in groups})
    seed = dict.fromkeys(picked, 1)

    for index, group in enumerate(groups, 1):
        if -base[group] <= budget:
            name = f'GCE_{index}'
            if name in raw_columns:
                raise ValueError(f'generated column name already exists: {name}')
            new_columns[name] = {objective: -base[group], group: 1}
            upper[name] = 1
            if group not in selected:
                seed[name] = 1

    by_row = coverage_rows(demands, coverage, retained)
    for index, (row, demand) in enumerate(demands.items(), 1):
        price = prices[row]
        if not price:
            continue
        maximum = sum(maximum_by_group(by_row[row], owner).values()) - demand
        if maximum < 0:
            raise ValueError(f'coverage maxima contradict the incumbent at {row}')
        name = f'GCS_{index}'
        if name in raw_columns:
            raise ValueError(f'generated column name already exists: {name}')
        new_columns[name] = {objective: price, row: -1}
        upper[name] = min(maximum, budget // price)
        slack = sum(amount for var, amount in by_row[row].items() if var in picked) - demand
        if slack:
            seed[name] = slack

    if (not seed.keys() <= new_columns.keys()
            or any(not 0 <= x <= upper[v] for v, x in seed.items())
            or sum(new_columns[v][objective] * x for v, x in seed.items()) != budget):
        raise ValueError('the verified incumbent does not reconstruct at the shifted cost')
    cutoff_row = 'GC_BUDGET'
    if cutoff_row in rows:
        raise ValueError(f'generated row name already exists: {cutoff_row}')
    new_rows[cutoff_row] = ('L', budget)
    for col in new_columns.values():
        if col[objective]:
            col[cutoff_row] = col[objective]
    write_mps(output, 'GROUPED_COVER_RESIDUAL', objective, new_rows, new_columns, upper)
    with hint.open('w', encoding='ascii') as file:
        print(f'=obj= {budget}', file=file)
        for var in new_columns:
            if var in seed:
                print(var, seed[var], file=file)
    print(f'Cost offset (cents): {offset}')
    print(f'Residual budget {budget} cents, {len(cost) - len(retained)} fixed original columns, '
          f'{len(new_columns) - len(retained)} auxiliaries')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('dual', type=Path)
    parser.add_argument('incumbent', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('hint', type=Path)
    args = parser.parse_args()
    write_residual(args.source, args.dual, args.incumbent, args.output, args.hint)


if __name__ == '__main__':
    main()
