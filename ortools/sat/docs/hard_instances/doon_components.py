"""Build independent lower-bound problems for the doon MPS."""

import argparse
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING
from filecmp import cmp
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from doon_clocks import read, row_terms, verify


SCALE = 10000


def components(rows, columns, shared):
    parents = {row: row for row, kind in rows.items() if kind != 'N' and row not in shared}

    def find(row):
        while parents[row] != row:
            parents[row] = parents[parents[row]]
            row = parents[row]
        return row

    for column in columns.values():
        local = [row for row in column if row in parents]
        for row in local[1:]:
            parents[find(row)] = find(local[0])
    groups = defaultdict(list)
    for row in parents:
        groups[find(row)].append(row)
    return groups, find


def split(source, dual, output):
    rows, columns, rhs, bounds, integer = read(source)
    obj, = (name for name, kind in rows.items() if kind == 'N')
    shared = {f'R{i:04}' for i in range(169, 187)}
    relaxed = {f'R{i:04}' for i in range(169, 177)}
    auxiliary = [name for name in columns if name not in integer]
    if (len(auxiliary) != len(relaxed) or obj in rhs
            or any(rows.get(row) != 'E' for row in shared)):
        raise ValueError('unexpected report structure')
    effective_rhs = {name: int(rhs.get(name, '0')) for name in shared}
    lp = json.loads(dual.read_text(), parse_float=Decimal)
    multipliers = {row: int(round(y * SCALE))
                   for row, y in zip((r for r in rows if r != obj), lp['dual_value'], strict=True)
                   if row in shared}
    for variable in auxiliary:
        row, = columns[variable]
        if row not in relaxed or columns[variable][row] != '-1' or rows[row] != 'E':
            raise ValueError(f'unexpected auxiliary variable {variable}')
        domain, = bounds[variable]
        if domain[0] == 'FR':
            multipliers[row] = 0
        elif domain[0] == 'LO':
            effective_rhs[row] += int(Decimal(domain[1]).to_integral_value(rounding=ROUND_CEILING))
            multipliers[row] = max(0, multipliers[row])
        else:
            raise ValueError(f'unexpected bounds {variable}')
        del columns[variable]
    for variable, col in columns.items():
        for row in relaxed.intersection(col):
            if Decimal(col[row]) != int(Decimal(col[row])) and multipliers[row]:
                raise ValueError('rounding a resource requirement requires integral activity')

    blocks, find = components(rows, columns, shared)
    if len(blocks) != 2:
        raise ValueError('expected two components')
    work = defaultdict(dict)
    for variable, col in columns.items():
        written = {r: v for r, v in col.items() if r not in shared and r != obj}
        identities = {find(r) for r in written}
        if len(identities) != 1:
            raise ValueError(f'expected a local row for column {variable}')
        group, = identities
        c = SCALE * Decimal(col.get(obj, 0)) - sum(
            multipliers[r] * Decimal(col[r]) for r in shared.intersection(col) if multipliers[r]
        )
        if int(c) != c:
            raise ValueError(f'cannot represent cost exactly for column {variable}')
        if c:
            written[obj] = str(int(c))
        work[group][variable] = written

    for i, block in enumerate(sorted(blocks), 1):
        print(f'Component {i}: {len(blocks[block])} rows, {len(work[block])} columns')
        with (output / f'doon_component{i}.mps').open('w') as file:
            def emit(line):
                print(line, file=file)

            emit(f'NAME DOON{i}')
            emit('ROWS')
            emit(f' N {obj}')
            for row in blocks[block]:
                emit(f' {rows[row]} {row}')
            emit('COLUMNS')
            emit("    MARK0000  'MARKER'                 'INTORG'")
            for variable, terms in work[block].items():
                for row, coefficient in terms.items():
                    emit(f'    {variable} {row} {coefficient}')
            emit("    MARK0001  'MARKER'                 'INTEND'")
            emit('RHS')
            for row in blocks[block]:
                if row in rhs:
                    emit(f'    rhs {row} {rhs[row]}')
            emit('BOUNDS')
            for variable in work[block]:
                for kind, value in bounds[variable]:
                    emit(f' {kind} bnd {variable} {value}')
            emit('ENDATA')
    offset = sum(multipliers[r] * rhs for r, rhs in effective_rhs.items())
    print(f'Aggregate lower bound is sum of the component lower bounds plus '
          f'{offset}, divided by {SCALE}')
    return offset


def verified_split(source, dual, directory):
    with TemporaryDirectory() as temporary:
        recreated = Path(temporary)
        offset = split(source, dual, recreated)
        for i in (1, 2):
            name = f'doon_component{i}.mps'
            if not cmp(recreated / name, directory / name, shallow=False):
                raise ValueError(f'component model {name} does not match the certified decomposition')
    return offset


def proven_minimum(directory, index):
    model = directory / f'doon_component{index}.mps'
    solution = json.loads((directory / f'run{index}' / 'result.json').read_text())
    if (Path(solution['instance']).resolve() != model.resolve() or solution['returncode'] != 0
            or solution['status'] != 'OPTIMAL' or solution['objective'] != solution['bound']):
        raise ValueError('expected a proven component optimum')
    bound = Decimal(solution['bound'])
    if bound != int(bound):
        raise ValueError('expected an integer component optimum')
    return int(bound)


def augment(source, directory, output, dual=None, incumbent=None):
    new_terms = defaultdict(dict)
    new_rhs = {}
    kinds = {}
    lower_bounds = []
    if incumbent is not None:
        rows, columns, rhs, bounds, integers = read(source)
        original, _ = verify(rows, row_terms(columns), rhs, bounds, integers, incumbent)
        offset = verified_split(source, dual, directory)
        cutoff = int(original * SCALE)
        if cutoff != original * SCALE:
            raise ValueError('expected an exactly representable objective cutoff')
        objective, = (row for row, kind in rows.items() if kind == 'N')
        kinds['INCUMBENT_COST'] = 'L'
        new_rhs['INCUMBENT_COST'] = str(cutoff)
        for variable, col in columns.items():
            value = Decimal(col.get(objective, 0)) * SCALE
            if int(value) != value:
                raise ValueError('expected an exactly representable objective coefficient')
            if value:
                new_terms[variable]['INCUMBENT_COST'] = str(int(value))

    for i in (1, 2):
        model = directory / f'doon_component{i}.mps'
        rows, columns, rhs, _, _ = read(model)
        objective, = (row for row, kind in rows.items() if kind == 'N')
        bound = proven_minimum(directory, i)
        row = f'COMPONENT_{i}'
        kinds[row] = 'G'
        lower_bounds.append(int(bound))
        for variable, col in columns.items():
            if objective in col:
                new_terms[variable][row] = col[objective]
                if incumbent is not None:
                    new_terms[variable][f'{row}_UPPER'] = col[objective]
        new_rhs[row] = str(int(bound))
    if incumbent is not None:
        for i in (1, 2):
            row = f'COMPONENT_{i}_UPPER'
            # Shared rows imply original_cost >= offset + cost_1 + cost_2.
            # The other component's proven minimum then caps this one.
            upper = cutoff - offset - lower_bounds[2 - i]
            if upper < lower_bounds[i - 1]:
                raise ValueError('the component bounds contradict a verified incumbent')
            kinds[row] = 'L'
            new_rhs[row] = str(upper)
            print(f'Component {i} bounds: {lower_bounds[i - 1]} to {upper}')

    write_augmented_mps(source, output, new_terms, new_rhs, kinds, 'B')


def write_augmented_mps(source, output, new_terms, new_rhs, kinds, rhs_name):
    section = None
    last_column = None
    with source.open() as src, output.open('w') as dest:
        def emit_new_column():
            for row, value in new_terms.get(last_column, {}).items():
                print(f'    {last_column} {row} {value}', file=dest)

        for line in src:
            words = line.split()
            if not words or words[0].startswith('*'):
                continue
            if not line[0].isspace():
                if section == 'ROWS':
                    for row in new_rhs:
                        print(f' {kinds[row]} {row}', file=dest)
                elif section == 'RHS':
                    for row, value in new_rhs.items():
                        print(f'    {rhs_name} {row} {value}', file=dest)
                section = words[0]
            elif section == 'COLUMNS':
                column = words[0] if words[1] != "'MARKER'" else None
                if column != last_column:
                    emit_new_column()
                    last_column = column
            dest.write(line)



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='command', required=True)
    split_parser = subcommands.add_parser('split')
    split_parser.add_argument('source', type=Path)
    split_parser.add_argument('dual', type=Path)
    split_parser.add_argument('output', type=Path)
    bound_parser = subcommands.add_parser('add-bounds')
    bound_parser.add_argument('source', type=Path)
    bound_parser.add_argument('components', type=Path)
    bound_parser.add_argument('output', type=Path)
    bound_parser.add_argument('--dual', type=Path, help='LP multipliers used by split')
    bound_parser.add_argument('--incumbent', type=Path, help='Verified original solution for component upper bounds')
    args = parser.parse_args()
    if args.command == 'split':
        args.output.mkdir(parents=True, exist_ok=True)
        split(args.source, args.dual, args.output)
    else:
        if (args.dual is None) != (args.incumbent is None):
            bound_parser.error('--dual and --incumbent must be provided together')
        augment(args.source, args.components, args.output, args.dual, args.incumbent)


if __name__ == '__main__':
    main()
