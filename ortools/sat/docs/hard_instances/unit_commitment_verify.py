"""Transfer a CP-SAT unit schedule and verify it in the original benchmark."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from types import SimpleNamespace


def data_from(path):
    text = re.sub(r'%[^\n]*', '', path.read_text())

    def values(name):
        value = re.search(rf'\b{name}\s*=\s*(.*?);', text, re.S)[1].strip()
        if value.startswith('[|'):
            return [tuple(map(int, re.findall(r'-?\d+', row))) for row in value[2:-2].split('|')]
        if value.startswith('['):
            return tuple(map(int, re.findall(r'-?\d+', value)))
        return int(value)

    names = ('time_horizon', 'num_of_generators', 'num_of_loads', 'gen_min', 'gen_max',
             'init_commitment', 'demand', 'dispatch_cost', 'startup_cost', 'shutdown_cost',
             'shed_cost', 'max_ramp_rate', 'min_down', 'max_num_start')
    data = SimpleNamespace(**{name: values(name) for name in names})
    data.cap = max(max(row) for row in data.gen_max)
    data.flexible = [g for g in range(data.num_of_generators)
                     if data.startup_cost[g] == data.shutdown_cost[g] == data.min_down[g] == 0
                     and data.max_num_start[g] >= data.time_horizon - 1
                     and data.max_ramp_rate[g] >= max(data.gen_max[g])
                     and set(data.gen_min[g]) <= {0, 1} and not any(data.dispatch_cost[g])]
    data.managed = [g for g in range(data.num_of_generators) if g not in data.flexible]
    return data


def matrix(values, rows, hours):
    if len(values) != rows * hours:
        raise ValueError('unexpected schedule dimensions')
    return [values[i:i+hours] for i in range(0, len(values), hours)]


def verify(data, active, power, shed):
    h = data.time_horizon
    for field, rows in ((active, data.num_of_generators), (power, data.num_of_generators),
                        (shed, data.num_of_loads)):
        if len(field) != rows or any(len(row) != h or any(type(x) is not int for x in row)
                                    for row in field):
            raise ValueError('expected one integer schedule value per hour and row')
    cost = 0
    for g in range(data.num_of_generators):
        if active[g][0] != data.init_commitment[g] or set(active[g]) - {0, 1}:
            raise ValueError(f'invalid commitment for unit {g + 1}')
        starts = 0
        for t in range(h):
            on = active[g][t]
            if not data.gen_min[g][t] * on <= power[g][t] <= data.gen_max[g][t] * on:
                raise ValueError(f'dispatch capacity violated by unit {g + 1} at period {t + 1}')
            cost += power[g][t] * data.dispatch_cost[g][t]
            if t == 0:
                continue
            up, down = on > active[g][t-1], on < active[g][t-1]
            starts += up
            cost += up * data.startup_cost[g] + down * data.shutdown_cost[g]
            delta = power[g][t] - power[g][t-1]
            if (not up and delta > data.max_ramp_rate[g]
                    or not down and delta < -data.max_ramp_rate[g]):
                raise ValueError(f'ramp violated by unit {g + 1} at period {t + 1}')
            if down and any(active[g][t+1:t+1+data.min_down[g]]):
                raise ValueError(f'downtime violated by unit {g + 1} at period {t + 1}')
        if starts > data.max_num_start[g]:
            raise ValueError(f'too many starts for unit {g + 1}')
    for t in range(h):
        remaining = 0
        for l in range(data.num_of_loads):
            if not 0 <= shed[l][t] <= min(data.demand[l][t], data.cap):
                raise ValueError(f'invalid shedding for load {l + 1} at period {t + 1}')
            cost += shed[l][t] * data.shed_cost[l]
            remaining += data.demand[l][t] - shed[l][t]
        if sum(row[t] for row in power) != remaining:
            raise ValueError(f'power balance violated at period {t + 1}')
    return cost


def arrays(model):
    pattern = r'^array \[[^]]+\] of var (bool|int): (\w+)([^=]*)= \[([^]]*)\];$'
    return {m[2]: (m[1], 'output_array' in m[3], m[4].split(','))
            for m in re.finditer(pattern, model, re.M)}


def original_arrays(model):
    declared = arrays(model)
    solve = re.search(r'^solve .*minimize obj;$', model, re.M)[0]
    searched = re.findall(r'(?:bool|int)_search\((\w+),', solve)
    if len(searched) != 5:
        raise ValueError('expected five original search annotations')
    result = []
    for i in (0, 4, 3):  # commitment, generation, loss of load
        kind, _, variables = declared[searched[i]]
        name, = (name for name, field in declared.items() if field == (kind, True, variables))
        result.append(name)
    return result


def hull_arrays(model, count):
    declared = arrays(model)
    result = []
    for kind in ('bool', 'int'):
        name, = (name for name, (domain, output, variables) in declared.items()
                 if domain == kind and output and len(variables) == count
                 and name not in ('flexible_output', 'unserved'))
        result.append(name)
    return result + ['flexible_output', 'unserved']


def solution(result_path, names):
    result = json.loads(result_path.read_text())
    if result['status'] not in ('FEASIBLE', 'OPTIMAL') or result['returncode'] != 0:
        raise ValueError('expected a completed CP-SAT run with a solution')
    log = (result_path.parent / result['log']).read_text()
    values = []
    for name in names:
        matches = re.findall(rf'^{name} = array1d\(1\.\.\d+, \[([^]]*)\]\);$', log, re.M)
        if not matches:
            raise ValueError(f'missing output array {name}')
        values.append([int({'true': '1', 'false': '0'}.get(x.strip(), x)) for x in matches[-1].split(',')])
    return int(result['objective']), values


def warm_schedule(data, hulls, schedule, reported):
    n, h = data.num_of_generators, data.time_horizon
    active, power, shed = schedule
    cost = verify(data, active, power, shed)
    if cost != reported:
        raise ValueError('original schedule does not match the reported objective')
    print(f'Original model schedule verified at {cost}')
    families = defaultdict(list)
    profiles = ('gen_min', 'gen_max', 'dispatch_cost', 'init_commitment', 'startup_cost',
                'shutdown_cost', 'max_ramp_rate', 'min_down', 'max_num_start')
    for g in data.managed:
        if data.max_num_start[g] <= 1:
            families[tuple(getattr(data, field)[g] for field in profiles)].append(g)
    order = list(range(n))
    for group in families.values():
        ranked = sorted(group, key=lambda g: next((t for t in range(1, h)
                                                  if active[g][t] > active[g][t-1]), h))
        for g, source in zip(group, ranked, strict=True):
            order[g] = source
    values = [[active[order[g]][t] for g in data.managed for t in range(h)],
              [power[order[g]][t] for g in data.managed for t in range(h)],
              [sum(power[g][t] for g in data.flexible) for t in range(h)], list(map(sum, zip(*shed)))]
    declared = arrays(hulls)
    annotations = []
    for name, vector in zip(hull_arrays(hulls, len(data.managed) * h), values, strict=True):
        references = {var: value for var, value in zip(declared[name][2], vector, strict=True)
                      if re.fullmatch(r'[A-Za-z_]\w*', var)}
        annotations.append(f':: warm_start([{",".join(references)}],{list(references.values())}) ')
    cutoff = f'constraint int_le(objective,{cost});\n'
    model, count = re.subn(r'^solve\s+minimize objective;$', cutoff + 'solve ' + ''.join(annotations)
                           + 'minimize objective;', hulls, flags=re.M)
    if count != 1:
        raise ValueError('expected one solve statement minimizing the reformulated objective')
    return model


def warm(data, original, original_result, hulls):
    reported, (a, p, s) = solution(original_result, original_arrays(original))
    n, h = data.num_of_generators, data.time_horizon
    schedule = matrix(a, n, h), matrix(p, n, h), matrix(s, data.num_of_loads, h)
    return warm_schedule(data, hulls, schedule, reported)


def recover(data, hulls, hulls_result):
    n, h = data.num_of_generators, data.time_horizon
    reported, (a, p, free, unserved) = solution(hulls_result, hull_arrays(hulls, len(data.managed) * h))
    if len(free) != h or len(unserved) != h:
        raise ValueError('expected one generation and one shedding total per period')
    active = [[0] * h for _ in range(n)]
    power = [[0] * h for _ in range(n)]
    shed = [[0] * h for _ in range(data.num_of_loads)]
    for g, av, pv in zip(data.managed, matrix(a, len(data.managed), h),
                         matrix(p, len(data.managed), h), strict=True):
        active[g], power[g] = av, pv
    load_order = sorted(range(data.num_of_loads), key=lambda l: data.shed_cost[l])
    for t, (flexible_output, loss) in enumerate(zip(free, unserved, strict=True)):
        flexible_output -= sum(data.gen_min[g][t] * data.init_commitment[g]
                               for g in data.flexible if t == 0)
        for g in data.flexible:
            available = data.init_commitment[g] if t == 0 else 1
            lower = available * data.gen_min[g][t] if t == 0 else 0
            extra = min(flexible_output, available * data.gen_max[g][t] - lower)
            flexible_output -= extra
            power[g][t] = lower + extra
            active[g][t] = data.init_commitment[g] if t == 0 else int(power[g][t] > 0)
        for l in load_order:
            shed[l][t] = min(loss, data.demand[l][t], data.cap)
            loss -= shed[l][t]
        if flexible_output or loss:
            raise ValueError('could not distribute flexible generation or shedding')
    cost = verify(data, active, power, shed)
    if cost > reported:
        raise ValueError('recovered schedule is more expensive than the reported solution')
    print(f'Recovered original schedule costs {cost} (reduced model reported {reported})')
    return active, power, shed


def fix_original(original, schedule):
    declared = arrays(original)
    constraints = []
    for name, field in zip(original_arrays(original), schedule, strict=True):
        kind, _, variables = declared[name]
        values = [value for row in field for value in row]
        for var, value in zip(variables, values, strict=True):
            literal = str(bool(value)).lower() if kind == 'bool' else str(value)
            constraints.append(f'constraint {kind}_eq({var},{literal});\n')
    start = re.search(r'^solve ', original, re.M).start()
    return original[:start] + ''.join(constraints) + original[start:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('warm', 'seed', 'verify'):
        mode = sub.add_parser(name)
        mode.add_argument('data', type=Path)
        mode.add_argument('model', type=Path, help='Reformulated FlatZinc model')
        if name == 'seed':
            mode.add_argument('schedule', type=Path)
            mode.add_argument('output', type=Path)
        else:
            mode.add_argument('result', type=Path)
            if name == 'warm':
                mode.add_argument('original', type=Path)
                mode.add_argument('output', type=Path)
            else:
                mode.add_argument('--original', type=Path)
                mode.add_argument('--fixed', type=Path)
                mode.add_argument('--save-schedule', type=Path)
    args = parser.parse_args()
    data = data_from(args.data)
    hulls = args.model.read_text()
    if args.command == 'warm':
        args.output.write_text(warm(data, args.original.read_text(), args.result, hulls), encoding='ascii')
    elif args.command == 'seed':
        saved = json.loads(args.schedule.read_text())
        schedule = saved['commitment'], saved['generation'], saved['loss_of_load']
        args.output.write_text(warm_schedule(data, hulls, schedule, saved['objective']), encoding='ascii')
    else:
        if (args.original is None) != (args.fixed is None):
            parser.error('--original and --fixed must be supplied together')
        schedule = recover(data, hulls, args.result)
        if args.fixed is not None:
            args.fixed.write_text(fix_original(args.original.read_text(), schedule), encoding='ascii')
        if args.save_schedule is not None:
            # Keep one period-by-period row per line in the saved schedule.
            fields = [f'  "objective": {verify(data, *schedule)}']
            for name, matrix_values in zip(('commitment', 'generation', 'loss_of_load'), schedule, strict=True):
                rows = ',\n'.join('    ' + json.dumps(row) for row in matrix_values)
                fields.append(f'  "{name}": [\n{rows}\n  ]')
            args.save_schedule.write_text('{\n' + ',\n'.join(fields) + '\n}\n', encoding='ascii')


if __name__ == '__main__':
    main()
