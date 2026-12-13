"""Reduce a unit-cost set cover by alternating row and column dominance."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

from csched008_reformulate import read_mps


def load(source):
    senses, coefficients, rhs, bounds, integers = read_mps(source)
    obj, = (r for r, sense in senses.items() if sense == 'N')
    if (bounds.keys() != integers or integers != coefficients[obj].keys() or rhs[obj]
            or set(coefficients[obj].values()) != {1} or any(b != {'UP': 1} for b in bounds.values())):
        raise ValueError('expected binary columns with unit costs')
    rows = set()
    for r, sense in senses.items():
        if r == obj:
            continue
        if sense != 'G' or rhs[r] != 1 or set(coefficients[r].values()) != {1}:
            raise ValueError(f'unexpected row {r}')
        rows.add(frozenset(coefficients[r]))
    return rows


def reduce_cover(rows):
    forced = set()
    while True:
        units = {next(iter(row)) for row in rows if len(row) == 1}
        forced.update(units)
        rows = {row for row in rows if row.isdisjoint(units)}
        by_column = defaultdict(set)
        kept = []
        for row in sorted(rows, key=lambda r: (len(r), sorted(r))):
            if any(kept[i] <= row for v in row for i in by_column[v]):
                continue
            for v in row:
                by_column[v].add(len(kept))
            kept.append(row)
        removed = set()
        for v, incident in by_column.items():
            shortest = min(incident, key=lambda i: len(kept[i]))
            if any(incident < by_column[w] or (incident == by_column[w] and w < v)
                   for w in kept[shortest]):
                removed.add(v)
        print(len(forced), len(kept), len(by_column), len(removed))
        if not removed:
            return forced, kept
        rows = {row - removed for row in kept}


def build(source, output, hint=None):
    forced, rows = reduce_cover(load(source))
    write_cover(output, rows, forced, set(json.loads(hint.read_text())) if hint else None)


def write_cover(output, rows, forced, chosen=None):
    names = sorted(set().union(*rows))
    ids = {v: i for i, v in enumerate(names)}
    if chosen is not None:
        if not forced <= chosen <= forced | set(names) or any(row.isdisjoint(chosen) for row in rows):
            raise ValueError('invalid reduced cover hint')
    with output.open('w') as out:
        for v in names:
            print(f'variables {{ name: "{v}" domain: [0, 1] }}', file=out)
        if chosen is not None:
            values = [int(v in chosen) for v in names]
            print(f'solution_hint {{ vars: {list(ids.values())} values: {values} }}', file=out)
        for row in rows:
            print(f'constraints {{ bool_or {{ literals: {sorted(ids[v] for v in row)} }} }}', file=out)
        print(f'objective {{ vars: {list(ids.values())} coeffs: {[1]*len(ids)} offset: {len(forced)} }}', file=out)


def verify(source, report, output):
    original = load(source)
    forced, rows = reduce_cover(original)
    names = sorted(set().union(*rows))
    result = json.loads(report.read_text())
    if result['status'] not in ('FEASIBLE', 'OPTIMAL'):
        raise ValueError('missing feasible response')
    text = (report.parent / result['response']).read_text()
    bits = [int(v) for v in re.findall(r'^solution: (\d+)$', text, re.M)]
    chosen = forced | {v for v, bit in zip(names, bits, strict=True) if bit}
    if set(bits) - {0, 1} or any(row.isdisjoint(chosen) for row in original) or len(chosen) != int(result['objective']):
        raise ValueError('original cover verification failed')
    output.write_text(json.dumps(sorted(chosen)) + '\n')
    print('verified', len(chosen), 'columns covering', len(original), 'distinct rows')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify', type=Path)
    parser.add_argument('--hint', type=Path)
    args = parser.parse_args()
    if args.verify:
        verify(args.source, args.verify, args.output)
    else:
        build(args.source, args.output, args.hint)
