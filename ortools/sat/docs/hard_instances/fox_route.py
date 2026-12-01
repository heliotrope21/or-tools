"""Check a foxgeesecorn_19 route and replay a cargo neighborhood in the original FlatZinc."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from fox_bank_projection import CAPACITY, POP, VALUE, SOURCE_HASH


def banks_after(loads):
    west, east = list(POP), [0, 0, 0]
    if len(loads) > 35:
        raise ValueError('too many trips')
    for t, load in enumerate(loads):
        source, destination = (west, east) if t % 2 == 0 else (east, west)
        if (len(load) != 3 or any(type(x) is not int or x < 0 or x > available
                                  for x, available in zip(load, source))
                or sum(load) > CAPACITY):
            raise ValueError(f'invalid cargo on trip {t + 1}')
        for i, x in enumerate(load):
            source[i] -= x
            destination[i] += x
        f, g, c = source
        if f and g:
            if f > g:
                source[0] -= 1
            else:
                source[1] -= f
        elif c and f:
            source[0] -= 1
            source[2] -= 1
        elif c and g:
            if g > c:
                source[1] -= 1
                source[2] -= 1
            else:
                source[2] -= g
    return west, east


def score_route(loads):
    _, east = banks_after(loads)
    return east, sum(x * v for x, v in zip(east, VALUE, strict=True))


def restrict(source, route, output, free):
    if sha256(source.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError('expected the selected original FlatZinc')
    loads = json.loads(route.read_text())
    final, score = score_route(loads)
    model = source.read_text()
    arrays = []
    for name in ('fox', 'geese', 'corn'):
        pattern = rf'array \[1\.\.35\] of var int: {name}:: output_array\(\[1\.\.35\]\) = \[([^\]]+)\]'
        variables = re.search(pattern, model)[1].split(',')
        if len(variables) != 35:
            raise ValueError(f'unexpected array length for {name}')
        arrays.append(variables)
    first, last = free
    if not (1 <= first <= last <= len(loads) or (first, last) == (1, 0)):
        raise ValueError('the free interval must select trips of the reference route')
    rows = [f'constraint int_eq(trips,{len(loads)});', f'constraint int_le({score},objective);']
    for t, load in enumerate(loads):
        if not first <= t + 1 <= last:
            rows.extend(f'constraint int_eq({variables[t]},{count});'
                        for variables, count in zip(arrays, load, strict=True))
    before, solve = model.split('\nsolve ')
    output.write_text(before + '\n' + '\n'.join(rows) + '\nsolve ' + solve)
    print(f'{len(loads)} trips, final eastern stock {final}, verified score {score}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source', 'route', 'output'):
        parser.add_argument(key, type=Path)
    parser.add_argument('--free', type=int, nargs=2, default=(1, 0), metavar=('FIRST', 'LAST'))
    args = parser.parse_args()
    restrict(args.source, args.route, args.output, args.free)
