"""Check exact decimal improvements after proving the rounded objective."""

import argparse
from collections import defaultdict
from decimal import Decimal, localcontext
from filecmp import cmp
import json
from pathlib import Path
import re
import shlex

from reblock_closures import read
from reblock_cost_window import by_time, column_weights, floor_scaled, incumbent_dates
from reblock_dates import checked_hint, date_domains, row_tables
from reblock_discount import verified_integer_bound
from reblock_prefix import linear_constraint
from reblock_schedule import SCALE, additional_rows, verify


OBJECTIVE = re.compile(
    r'^objective \{ vars: (\[[^\]]*\]) coeffs: (\[[^\]]*\]) domain: \[(-?\d+), (-?\d+)\] \}$',
    re.M,
)
TAIL_ROW = re.compile(
    r'^constraints \{ name: "EXACT_COST_LIMIT" linear \{ vars: (\[[^\]]*\]) '
    r'coeffs: (\[[^\]]*\]) domain: \[0, (\d+)\] \} \}$', re.M,
)


def parse_factor_objective(text, names, columns):
    match = OBJECTIVE.search(text)
    if not match:
        raise ValueError('expected the checked factor objective')
    weights = dict(zip(json.loads(match[1]), json.loads(match[2]), strict=True))
    if names[:len(columns)] != list(columns):
        raise ValueError('factor variables must retain the original column order')
    flat = defaultdict(int)
    for v, weight in weights.items():
        var = names[v]
        row = 'DISCOUNT_RESIDUAL' if var == 'discount_residual' else var.upper()
        definition = re.search(
            rf'^constraints \{{ name: "{re.escape(row)}" linear \{{ vars: (\[[^\]]*\]) '
            rf'coeffs: (\[[^\]]*\]) domain: \[0, 0\] \}} \}}$', text, re.M)
        if not definition:
            raise ValueError(f'missing exact definition for {var}')
        terms = dict(zip(json.loads(definition[1]), json.loads(definition[2]), strict=True))
        if terms.pop(v, None) != -1 or any(i >= len(columns) for i in terms):
            raise ValueError(f'unexpected definition for {var}')
        for i, a in terms.items():
            flat[i] += weight * a
    if any(flat[i] != int(terms['obj']) for i, terms in enumerate(columns.values())):
        raise ValueError('the factor objective does not expand to the rounded coefficients')
    return match, weights


def exact_remainders(source, target, cutoff):
    _, raw, _ = read(source)
    if raw.keys() != target.keys():
        raise ValueError('incorrect source columns for the exact objective')
    blocks = max(int(v.split('_')[1]) for v in raw) + 1
    periods = max(int(v.rsplit('_', 1)[1]) for v in raw) + 1
    costs = by_time({v: Decimal(a['obj']) for v, a in raw.items()}, blocks, periods)
    rounded = by_time({v: int(a['obj']) for v, a in target.items()}, blocks, periods)
    precision = max(len(str(SCALE)) - 1,
                    max(-Decimal(c).as_tuple().exponent for row in costs for c in row))
    scale = 10**precision
    base = scale // SCALE
    residual = {}
    for b, row in enumerate(costs):
        digits = []
        for cost, q in zip(row, rounded[b], strict=True):
            check, remainder = divmod(int(cost * scale), base)
            if check != q:
                raise ValueError('integer objective must round down each possible mining date')
            digits.append(remainder)
        for t, (a, z) in enumerate(zip(digits, digits[1:])):
            if a != z:
                residual[f'X_{b}_{t}'] = a - z
    return residual, base, int(cutoff * scale)


def minimum_remainder(target, residual):
    _, columns, rhs = read(target, allow_zero_fixing=True)
    blocks = max(int(v.split('_')[1]) for v in columns) + 1
    periods = max(int(v.rsplit('_', 1)[1]) for v in columns) + 1
    schedules = date_domains(columns, row_tables(columns, periods), rhs,
                             additional_rows(target)[2], blocks, periods)
    costs = by_time(residual, blocks, periods)
    return sum(min(row[t] for t in allowed) for row, allowed in zip(costs, schedules, strict=True))


def write_centered(source, target, model, incumbent, output):
    """Round date-cost differences so the integer lower estimator touches the witness."""
    _, columns, rhs = read(target, allow_zero_fixing=True)
    _, raw, _ = read(source)
    values, dates = checked_hint(target, incumbent)
    cutoff = verify(source, incumbent, True)
    blocks = max(int(v.split('_')[1]) for v in columns) + 1
    periods = max(int(v.rsplit('_', 1)[1]) for v in columns) + 1
    if dates.keys() != {str(b) for b in range(blocks)}:
        raise ValueError('the reference must mine every block')
    date_domains(columns, row_tables(columns, periods), rhs,
                 additional_rows(target)[2], blocks, periods)
    text = model.read_text()
    names = re.findall(r'^variables \{ name: "([^"]+)" domain:', text, re.M)
    objective, factors = parse_factor_objective(text, names, columns)
    residual, _, _ = exact_remainders(source, columns, cutoff)
    digits = by_time(residual, blocks, periods)
    # The last entry is the unused "never mined" sentinel. Full extraction
    # was proved upstream; keep the sentinel at zero for column_weights().
    penalties = [[int(value < row[dates[str(b)]]) for value in row[:-1]] + [0]
                 for b, row in enumerate(digits)]
    changes = column_weights(penalties)
    adjusted = {v: int(c['obj']) - changes[v] for v, c in columns.items()}
    exact = by_time({v: Decimal(c['obj']) for v, c in raw.items()}, blocks, periods)
    for b, row in enumerate(by_time(adjusted, blocks, periods)):
        s = dates[str(b)]
        for t in range(periods):
            if row[t] - row[s] != floor_scaled(exact[b][t] - exact[b][s]):
                raise ValueError('centered coefficients must round each date difference down')
    anchor = sum(int(values[v]) * a for v, a in adjusted.items())
    if anchor != sum(int(values[v]) * int(c['obj']) for v, c in columns.items()):
        raise ValueError('the correction must vanish on the reference schedule')
    i = names.index('discount_residual')
    if factors[i] != 1:
        raise ValueError('the discount residual must have unit objective weight')
    domain = re.compile(r'^variables \{ name: "discount_residual" domain: \[(-?\d+), (-?\d+)\] \}$', re.M)
    definition = re.compile(r'^constraints \{ name: "DISCOUNT_RESIDUAL" linear \{ vars: (\[[^\]]*\]) '
                            r'coeffs: (\[[^\]]*\]) domain: \[0, 0\] \} \}$', re.M)
    bound, row = domain.search(text), definition.search(text)
    terms = dict(zip(json.loads(row[1]), json.loads(row[2]), strict=True))
    for j, v in enumerate(columns):
        terms[j] = terms.get(j, 0) - changes[v]
    new_row = linear_constraint('DISCOUNT_RESIDUAL', {j: a for j, a in terms.items() if a}, 0, 0)
    text = definition.sub(new_row, text)
    maximum_penalty = sum(max(row) for row in penalties)
    bounds = [int(bound[1]) - maximum_penalty, int(bound[2])]
    text = domain.sub(f'variables {{ name: "discount_residual" domain: {bounds} }}', text)
    lower = int(objective[3]) - maximum_penalty
    if not int(objective[3]) <= anchor <= int(objective[4]):
        raise ValueError('the witness must lie inside the original rounded objective interval')
    replacement = (f'objective {{ vars: {objective[1]} coeffs: {objective[2]} '
                   f'domain: [{lower}, {anchor}] }}')
    text = OBJECTIVE.sub(replacement, text)
    parse_factor_objective(text, names, {v: {'obj': a} for v, a in adjusted.items()})
    output.write_text(text)
    print(f'Centered objective at witness {anchor}, exact cost {cutoff}, maximum penalty {maximum_penalty}')


def proven_distance_cut(source, reference, proof_file, index, base, exact_cutoff, cutoff):
    proof = json.loads(proof_file.read_text())
    if proof['status'] != 'INFEASIBLE' or proof['returncode'] != 0:
        raise ValueError('the neighborhood must have a completed infeasibility result')
    instance = Path(proof['instance'])
    model = instance.with_name(instance.stem.removesuffix('_typed') + '.mzn')
    invocation = shlex.split(instance.read_text().splitlines()[2])
    if not any(arg.endswith('.mzn') and Path(arg).resolve() == model.resolve()
               for arg in invocation):
        raise ValueError('the FlatZinc proof must identify its neighborhood model')
    if verify(source, reference, True) != cutoff:
        raise ValueError('the neighborhood must use the same exact objective cutoff')
    blocks = max(int(v.split('_')[1]) for v in index if v.startswith('X_')) + 1
    periods = max(int(v.rsplit('_', 1)[1]) for v in index if v.startswith('X_')) + 1
    starts = incumbent_dates(reference, blocks, periods)
    terms = ', '.join(f'bool2int(start[{b}] != {s})' for b, s in enumerate(starts))
    text = model.read_text()
    proof_radius = re.search(rf'^constraint sum\(\[{re.escape(terms)}\]\) <= (\d+);$', text, re.M)
    high, remainder = divmod(exact_cutoff - 1, base)
    if (not proof_radius or f'constraint objective <= {high};' not in text
            or f'constraint objective = {high} -> objective_tail <= {remainder};' not in text):
        raise ValueError('the proof must exclude strict objective improvements in the reference neighborhood')
    same_date = {}
    constant = 0
    for b, s in enumerate(starts):
        if s < periods:
            same_date[index[f'X_{b}_{s}']] = 1
        else:
            constant += 1
        if s:
            same_date[index[f'X_{b}_{s-1}']] = -1
    limit = blocks - 1 - int(proof_radius[1]) - constant
    print(f'Inherited minimum number of date changes: {int(proof_radius[1])+1}')
    return linear_constraint('PROVED_MINIMUM_DATE_CHANGES', same_date,
                             sum(min(a, 0) for a in same_date.values()), limit)


def prepare(source, target, optimum_result, incumbent, output, reference=None, proof=None):
    _, columns, _ = read(target, allow_zero_fixing=True)
    result = json.loads(optimum_result.read_text())
    if result['status'] != 'OPTIMAL' or result['objective'] is None:
        raise ValueError('the rounded problem must have a proved optimum')
    model = Path(result['instance'])
    text = model.read_text()
    names = re.findall(r'^variables \{ name: "([^"]+)" domain:', text, re.M)
    objective, factors = parse_factor_objective(text, names, columns)
    minimum = verified_integer_bound(model, optimum_result, int(objective[3]), int(objective[4]))
    if Decimal(result['objective']) != minimum:
        raise ValueError('the rounded objective and best bound must agree')
    cutoff = verify(source, incumbent, True)
    values, _ = checked_hint(target, incumbent)
    incumbent_q = sum(int(values[v]) * int(row['obj']) for v, row in columns.items())
    residual, base, exact_cutoff = exact_remainders(source, columns, cutoff)
    high = floor_scaled(cutoff)
    if not int(objective[3]) <= minimum <= incumbent_q <= high <= int(objective[4]):
        raise ValueError('the exact search interval must lie inside the proved rounded model')
    index = {v: i for i, v in enumerate(names)}
    delta = len(names)
    delta_terms = dict(factors)
    delta_terms[delta] = -1
    residual_terms = {index[v]: a for v, a in residual.items()}
    residual_terms[delta] = base
    original_hint = re.search(r'^solution_hint \{ vars: (\[[^\]]*\]) values: (\[[^\]]*\]) \}$',
                              text, re.M)
    if not original_hint:
        raise ValueError('need the fully checked factor hint for the fixed controls')
    hinted = json.loads(original_hint[2])
    if (json.loads(original_hint[1]) != list(range(delta))
            or hinted[:len(columns)] != [int(values[v]) for v in columns]):
        raise ValueError('the incumbent must match the original verified hint')
    output.mkdir(parents=True, exist_ok=True)
    inherited = [line for line in text.splitlines()
                 if not line.startswith(('name:', 'objective {', 'solution_hint {'))]
    inherited.append(f'variables {{ name: "rounded_objective_delta" domain: [0, {high-minimum}] }}')
    inherited.append(linear_constraint('EXACT_DELTA', delta_terms, minimum, minimum))
    inherited.append(f'objective {{ vars: {list(factors)} coeffs: {list(factors.values())} '
                     f'domain: [{minimum}, {high}] }}')
    for name, strict, fixed in [('inclusive-fixed', False, True), ('strict-fixed', True, True),
                                ('strict', True, False)]:
        limit = exact_cutoff - base * minimum - int(strict)
        tail = (linear_constraint('EXACT_COST_LIMIT', residual_terms, 0, limit) if limit >= 0
                else 'constraints { bool_or {} }')
        lines = [f'name: "{name}"', *inherited, tail]
        if fixed:
            hints = [*hinted, incumbent_q - minimum]
            lines.append(f'solution_hint {{ vars: {list(range(len(hints)))} values: {hints} }}')
        (output / f'{name}.pbtxt').write_text('\n'.join(lines) + '\n')
    if reference is not None:
        cut = proven_distance_cut(source, reference, proof, index, base, exact_cutoff, cutoff)
        strict = (output / 'strict.pbtxt').read_text()
        (output / 'strict-distance.pbtxt').write_text(strict + cut + '\n')
    print(f'Exact integer remainder base {base}, rounded objective range [{minimum}, {high}]')
    return minimum_remainder(target, residual)


def split_exact_objective(model, output, remainder_lower):
    text = model.read_text()
    limit = TAIL_ROW.search(text)
    delta = re.search(r'^variables \{ name: "rounded_objective_delta" domain: \[0, (\d+)\] \}$',
                      text, re.M)
    objective = OBJECTIVE.search(text)
    if not limit or not delta or not objective or 'solution_hint {' in text:
        raise ValueError('expected a strict, unfixed exact tail model')
    names = re.findall(r'^variables \{ name: "([^"]+)" domain:', text, re.M)
    weights = dict(zip(json.loads(limit[1]), json.loads(limit[2]), strict=True))
    base = weights[names.index('rounded_objective_delta')]
    largest_delta = min(int(delta[1]), (int(limit[3]) - remainder_lower) // base)
    retained = [line for line in text.splitlines()
                if not line.startswith(('name:', 'objective {',
                                        'constraints { name: "EXACT_COST_LIMIT"'))]
    output.mkdir(parents=True, exist_ok=True)
    print(f'Residual lower bound {remainder_lower}, admissible delta at most {largest_delta}')
    for label, lo, hi in (('zero', 0, min(0, largest_delta)), ('positive', 1, largest_delta)):
        if lo > hi:
            (output / f'exact-{label}.pbtxt').write_text('constraints { bool_or {} }\n')
            continue
        declaration = f'variables {{ name: "rounded_objective_delta" domain: [{lo}, {hi}] }}'
        lines = [f'name: "exact-{label}"',
                 *(declaration if line == delta[0] else line for line in retained),
                 f'objective {{ vars: {limit[1]} coeffs: {limit[2]} '
                 f'domain: [{base * lo + remainder_lower}, {limit[3]}] }}']
        (output / f'exact-{label}.pbtxt').write_text('\n'.join(lines) + '\n')


def combined_exact_lower(models, logs):
    strict = (models / 'strict-distance.pbtxt').read_text()
    limit, objective = TAIL_ROW.search(strict), OBJECTIVE.search(strict)
    names = re.findall(r'^variables \{ name: "([^"]+)" domain:', strict, re.M)
    weights = dict(zip(json.loads(limit[1]), json.loads(limit[2]), strict=True))
    base = weights[names.index('rounded_objective_delta')]
    bounds = [int(limit[3]) + 1]
    for label in ('zero', 'positive'):
        model = models / f'exact-{label}.pbtxt'
        path = logs / f'exact-{label}-run/result.json'
        result = json.loads(path.read_text())
        if not cmp(model, Path(result['instance']), shallow=False):
            raise ValueError('the exact slice must match its generated input')
        if result['status'] == 'INFEASIBLE' and result['returncode'] == 20:
            continue
        domain = OBJECTIVE.search(model.read_text())
        bounds.append(verified_integer_bound(model, path, int(domain[3]), int(domain[4])))
    return Decimal(int(objective[3]) * base + min(bounds)) / (base * SCALE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'target'):
        parser.add_argument(name, type=Path)
    parser.add_argument('factor_input', type=Path,
                        help='Rounded solve result.json, or the factor .pbtxt for --centered')
    for name in ('incumbent', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--radius-proof', type=Path)
    parser.add_argument('--split-residual', action='store_true')
    parser.add_argument('--centered', action='store_true',
                        help='Write one factor model rounding costs relative to the reference dates')
    args = parser.parse_args()
    if (args.reference is None) != (args.radius_proof is None):
        parser.error('a neighborhood proof needs both the reference assignment and result')
    with localcontext(prec=60):
        if args.centered:
            if args.reference or args.split_residual:
                parser.error('the centered objective uses its own reference and a single model')
            write_centered(args.source, args.target, args.factor_input, args.incumbent, args.output)
            return
        remainder = prepare(args.source, args.target, args.factor_input, args.incumbent, args.output,
                            args.reference, args.radius_proof)
        if args.split_residual:
            name = 'strict-distance.pbtxt' if args.reference is not None else 'strict.pbtxt'
            split_exact_objective(args.output / name, args.output, remainder)


if __name__ == '__main__':
    main()
