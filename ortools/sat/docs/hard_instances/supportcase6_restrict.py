"""Restrict supportcase6 columns using exact reduced-cost lower bounds."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal, Inexact, localcontext, ROUND_FLOOR
import json
from pathlib import Path


def read(source):
    rows = {}
    columns = defaultdict(dict)
    rhs = {}
    binary = set()
    unbounded_integer = set()
    section = None
    for line in source.open(encoding='ascii'):
        words = line.split()
        if not words or words[0].startswith('*'):
            continue
        if not line[0].isspace():
            section = words[0]
            if section not in ('NAME', 'ROWS', 'COLUMNS', 'RHS', 'BOUNDS', 'ENDATA'):
                raise ValueError(f'unsupported section {section}')
            continue
        if section == 'ROWS':
            kind, name = words
            if kind != ('N' if name == 'OBJ' else 'E') or name in rows:
                raise ValueError(f'unexpected row {name}')
            rows[name] = kind
        if section in ('COLUMNS', 'RHS') and words[1] != "'MARKER'":
            values = columns[words[0]] if section == 'COLUMNS' else rhs
            for name, value in zip(words[1::2], words[2::2], strict=True):
                if name not in rows or name in values:
                    raise ValueError(f'unrecognized or repeated entry {name}')
                values[name] = value
        if section == 'BOUNDS':
            if words[0] == 'BV' and len(words) == 3:
                binary.add(words[2])
            elif words[0] == 'LI' and words[3] == '0':
                unbounded_integer.add(words[2])
            else:
                raise ValueError(f'unsupported bound {line.strip()}')
    if binary & unbounded_integer or binary | unbounded_integer != columns.keys():
        raise ValueError('every column must have an identified bound')
    if 'OBJ' in rhs:
        raise ValueError('the objective must have zero offset')
    return rows, columns, rhs, binary, unbounded_integer


def write_mps(output, rows, columns, rhs, binary):
    with output.open('w', encoding='ascii') as file:
        def emit(value):
            print(value, file=file)

        emit(f'NAME {output.stem}')
        emit('ROWS')
        for row, kind in rows.items():
            emit(f' {kind} {row}')
        emit('COLUMNS')
        for variable, terms in columns.items():
            for row, value in terms.items():
                emit(f'    {variable} {row} {value}')
        emit('RHS')
        for row, value in rhs.items():
            emit(f'    RHS1 {row} {value}')
        emit('BOUNDS')
        for variable in columns:
            emit(f' BV BND1 {variable}' if variable in binary else f' LI BND1 {variable} 0')
        emit('ENDATA')


def count_model(source, output, fixed_count):
    rows, columns, rhs, binary, integer = read(source)
    count, = integer
    row, = columns[count]
    if rows[row] != 'E' or columns[count][row] != '1' or int(rhs.get(row, 0)) != 0:
        raise ValueError('expected the count variable to occur in exactly one equality')
    penalty = 10000
    exceptional = set()
    for variable, terms in columns.items():
        cost = Decimal(terms.get('OBJ', 0))
        if cost < 0:
            raise ValueError('objective costs must be nonnegative')
        if variable != count and row in terms:
            if terms[row] != '-1' or cost < penalty:
                raise ValueError('expected the count row to aggregate expensive Boolean columns')
            exceptional.add(variable)
    if fixed_count is None:
        for terms in columns.values():
            terms.pop('OBJ', None)
        columns[count]['OBJ'] = '1'
    else:
        del columns[count]
        rhs[row] = str(-fixed_count)
        for variable in exceptional:
            terms = columns[variable]
            terms['OBJ'] = str(Decimal(terms['OBJ']) - penalty)
        print(f'Original objective is the fixed-count objective plus {penalty * fixed_count}')
    write_mps(output, rows, columns, rhs, binary)
    print(f'Count variable {count} aggregates {len(exceptional)} expensive columns')


def restrict(source, response, output, window):
    rows, columns, rhs, binary, integer = read(source)
    lp = json.loads(response.read_text(), parse_float=Decimal)
    if lp['status'] != 'MPSOLVER_OPTIMAL':
        raise ValueError('expected an optimal LP response')
    ordered_rows = [row for row in rows if row != 'OBJ']
    dual = dict(zip(ordered_rows, map(Decimal, lp['dual_value']), strict=True))
    # The equality multipliers contribute b'y. The residual cost of each
    # binary then contributes at least min(0, c - A'y).
    limit = sum(int(rhs.get(row, 0)) * multiplier for row, multiplier in dual.items())
    kept = {}
    for (variable, terms), lp_cost in zip(columns.items(), lp['reduced_cost'], strict=True):
        cost = Decimal(terms.get('OBJ', 0)) - sum(
            dual[row] * int(coefficient) for row, coefficient in terms.items() if row != 'OBJ'
        )
        if abs(cost - lp_cost) > Decimal('1e-6'):
            raise ValueError(f'inconsistent reduced cost for {variable}')
        if variable in integer and cost < 0:
            raise ValueError(f'dual has a negative reduced cost for unbounded column {variable}')
        if variable in binary:
            limit += min(0, cost)
        if window is None or variable in integer or cost <= window:
            kept[variable] = terms
    if output is not None:
        write_mps(output, rows, kept, rhs, binary)
    print(f'Kept {len(kept)} of {len(columns)} columns')
    print(f'Certified dual lower bound {limit}')
    if window is not None:
        print(f'Every excluded assignment has objective > {limit + window}')


def check_assignment(rows, columns, rhs, binary, integer, solution):
    lhs = defaultdict(int)
    objective = Decimal(0)
    seen = set()
    selected = set()
    with solution.open(encoding='ascii', newline='') as file:
        for variable, value in csv.reader(file):
            if variable in seen or variable not in columns:
                raise ValueError(f'unrecognized or repeated assignment for {variable}')
            seen.add(variable)
            value = Decimal(value)
            if not value.is_finite() or value < 0 or value != value.to_integral_value():
                raise ValueError(f'nonintegral or negative value for {variable}')
            if variable in binary and value > 1:
                raise ValueError(f'value exceeds 1 for {variable}')
            if not value:
                continue
            selected.add(variable)
            for row, coefficient in columns[variable].items():
                if row == 'OBJ':
                    objective += value * Decimal(coefficient)
                else:
                    lhs[row] += int(value) * int(coefficient)
    # Fixed-count models substitute the aggregate count out of the LP.
    for variable in integer - seen:
        row, = columns[variable]
        if rows[row] != 'E' or columns[variable][row] != '1':
            raise ValueError(f'cannot reconstruct {variable}')
        restored = int(rhs.get(row, 0)) - lhs[row]
        if restored < 0:
            raise ValueError(f'reconstructed {variable} is negative')
        lhs[row] += restored
        print(f'Reconstructed {variable} = {restored}')
    for row, kind in rows.items():
        if kind == 'E' and lhs[row] != int(rhs.get(row, 0)):
            raise ValueError(f'equality {row} violated in the original MPS')
    return objective, selected


def audit(source, solution, output, feasibility):
    rows, columns, rhs, binary, integer = read(source)
    objective, selected = check_assignment(rows, columns, rhs, binary, integer, solution)
    if integer:
        raise ValueError('the audit requires a binary model with the count substituted out')
    rows['DIFFERENT_SUPPORT'] = 'L'
    scale = 10**8
    cutoff = (objective * scale).to_integral_value(rounding=ROUND_FLOOR)
    cost_row = 'BETTER_COST' if feasibility else 'OBJ'
    if feasibility:
        rows[cost_row] = 'L'
        rhs[cost_row] = str(cutoff)
    rhs['DIFFERENT_SUPPORT'] = str(len(selected) - 1)
    for variable, terms in columns.items():
        cost = Decimal(terms.pop('OBJ', 0))
        if cost < 0:
            raise ValueError('the support cut requires nonnegative costs')
        # Downward rounding gives a lower bound on any competing solution.
        terms[cost_row] = str((cost * scale).to_integral_value(rounding=ROUND_FLOOR))
        if variable in selected:
            terms['DIFFERENT_SUPPORT'] = '1'
    write_mps(output, rows, columns, rhs, binary)
    print(f'Integer cutoff for objective {objective}: {cutoff}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='command', required=True)
    count = subcommands.add_parser('count-model', help='Minimize or fix the expensive-column count')
    count.add_argument('mps', type=Path)
    count.add_argument('output', type=Path)
    count.add_argument('--fixed-count', type=int)
    certificate = subcommands.add_parser('certify', help='Recompute a full LP lower bound')
    certificate.add_argument('mps', type=Path)
    certificate.add_argument('lp_json', type=Path)
    reduction = subcommands.add_parser('restrict', help='Project onto low reduced-cost columns')
    reduction.add_argument('mps', type=Path)
    reduction.add_argument('lp_json', type=Path)
    reduction.add_argument('output', type=Path)
    reduction.add_argument('--window', type=Decimal, required=True)
    verification = subcommands.add_parser('verify', help='Check a CSV on the original model')
    verification.add_argument('mps', type=Path)
    verification.add_argument('solution', type=Path)
    exact = subcommands.add_parser('audit', help='Build an integer search for a better assignment')
    exact.add_argument('mps', type=Path)
    exact.add_argument('solution', type=Path)
    exact.add_argument('output', type=Path)
    exact.add_argument('--feasibility', action='store_true', help='Use the cutoff as a constraint')
    args = parser.parse_args()
    with localcontext(prec=60) as context:
        context.traps[Inexact] = True
        if args.command == 'count-model':
            count_model(args.mps, args.output, args.fixed_count)
        elif args.command == 'certify':
            restrict(args.mps, args.lp_json, None, None)
        elif args.command == 'restrict':
            if not args.window.is_finite() or args.window < 0:
                parser.error('window must be finite and nonnegative')
            restrict(args.mps, args.lp_json, args.output, args.window)
        elif args.command == 'audit':
            audit(args.mps, args.solution, args.output, args.feasibility)
        else:
            objective, _ = check_assignment(*read(args.mps), args.solution)
            print(f'Original MPS objective {objective}')


if __name__ == '__main__':
    main()
