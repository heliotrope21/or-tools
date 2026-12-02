"""Encode strongest-signal selection by scanning active power thresholds."""

import argparse
from collections import defaultdict
from itertools import groupby
from math import floor
from pathlib import Path

from tower_shared import EFFECTIVE, evaluate_power, load_data, read_power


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


def write_model(data, rounded, output, hint, above, radius, unrestricted, *,
                target_score=None, reference_state=None, min_loss=0, min_new_overloads=0,
                outside_radius=None, min_far_towers=1):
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
        if target_score is not None:
            emit(f'constraint objective = {target_score};')
        if min_loss or min_new_overloads:
            assignment, load = reference_state
            was_good = [x <= cap for x, cap in zip(load, capacity, strict=True)]
            scored = [h for h, t in enumerate(assignment) if was_good[t]]
            if min_loss:
                keep = ', '.join(f'connected[{h}]' for h in scored)
                emit(f'constraint sum([{keep}]) <= {len(scored) - min_loss};')
                cutoff = target_score if target_score is not None else (above + 1 if above is not None else 0)
                min_gain = cutoff - len(scored) + min_loss
                if min_gain > 0:
                    gain = ', '.join(f'connected[{h}]' for h, t in enumerate(assignment) if not was_good[t])
                    emit(f'constraint sum([{gain}]) >= {min_gain};')
            if min_new_overloads:
                new_overload = ', '.join(f'not good[{t}]' for t in towers if was_good[t])
                emit(f'constraint sum([{new_overload}]) >= {min_new_overloads};')
        if outside_radius is not None:
            violations = []
            for t, p in enumerate(hint):
                if t + 1 in unrestricted:
                    continue
                if p - outside_radius > lower[t]:
                    violations.append(f'not ge_{t}_{p - outside_radius}')
                if p + outside_radius + 1 <= upper[t]:
                    violations.append(f'ge_{t}_{p + outside_radius + 1}')
            emit(f'constraint sum([{", ".join(violations)}]) >= {min_far_towers};')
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
    parser.add_argument('--target-score', type=int, help='Fix the objective to this score')
    parser.add_argument('--min-loss', type=int, default=0, help='Minimum number of lost reference handsets')
    parser.add_argument('--min-new-overloads', type=int, default=0, help='Minimum number of newly overloaded towers')
    window = parser.add_mutually_exclusive_group()
    window.add_argument('--radius', type=int, help='Limit each tower to this distance from the hint')
    window.add_argument('--outside-radius', type=int, help='Require some towers to be outside this radius')
    parser.add_argument('--min-far-towers', type=int, default=1, help='Required count for --outside-radius')
    parser.add_argument('--unrestricted', type=int, nargs='+', default=[], help='Tower IDs outside the window')
    args = parser.parse_args()
    if args.output is None and args.hint_log is None:
        parser.error('provide an output model or a solution log to verify')
    radius = args.radius if args.radius is not None else args.outside_radius
    if radius is not None and (args.hint_log is None or radius < 0):
        parser.error('a power window requires a nonnegative distance and --hint-log')
    if args.unrestricted and radius is None:
        parser.error('--unrestricted requires a power window')
    if args.min_far_towers < 1 or (args.min_far_towers != 1 and args.outside_radius is None):
        parser.error('--min-far-towers needs a positive count and --outside-radius')
    if min(args.min_loss, args.min_new_overloads) < 0 or (
        (args.min_loss or args.min_new_overloads) and args.hint_log is None
    ):
        parser.error('reference change bounds need nonnegative counts and --hint-log')
    data = load_data(args.data)
    attenuation, capacity, demand, signal = data
    if args.target_score is not None and not 0 <= args.target_score <= len(demand):
        parser.error('--target-score is outside the objective domain')
    unrestricted = set(args.unrestricted)
    if any(t < 1 or t > len(capacity) for t in unrestricted):
        parser.error('all unrestricted tower IDs must be in the power array')
    rounded = [[floor(strength + 0.5) for strength in row] for row in attenuation]
    hint = None
    reference_state = None
    if args.hint_log is not None:
        hint = read_power(args.hint_log)
        reference_state = evaluate_power(attenuation, rounded, capacity, demand, signal, hint)
        assignment, load = reference_state
        score = sum(load[t] <= capacity[t] for t in assignment)
        print(f'Verified original objective {score}')
    if args.output is not None:
        write_model(data, rounded, args.output, hint, args.above, args.radius, unrestricted,
                    target_score=args.target_score, reference_state=reference_state,
                    min_loss=args.min_loss, min_new_overloads=args.min_new_overloads,
                    outside_radius=args.outside_radius, min_far_towers=args.min_far_towers)


if __name__ == '__main__':
    main()
