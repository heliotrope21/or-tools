"""Encode strongest-signal selection by scanning active power thresholds."""

import argparse
from collections import defaultdict
from itertools import groupby
from math import floor
from pathlib import Path

from tower_shared import EFFECTIVE, load_data, read_power, verify_power


def winning_blocks(attenuation, lower, upper):
    baseline = max((strength * EFFECTIVE[lower[t]], -t)
                   for t, strength in enumerate(attenuation))
    events = sorted(
        ((strength * EFFECTIVE[p], -t, p)
         for t, strength in enumerate(attenuation)
         for p in range(lower[t], upper[t] + 1)
         if (strength * EFFECTIVE[p], -t) >= baseline),
        reverse=True,
    )
    # Consecutive events for the same tower have the same winner. Their OR
    # is the threshold for the smallest power in that block.
    return [(-tower, min(event[2] for event in block))
            for tower, block in groupby(events, key=lambda event: event[1])]


def write_model(data, rounded, output, hint, above, radius, unrestricted):
    attenuation, capacity, demand, signal = data
    towers = range(len(capacity))
    lower = [1] * len(capacity)
    upper = [10] * len(capacity)
    minimum = [[next((p for p in range(1, 11) if strength * EFFECTIVE[p] >= signal), 11)
                for strength in row] for row in attenuation]
    for row in minimum:
        covering = [t for t in towers if row[t] <= 10]
        if len(covering) == 1:
            t, = covering
            lower[t] = max(lower[t], row[t])
    if radius is not None:
        for t in towers:
            if t + 1 not in unrestricted:
                lower[t] = max(lower[t], hint[t] - radius)
                upper[t] = min(upper[t], hint[t] + radius)

    attached = defaultdict(list)
    served = defaultdict(list)
    block_count = 0
    with output.open('w', encoding='ascii') as out:
        def emit(line):
            print(line, file=out)

        emit(f'array[1..{len(capacity)}] of var 1..10: power;')
        emit(f'array[0..{len(capacity) - 1}] of var bool: good;')
        emit(f'array[0..{len(demand) - 1}] of var bool: connected;')
        for t in towers:
            for p in range(lower[t] + 1, upper[t] + 1):
                emit(f'var bool: ge_{t}_{p};')
                if p > lower[t] + 1:
                    emit(f'constraint ge_{t}_{p} -> ge_{t}_{p - 1};')
            terms = [str(lower[t])] + [f'bool2int(ge_{t}_{p})'
                                       for p in range(lower[t] + 1, upper[t] + 1)]
            emit(f'constraint power[{t + 1}] = {" + ".join(terms)};')

        for h, row in enumerate(rounded):
            groups = defaultdict(list)
            blocks = winning_blocks(row, lower, upper)
            previous = None
            for i, (t, p) in enumerate(blocks):
                active = 'true' if p <= lower[t] else f'ge_{t}_{p}'
                win = f'win_{h}_{i}'
                if previous is None:
                    emit(f'var bool: {win} = {active};')
                else:
                    # Emit gates as clauses to keep MiniZinc flattening from
                    # expanding every prefix into all preceding thresholds.
                    emit(f'var bool: {win};')
                    emit(f'constraint clause([{active}], [{win}]);')
                    emit(f'constraint clause([], [{win}, {previous}]);')
                    emit(f'constraint clause([{win}, {previous}], [{active}]);')
                groups[t].append(win)
                if i + 1 < len(blocks):
                    if previous is None:
                        previous = active
                    else:
                        prefix = f'prefix_{h}_{i}'
                        emit(f'var bool: {prefix};')
                        emit(f'constraint clause([{prefix}], [{previous}]);')
                        emit(f'constraint clause([{prefix}], [{active}]);')
                        emit(f'constraint clause([{previous}, {active}], [{prefix}]);')
                        previous = prefix
            block_count += len(blocks)
            choices = []
            service = []
            for t, winners in groups.items():
                flag = f'attach_{h}_{t}'
                emit(f'var bool: {flag} = exists([{", ".join(winners)}]);')
                if minimum[h][t] > upper[t]:
                    emit(f'constraint not {flag};')
                    continue
                if minimum[h][t] > lower[t]:
                    emit(f'constraint {flag} -> ge_{t}_{minimum[h][t]};')
                connected = f'serve_{h}_{t}'
                emit(f'var bool: {connected} = {flag} /\\ good[{t}];')
                choices.append(f'bool2int({flag})')
                service.append(f'bool2int({connected})')
                attached[t].append(f'{demand[h]} * bool2int({flag})')
                served[t].append(f'{demand[h]} * bool2int({connected})')
            emit(f'constraint {" + ".join(choices) or "0"} = 1;')
            emit(f'constraint {" + ".join(service) or "0"} = bool2int(connected[{h}]);')

        for t in towers:
            load = ' + '.join(attached[t]) or '0'
            counted_load = ' + '.join(served[t]) or '0'
            emit(f'constraint good[{t}] = ({load} <= {capacity[t]});')
            emit(f'constraint {counted_load} <= {capacity[t]};')
        emit(f'var 0..{len(demand)}: objective = sum(connected);')
        if above is not None:
            emit(f'constraint objective > {above};')
        annotation = f' :: warm_start(power, {hint})' if hint is not None else ''
        emit(f'solve{annotation} maximize objective;')
        emit('output ["power = ", show(power), ";\\n"];')
    print(f'{block_count} signal blocks, {sum(map(len, attached.values()))} attachment choices')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('output', type=Path, nargs='?')
    parser.add_argument('--hint-log', type=Path)
    parser.add_argument('--above', type=int, help='Search only for objective values above this cutoff')
    parser.add_argument('--radius', type=int, help='Limit each tower to this distance from the hint')
    parser.add_argument('--unrestricted', type=int, nargs='+', default=[], help='Tower IDs outside the window')
    args = parser.parse_args()
    if args.output is None and args.hint_log is None:
        parser.error('provide an output model or a solution log to verify')
    if args.radius is not None and (args.hint_log is None or args.radius < 0):
        parser.error('--radius requires a nonnegative distance and --hint-log')
    if args.unrestricted and args.radius is None:
        parser.error('--unrestricted requires --radius')
    data = load_data(args.data)
    attenuation, capacity, demand, signal = data
    unrestricted = set(args.unrestricted)
    if any(t < 1 or t > len(capacity) for t in unrestricted):
        parser.error('all unrestricted tower IDs must be in the power array')
    rounded = [[floor(strength + 0.5) for strength in row] for row in attenuation]
    hint = None
    if args.hint_log is not None:
        hint = read_power(args.hint_log)
        score = verify_power(attenuation, rounded, capacity, demand, signal, hint)
        print(f'Verified original objective {score}')
    if args.output is not None:
        write_model(data, rounded, args.output, hint, args.above, args.radius, unrestricted)


if __name__ == '__main__':
    main()
