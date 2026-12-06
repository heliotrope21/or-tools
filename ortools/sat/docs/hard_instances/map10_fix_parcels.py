"""Create an original map10 MPS branch by fixing selected binary parcel bounds."""

import argparse
from pathlib import Path


def write_branch(source, dest, bought, banned):
    if bought & banned or source.resolve() == dest.resolve():
        raise ValueError('branch needs disjoint decisions and a separate output')
    todo = {**dict.fromkeys(bought, 1), **dict.fromkeys(banned, 0)}
    fixed = set()
    if any(not parcel.startswith('y_') for parcel in todo):
        raise ValueError('expected original parcel variables')
    with source.open() as model, dest.open('w') as out:
        bounds = False
        for line in model:
            if not line[0].isspace():
                bounds = line.strip() == 'BOUNDS'
            if bounds and line.startswith(' '):
                kind, block, parcel, value = line.split()
                if parcel in todo:
                    if kind != 'UP' or value != '1' or parcel in fixed:
                        raise ValueError(f'unexpected bound for {parcel}')
                    line = f' FX {block:<8}  {parcel:<8}  {todo[parcel]:>12}\n'
                    fixed.add(parcel)
            out.write(line)
    if fixed != todo.keys():
        raise ValueError(f'missing parcel bounds: {todo.keys() - fixed}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--buy', nargs='*', default=[])
    parser.add_argument('--ban', nargs='*', default=[])
    args = parser.parse_args()
    write_branch(args.mps, args.output, set(args.buy), set(args.ban))
