"""Build a strongest-signal model sharing equal tower comparisons."""

from collections import defaultdict
from math import floor, gcd
from pathlib import Path
import argparse
import re

EFFECTIVE = [0] + [2 * (p - 1) ** 2 for p in range(1, 11)]


def load_data(path):
    contents = path.read_text()

    def array(name):
        return list(map(int, re.search(name+r'\s*=\s*\[([^]]+)]', contents)[1].split(',')))

    matrix = re.search(r'distance\s*=\s*\[\|(.+?)\|\];', contents, re.S)[1]
    attenuation = [
        [10000.0 / (d*d) for d in map(float, row.strip().split(','))]
        for row in matrix.split('|') if row.strip()
    ]
    capacity = array('capacity')
    demand = array('demand')
    signal = int(re.search(r'min_signal_strength\s*=\s*(\d+);', contents)[1])
    if len(demand) != len(attenuation) or any(len(row) != len(capacity) for row in attenuation):
        raise ValueError('distance matrix has unexpected dimensions')
    return attenuation, capacity, demand, signal


def read_power(log):
    pattern = r'^power = (?:array1d\(1\.\.\d+, \[([\d, ]+)\]\)|\[([\d, ]+)\]);$'
    matches = re.findall(pattern, log.read_text(), re.M)
    if not matches:
        raise ValueError(f'no power assignment found in {log}')
    return list(map(int, (matches[-1][0] or matches[-1][1]).split(',')))


def evaluate_power(attenuation, rounded, capacity, demand, signal, power):
    if len(power) != len(capacity) or any(not 1 <= p <= 10 for p in power):
        raise ValueError('invalid power assignment')
    load = [0] * len(capacity)
    assignment = []
    for h, row in enumerate(rounded):
        t = max(range(len(capacity)), key=lambda t: (row[t] * EFFECTIVE[power[t]], -t))
        if attenuation[h][t] * EFFECTIVE[power[t]] < signal:
            raise ValueError(f'handset {h + 1} violates coverage')
        load[t] += demand[h]
        assignment.append(t)
    return assignment, load


def verify_power(attenuation, rounded, capacity, demand, signal, power):
    assignment, load = evaluate_power(attenuation, rounded, capacity, demand, signal, power)
    return sum(load[t] <= capacity[t] for t in assignment)


def write_model(data_path, model_path, hint, group_scores):
    attenuation, capacity, demand, signal = load_data(data_path)
    rounded = [[floor(a+0.5) for a in r] for r in attenuation]
    towers = range(len(capacity))
    handset = range(len(demand))
    effective = EFFECTIVE
    minimum = [[next((p for p in range(1,11) if a*effective[p] >= signal),11) for a in row]
               for row in attenuation]
    required = [1] * len(capacity)
    if hint:
        score = verify_power(attenuation, rounded, capacity, demand, signal, hint)
        print(f'Validated incumbent objective {score}')
    for h in handset:
        choices = [t for t in towers if minimum[h][t] <= 10]
        if len(choices) == 1:
            t, = choices
            required[t] = max(required[t], minimum[h][t])
    by_h = defaultdict(list)
    by_t = defaultdict(list)
    shared = {}
    served_by_handset = defaultdict(list)
    attached_by_tower = defaultdict(list)
    implications = 0
    with model_path.open('w', encoding='ascii') as out:
        def emit(text):
            print(text, file=out)
        last = len(capacity) - 1
        emit(f'array[0..{last}] of var 1..10: power;')
        emit(f'array[0..{last}] of var bool: good;')
        emit(f'array[0..{last}] of var 0..162: eff;')
        emit(f'array[1..10] of int: levels = {effective[1:]};')
        for t in towers:
            emit(f'constraint eff[{t}] = levels[power[{t}]];')
            if required[t] > 1:
                emit(f'constraint power[{t}] >= {required[t]};')
        for h in handset:
            for t in towers:
                a = rounded[h][t]
                p = next((p for p in range(max(minimum[h][t],required[t]),11)
                          if all(u == t or a*effective[p] >= rounded[h][u]*effective[required[u]] + (u < t)
                                 for u in towers)),None)
                if p is None:
                    continue
                flag = f'a_{h}_{t}'
                served = f'g_{h}_{t}'
                by_h[h].append(flag)
                by_t[t].append((h,served))
                served_by_handset[h].append(served)
                attached_by_tower[t].append((h,flag))
                emit(f'var bool: {flag};')
                emit(f'var bool: {served} = {flag} /\\ good[{t}];')
                emit(f'constraint {flag} -> power[{t}] >= {p};')
                for u in towers:
                    # Reduced integer signal ratios preserve strict comparison.
                    b = rounded[h][u]
                    if u == t or a*effective[p] >= b*effective[10]+(u < t):
                        continue
                    divisor = gcd(a, b) or 1
                    ratio = (t,u,a//divisor,b//divisor,int(u < t))
                    if ratio not in shared:
                        win = f'win_{len(shared)}'
                        shared[ratio] = win
                        emit(f'var bool: {win};')
                        _,_,at,au,strict = ratio
                        emit(f'constraint {win} -> {at}*eff[{t}] >= {au}*eff[{u}]+{strict};')
                    emit(f'constraint {flag} -> {shared[ratio]};')
                    implications += 1
        if group_scores:
            emit(f'array[0..{len(demand)-1}] of var bool: connected;')
        for h in handset:
            if not by_h[h]:
                raise ValueError(f'handset {h} has no feasible strongest tower')
            attachments = ' + '.join(f'bool2int({v})' for v in by_h[h])
            emit(f'constraint {attachments} = 1;')
            if group_scores:
                connections = ' + '.join(f'bool2int({v})' for v in served_by_handset[h])
                emit(f'constraint {connections} = bool2int(connected[{h}]);')
        for t in towers:
            load_terms = [f'{demand[h]}*bool2int({v})' for h, v in by_t[t]]
            if load_terms:
                emit(f'constraint {" + ".join(load_terms)} <= {capacity[t]};')
                if group_scores:
                    attached = ' + '.join(
                        f'{demand[h]}*bool2int({v})' for h, v in attached_by_tower[t]
                    )
                    emit(f'constraint good[{t}] -> {attached} <= {capacity[t]};')
        if group_scores:
            emit(f'var 0..{len(demand)}: objective = sum(connected);')
        else:
            score_terms = [f'bool2int({v})' for t in towers for _, v in by_t[t]]
            emit(f'var int: objective = {" + ".join(score_terms)};')
        if hint:
            emit(f'constraint objective >= {score};')
            emit(f'solve :: warm_start(array1d(power), {hint}) maximize objective;')
        else:
            emit('solve maximize objective;')
    print(f'{sum(map(len,by_h.values()))} attachment choices, {len(shared)} shared comparisons, '
          f'{implications} implications')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('model', type=Path)
    parser.add_argument('--hint-log', type=Path)
    parser.add_argument('--group-scores', action='store_true')
    args = parser.parse_args()
    hint = read_power(args.hint_log) if args.hint_log else None
    write_model(args.data, args.model, hint, args.group_scores)


if __name__ == '__main__':
    main()
