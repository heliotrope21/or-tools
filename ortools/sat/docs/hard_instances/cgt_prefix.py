"""Project the negative-objective branch of the CGT benchmark onto purchase counts."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re


@dataclass(frozen=True)
class Trade:
    date: int
    stock: str
    units: int
    price: int


def load(path):
    data = json.loads(path.read_text())
    buys, sales = [], []
    for entry in data['trades']:
        if (entry['stock'] not in data['STOCK'] or entry['trade'] not in ('Buy', 'Sell')
                or any(type(entry[key]) is not int for key in ('date', 'units', 'price'))
                or entry['units'] < 1):
            raise ValueError('invalid trade in the CGT benchmark data')
        trade = Trade(entry['date'], entry['stock'], entry['units'], entry['price'])
        (buys if entry['trade'] == 'Buy' else sales).append(trade)
    if not buys or not sales:
        raise ValueError('expected purchases and sales')
    return buys, sales


def expand(trades):
    return [trade for trade in trades for _ in range(trade.units)]


def vector(path, name):
    pattern = (rf'^{re.escape(name)} = (?:array1d\(1\.\.\d+, \[([\d, ]+)\]\)'
               r'|\[([\d, ]+)\]);$')
    matches = re.findall(pattern, path.read_text(), re.M)
    if not matches:
        raise ValueError(f'no {name} assignment in {path}')
    array = matches[-1][0] or matches[-1][1]
    return [int(n) for n in array.split(',')]


def verify_origin(buys, sales, origin):
    purchased, sold = expand(buys), expand(sales)
    if (len(origin) != len(sold) or len(set(origin)) != len(sold)
            or not all(1 <= i <= len(purchased) for i in origin)):
        raise ValueError('an origin must be specified once for every sold unit')
    discountable = undiscountable = losses = 0
    last_origin = {}
    for sale, i in zip(sold, origin, strict=True):
        buy = purchased[i - 1]
        if buy.date >= sale.date:
            raise ValueError('a purchase must predate its sale')
        key = (sale.date, sale.stock, sale.price)
        if i <= last_origin.get(key, 0):
            raise ValueError('origins must increase within identical sales')
        last_origin[key] = i
        gain = sale.price - buy.price
        if gain < 0:
            losses -= gain
        elif sale.date - buy.date >= 12:
            discountable += gain
        else:
            undiscountable += gain
    if undiscountable > losses:
        objective = discountable + 2 * (undiscountable - losses)
    elif losses - undiscountable < discountable:
        objective = discountable + undiscountable - losses
    else:
        objective = 2 * (discountable + undiscountable - losses)
    print(f'Original objective {objective}, gains {discountable} and {undiscountable}, losses {losses}')
    return objective


def write_prefix(buys, sales, incumbent, output):
    cutoff = verify_origin(buys, sales, vector(incumbent, 'origin'))
    if cutoff >= 0:
        raise ValueError('the projection requires a verified negative objective')
    units = [t.units for t in buys]
    prices = [t.price for t in buys]
    sale_units = sum(t.units for t in sales)
    sale_value = sum(t.units * t.price for t in sales)
    deadlines = sorted({sale.date for sale in sales})
    with output.open('w', encoding='ascii') as file:
        def emit(line):
            print(line, file=file)

        emit(f'set of int: Batch = 1..{len(buys)};')
        emit(f'array[Batch] of var 0..{max(units)}: take;')
        emit(f'array[Batch] of int: capacity = {units};')
        emit(f'array[Batch] of int: purchase_price = {prices};')
        emit('constraint forall(b in Batch)(take[b] <= capacity[b]);')
        emit(f'constraint sum(take) = {sale_units};')
        for date in deadlines:
            required = sum(t.units for t in sales if t.date <= date)
            eligible = [b for b, t in enumerate(buys, 1) if t.date < date]
            terms = ' + '.join(f'take[{b}]' for b in eligible) or '0'
            emit(f'constraint {terms} >= {required};')
        emit(f'var int: objective = 2 * ({sale_value} - sum(b in Batch)(purchase_price[b] * take[b]));')
        emit(f'constraint objective <= {cutoff};')
        emit('solve minimize objective;')
        emit('output [show(take)];')
    print(f'{len(buys)} purchase batches, {sale_units} sold units, {len(deadlines)} deadlines')


def recover_origin(buys, sales, counts):
    if any(not 0 <= n <= t.units for n, t in zip(counts, buys, strict=True)):
        raise ValueError('purchase counts exceed batch capacity')
    selected = []
    index = 1
    for buy, count in zip(buys, counts, strict=True):
        selected.extend((buy.date, i) for i in range(index, index + count))
        index += buy.units
    sold = expand(sales)
    sale_order = sorted(range(len(sold)), key=lambda i: sold[i].date)
    origin = [0] * len(sold)
    for (_, bought), s in zip(sorted(selected), sale_order, strict=True):
        origin[s] = bought
    identical = defaultdict(list)
    for i, sale in enumerate(sold):
        identical[sale.date, sale.stock, sale.price].append(i)
    for indices in identical.values():
        for i, bought in zip(indices, sorted(origin[i] for i in indices), strict=True):
            origin[i] = bought
    return origin


def fix_flatzinc(model, origin):
    array = re.search(r'^array \[1\.\.\d+\] of var int: origin[^=]*= \[([^]]+)\];$', model, re.M)
    solve = re.search(r'^solve .*\bminimize double_capital_gains;$', model, re.M)
    if array is None or solve is None:
        raise ValueError('expected the original CGT FlatZinc model and its origin array')
    variables = [v.strip() for v in array[1].split(',')]
    if (len(set(variables)) != len(variables)
            or not all(re.fullmatch(r'[A-Za-z_]\w*', v) for v in variables)):
        raise ValueError('expected distinct origin variable names')
    fixed = ''.join(f'constraint int_eq({v},{n});\n' for v, n in zip(variables, origin, strict=True))
    return model[:solve.start()] + fixed + model[solve.start():]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest='command', required=True)
    build = subcommands.add_parser('build')
    build.add_argument('data', type=Path)
    build.add_argument('incumbent', type=Path)
    build.add_argument('output', type=Path)
    recover = subcommands.add_parser('recover')
    recover.add_argument('data', type=Path)
    recover.add_argument('result', type=Path)
    recover.add_argument('output', type=Path)
    recover.add_argument('--original', type=Path)
    recover.add_argument('--fixed', type=Path)
    args = parser.parse_args()
    buys, sales = load(args.data)
    if args.command == 'build':
        write_prefix(buys, sales, args.incumbent, args.output)
        return
    if (args.original is None) != (args.fixed is None):
        recover.error('--original and --fixed must be supplied together')
    result = json.loads(args.result.read_text())
    if result['status'] != 'OPTIMAL' or result['objective'] != result['bound'] or result['returncode'] != 0:
        recover.error('expected a completed CP-SAT optimum of the prefix model')
    origin = recover_origin(buys, sales, vector(args.result.parent / result['log'], 'take'))
    cost = verify_origin(buys, sales, origin)
    if cost >= 0 or cost != int(result['objective']):
        raise ValueError('the reconstructed solution does not attain the negative prefix optimum')
    args.output.write_text(f'origin = {origin};\n', encoding='ascii')
    if args.fixed is not None:
        args.fixed.write_text(fix_flatzinc(args.original.read_text(), origin), encoding='ascii')


if __name__ == '__main__':
    main()
