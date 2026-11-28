"""Check that square41.mps expresses integer square placement and coverage."""

import argparse
from itertools import product
from pathlib import Path


def check(source):
    n = 41
    max_side = 37
    first_count = 40088
    first_divisor = 40125
    positions = list(product(range(1, n + 1), range(1, n + 1), range(1, max_side + 1)))
    variable_names = [f'x_{r}_{c}_{s}' for r, c, s in positions]
    variable_names += [f'y_{s}' for s in range(1, max_side + 1)]
    with source.open('rb') as file:
        line = next(file)
        assert line.startswith(b'* ENCODING')
        assert next(file).split() == [b'NAME', b'square41']
        assert next(file).strip() == b'ROWS'
        assert next(file).split() == [b'N', b'target']
        for i in range(1, 40161):
            kind, name = next(file).split()
            assert name == f'c{i}'.encode() and kind == (b'E' if i < first_divisor else b'G')
        assert next(file).strip() == b'COLUMNS'
        assert next(file).split()[-1] == b"'INTORG'"
        singleton = set()
        for r, c, s in positions:
            name = f'x_{r}_{c}_{s}'.encode()
            assert next(file).split() == [name, b'target', b'1']
            for x in range(r, min(r + s, n + 1)):
                for y in range(c, min(c + s, n + 1)):
                    var, row, val = next(file).split()
                    assert (var, row, val) == (name, f'c{(x - 1) * n + y}'.encode(), b'1')
            if r + s > n + 1 or c + s > n + 1:
                var, row, val = next(file).split()
                row = int(row[1:])
                assert var == name and val == b'1' and n * n < row < first_count
                assert row not in singleton
                singleton.add(row)
            assert next(file).split() == [name, f'c{first_count + s - 1}'.encode(), b'1']
        for s in range(1, max_side + 1):
            name = f'y_{s}'.encode()
            assert next(file).split() == [name, f'c{first_count + s - 1}'.encode(), b'-1']
            for t in range(2, 38):
                if s % t:
                    assert next(file).split() == [name, f'c{first_divisor + t - 2}'.encode(), b'1']
        assert len(singleton) == 38406
        assert next(file).split()[-1] == b"'INTEND'"
        assert next(file).strip() == b'RHS'
        for row in list(range(1, n * n + 1)) + list(range(first_divisor, 40161)):
            assert next(file).split() == [b'rhs', f'c{row}'.encode(), b'1']
        assert next(file).strip() == b'BOUNDS'
        for var in variable_names:
            kind, value = (b'UP', b'1') if var.startswith('x') else (b'LI', b'0')
            assert next(file).split() == [kind, b'bnd', var.encode(), value]
        assert next(file).strip() == b'ENDATA'
    print('Validated exact cover rows, bounds, and size counts in square41.mps')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mps", type=Path)
    check(parser.parse_args().mps)


if __name__ == "__main__":
    main()
