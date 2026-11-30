"""Recover and check an original Doon assignment from CP-SAT Boolean choices."""

import argparse
import csv
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path
import re

from doon_clocks import read, row_terms, verify


def recover(source, log, output):
    rows, columns, rhs, bounds, integers = read(source)
    terms = row_terms(columns)
    binary = [v for v in columns if v in integers and bounds[v] == [('UP', '1')]]
    assignments = re.findall(r'^x = array1d\(1\.\.\d+, \[([^]]+)\]\);$', log.read_text(), re.M)
    if not assignments:
        raise ValueError('expected Boolean choices from CP-SAT output')
    choices = {'true': Decimal(1), 'false': Decimal(0)}
    values = {v: choices[setting.strip()]
              for v, setting in zip(binary, assignments[-1].split(','), strict=True)}

    clocks = {}
    unbounded = set()
    reports = {}
    for var, col in columns.items():
        if var in values:
            continue
        domain = {kind: Decimal(bound[0]) if bound else None for kind, *bound in bounds[var]}
        if var not in integers:
            row, = col
            if rows[row] != 'E' or col[row] != '-1' or row in reports:
                raise ValueError(f'cannot reconstruct report column {var}')
            reports[row] = var
        elif domain.keys() == {'LO', 'UP'}:
            clocks[var] = [domain['LO'], domain['UP']]
        elif domain.keys() == {'LO'} and all(rows[r] == 'L' and c == '-1' for r, c in col.items()):
            values[var] = domain['LO']
            unbounded.add(var)
        else:
            raise ValueError(f'cannot reconstruct integer column {var}')

    deferred = []
    for row, coefficients in terms.items():
        bounded_clocks = clocks.keys() & coefficients.keys()
        free_clocks = unbounded & coefficients.keys()
        if free_clocks:
            # Increasing any of these columns can satisfy a deferred row
            # without weakening any other original inequality.
            deferred.append((row, min(free_clocks)))
        elif bounded_clocks:
            var, = bounded_clocks
            sign = coefficients[var]
            if rows[row] != 'L' or sign not in (-1, 1):
                raise ValueError(f'expected one signed clock bound in row {row}')
            residual = Decimal(rhs.get(row, 0)) - sum(c * values[v] for v, c in coefficients.items()
                                                      if v != var)
            if sign == 1:
                clocks[var][1] = min(clocks[var][1], residual.to_integral_value(rounding=ROUND_FLOOR))
            else:
                clocks[var][0] = max(clocks[var][0], (-residual).to_integral_value(rounding=ROUND_CEILING))
    for var, (lower, upper) in clocks.items():
        if lower > upper:
            raise ValueError(f'Boolean choices violate the clock domain of {var}')
        values[var] = lower
    for row, var in deferred:
        activity = sum(c * values[v] for v, c in terms[row].items())
        excess = activity - Decimal(rhs.get(row, 0))
        if excess > 0:
            values[var] += excess.to_integral_value(rounding=ROUND_CEILING)
    for row, var in reports.items():
        values[var] = sum(c * values[v] for v, c in terms[row].items() if v != var) - Decimal(rhs.get(row, 0))

    with output.open('w', encoding='ascii', newline='') as file:
        writer = csv.writer(file, lineterminator='\n')
        writer.writerows((v, values[v]) for v in columns if values[v])
    return verify(rows, terms, rhs, bounds, integers, output)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('log', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--expect', type=Decimal)
    args = parser.parse_args()
    objective = recover(args.source, args.log, args.output)
    if args.expect is not None and objective != args.expect:
        raise ValueError('the original assignment does not attain the CP-SAT objective')


if __name__ == '__main__':
    main()
