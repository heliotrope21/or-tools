"""Bound the strict improvement problem by branching on a shared count."""

import argparse
from collections import defaultdict
from decimal import Decimal, ROUND_FLOOR
from hashlib import sha256
import json
from pathlib import Path

from doon_clocks import read, row_terms, verify
from doon_components import SCALE, proven_minimum, verified_split, write_augmented_mps


OBJECTIVE_STEP = SCALE // 10


def build(source, dual, incumbent, components, row, output):
    rows, columns, rhs, bounds, integers = read(source)
    if row not in {f'R{i:04}' for i in range(177, 187)} or rows.get(row) != 'E':
        raise ValueError('expected one of the ten shared count equalities')
    original_objective, = (r for r, kind in rows.items() if kind == 'N')
    terms = row_terms(columns)
    if any(c != 1 or bounds[v] != [('UP', '1')] or v not in integers for v, c in terms[row].items()):
        raise ValueError('expected a count of binary selections')
    if any(c * 10 != int(c * 10) for c in terms[original_objective].values()):
        raise ValueError('expected original costs on a one-decimal lattice')
    value, values = verify(rows, terms, rhs, bounds, integers, incumbent)
    offset = verified_split(source, dual, components)
    minima = [proven_minimum(components, i) for i in (1, 2)]
    upper = int(value * SCALE)
    cutoff = upper - OBJECTIVE_STEP
    local_caps = [cutoff - offset - m for m in reversed(minima)]
    models = [components / f'doon_component{i}.mps' for i in (1, 2)]
    inputs = [read(model) for model in models]
    counts = [terms[row].keys() & data[1].keys() for data in inputs]
    if counts[0] & counts[1] or counts[0] | counts[1] != terms[row].keys():
        raise ValueError('the component columns must partition the shared count')
    total = int(rhs[row])
    center = int(sum(values[v] for v in counts[0]))
    if not 0 <= center <= total:
        raise ValueError('incumbent is outside the shared count domain')
    intervals = [(0, center - 1), (center, center), (center + 1, total)]
    output.mkdir(parents=True, exist_ok=True)
    plan = {'row': row, 'total': total, 'offset': offset, 'minima': minima, 'upper': upper,
            'strict_cutoff': cutoff, 'local_caps': local_caps, 'branches': []}
    for lo, hi in intervals:
        if lo > hi:
            continue
        filenames = []
        for i, (a, b) in enumerate(((lo, hi), (total - hi, total - lo))):
            local_rows, local_columns, _, _, _ = inputs[i]
            objective, = (r for r, kind in local_rows.items() if kind == 'N')
            new_terms = defaultdict(dict)
            for v, col in local_columns.items():
                if objective in col:
                    new_terms[v]['DOON_PART_BUDGET'] = col[objective]
                if v in counts[i]:
                    new_terms[v].update(DOON_ALLOC_LO='1', DOON_ALLOC_HI='1')
            limits = {'DOON_PART_BUDGET': local_caps[i], 'DOON_ALLOC_LO': a, 'DOON_ALLOC_HI': b}
            if limits.keys() & local_rows.keys():
                raise ValueError('generated component row name already exists')
            name = f'{row}_{lo}_{hi}_part{i + 1}.mps'
            write_augmented_mps(models[i], output / name, new_terms, limits,
                                {'DOON_PART_BUDGET': 'L', 'DOON_ALLOC_LO': 'G', 'DOON_ALLOC_HI': 'L'}, 'rhs')
            filenames.append(name)
        hashes = [sha256((output / name).read_bytes()).hexdigest() for name in filenames]
        plan['branches'].append({'range': [lo, hi], 'models': filenames, 'hashes': hashes})
    (output / 'plan.json').write_text(json.dumps(plan, indent=2) + '\n', encoding='ascii')
    print(f'{row} counts for part 1: {center} of {total}; local cost caps {local_caps}; strict cutoff {cutoff}')


def summarize(directory):
    plan = json.loads((directory / 'plan.json').read_text())
    surviving = [plan['upper']]
    next_count = 0
    for branch in plan['branches']:
        lo, hi = branch['range']
        if lo != next_count or not lo <= hi <= plan['total'] or len(branch['models']) != 2:
            raise ValueError('expected a partition of the shared count with two local models per range')
        next_count = hi + 1
        minima = plan['minima'][:]
        infeasible = False
        for i, (name, digest) in enumerate(zip(branch['models'], branch['hashes'], strict=True)):
            model = directory / name
            if sha256(model.read_bytes()).hexdigest() != digest:
                raise ValueError(f'component model changed after generation: {model}')
            result = json.loads((directory / model.stem / 'result.json').read_text())
            if Path(result['instance']).resolve() != model.resolve() or result['returncode'] != 0:
                raise ValueError(f'expected a completed run of {model}')
            if result['status'] == 'INFEASIBLE':
                infeasible = True
            elif result['status'] not in ('OPTIMAL', 'FEASIBLE', 'UNKNOWN'):
                raise ValueError(f'unexpected solve status for {model}')
            elif result['bound'] is not None:
                minimum = int(Decimal(result['bound']).to_integral_value(rounding=ROUND_FLOOR))
                minima[i] = max(minima[i], minimum)
        lower = plan['offset'] + sum(minima)
        if infeasible or lower > plan['strict_cutoff']:
            print(f'{plan["row"]} part 1 in [{lo},{hi}]: excluded from strict improvements')
        else:
            surviving.append(-(-lower // OBJECTIVE_STEP) * OBJECTIVE_STEP)
            print(f'{plan["row"]} part 1 in [{lo},{hi}]: lower bound {Decimal(lower) / SCALE}')
    if next_count != plan['total'] + 1:
        raise ValueError('the ranges do not cover the entire shared count')
    print(f'Combined original-objective lower bound {Decimal(min(surviving)) / SCALE}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    make = sub.add_parser('build')
    make.add_argument('source', type=Path)
    make.add_argument('dual', type=Path)
    make.add_argument('incumbent', type=Path)
    make.add_argument('components', type=Path)
    make.add_argument('row')
    make.add_argument('output', type=Path)
    report = sub.add_parser('summarize')
    report.add_argument('directory', type=Path)
    args = parser.parse_args()
    if args.command == 'build':
        build(args.source, args.dual, args.incumbent, args.components, args.row, args.output)
    else:
        summarize(args.directory)


if __name__ == '__main__':
    main()
