"""Build independent lower-bound problems for the doon MPS."""

import argparse
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path

from doon_clocks import read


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
    if len(auxiliary) != len(relaxed) or obj in rhs:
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
    print(f'Aggregate lower bound is sum of the component lower bounds plus '
          f'{sum(multipliers[r] * rhs for r, rhs in effective_rhs.items())}, '
          f'divided by {SCALE}')


def augment(source, directory, output):
    new_terms = defaultdict(dict)
    new_rhs = {}
    for i in (1, 2):
        model = directory / f'doon_component{i}.mps'
        rows, columns, rhs, _, _ = read(model)
        objective, = (row for row, kind in rows.items() if kind == 'N')
        solution = json.loads((directory / f'run{i}' / 'result.json').read_text())
        if solution['status'] != 'OPTIMAL' or solution['objective'] != solution['bound']:
            raise ValueError('expected a proven component optimum')
        bound = Decimal(solution['bound'])
        if bound != int(bound):
            raise ValueError('expected an integer component optimum')
        row = f'COMPONENT_{i}'
        for variable, col in columns.items():
            if objective in col:
                new_terms[variable][row] = col[objective]
        new_rhs[row] = str(int(bound))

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
                        print(f' G {row}', file=dest)
                elif section == 'RHS':
                    for row, value in new_rhs.items():
                        print(f'    B {row} {value}', file=dest)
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
    args = parser.parse_args()
    if args.command == 'split':
        args.output.mkdir(parents=True, exist_ok=True)
        split(args.source, args.dual, args.output)
    else:
        augment(args.source, args.components, args.output)


if __name__ == '__main__':
    main()
