"""Prove a power window on the original FlatZinc, then exclude it for improvements."""

import argparse
import json
from pathlib import Path
import re

from tower_shared import read_power


POWER = re.compile(r'^array \[1\.\.\d+\] of var int: power[^=]*= \[([^]]+)\];$', re.M)
OBJECTIVE = re.compile(r'^var (\d+)\.\.(\d+)(?=: objective\b)', re.M)
SOLVE = re.compile(r'^solve .*\bmaximize objective;$', re.M)


def with_window(model, power, radius, unrestricted, exclude=False):
    power_array = POWER.search(model)
    solve = SOLVE.search(model)
    if power_array is None or solve is None:
        raise ValueError('expected a named power array and a maximization objective')
    variables = power_array[1].split(',')
    declarations = []
    constraints = []
    outside = []
    for i, (variable, p) in enumerate(zip(variables, power, strict=True)):
        if i + 1 in unrestricted:
            continue
        variable = variable.strip()
        if not re.fullmatch(r'[A-Za-z_]\w*', variable) or not 1 <= p <= 10:
            raise ValueError('unexpected tower power domain')
        low, high = max(1, p - radius), min(10, p + radius)
        if not exclude:
            constraints.extend([f'constraint int_le({low},{variable});',
                                f'constraint int_le({variable},{high});'])
            continue
        for side, inequality in [('below', (variable, low - 1)),
                                 ('above', (high + 1, variable))]:
            if (side == 'below' and low == 1) or (side == 'above' and high == 10):
                continue
            literal = f'outside_{i}_{side}'
            declarations.append(f'var bool: {literal};')
            constraints.append(f'constraint int_le_reif({inequality[0]},{inequality[1]},{literal});')
            outside.append(literal)
    if exclude:
        constraints.append(f'constraint bool_clause([{",".join(outside)}],[]);')
    first_constraint = model.index('\nconstraint ') + 1
    return (model[:first_constraint] + ''.join(line + '\n' for line in declarations)
            + model[first_constraint:solve.start()] + ''.join(line + '\n' for line in constraints)
            + model[solve.start():])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', type=Path)
    parser.add_argument('incumbent_log', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--radius', type=int, required=True)
    parser.add_argument('--unrestricted', type=int, nargs='+', default=[], help='Tower IDs outside the window')
    parser.add_argument('--exclude-with', type=Path, help='CP-SAT result proving the original window optimum')
    args = parser.parse_args()
    if args.radius < 0:
        parser.error('--radius must be nonnegative')
    model = args.model.read_text()
    power = read_power(args.incumbent_log)
    unrestricted = set(args.unrestricted)
    if any(t < 1 or t > len(power) for t in unrestricted):
        parser.error('all unrestricted tower IDs must be in the power array')
    inside = with_window(model, power, args.radius, unrestricted)
    if args.exclude_with is None:
        args.output.write_text(inside)
        return
    result = json.loads(args.exclude_with.read_text())
    if (result['status'] != 'OPTIMAL' or result['returncode'] != 0
            or result['objective'] is None or result['objective'] != result['bound']
            or Path(result['instance']).read_text() != inside):
        parser.error('expected a completed CP-SAT proof of the optimum in this exact window')
    outside = with_window(model, power, args.radius, unrestricted, exclude=True)
    domain = OBJECTIVE.search(outside)
    floor = int(result['objective']) + 1
    if domain is None or not int(domain[1]) < floor <= int(domain[2]):
        parser.error('the improvement cutoff must fit inside the original objective domain')
    args.output.write_text(outside[:domain.start()] + f'var {floor}..{domain[2]}' + outside[domain.end():])


if __name__ == '__main__':
    main()
