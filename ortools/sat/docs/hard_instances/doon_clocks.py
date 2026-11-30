"""Recover reified clock bounds from the doon MPS."""

import argparse
from collections import defaultdict
import csv
from decimal import Decimal, Inexact, ROUND_CEILING, ROUND_FLOOR, localcontext
import json
from pathlib import Path


def read(source):
    rows, rhs = {}, {}
    columns, bounds = defaultdict(dict), defaultdict(list)
    integers = set()
    section = None
    integer_section = False
    with source.open(encoding='ascii') as file:
        for line in file:
            words = line.split()
            if not words or words[0].startswith('*'):
                continue
            if not line[0].isspace():
                section = words[0]
                if section not in ('NAME', 'ROWS', 'COLUMNS', 'RHS', 'BOUNDS', 'ENDATA'):
                    raise ValueError(f'unsupported section {section}')
                continue
            if section == 'ROWS':
                kind, row = words
                if row in rows or kind not in ('E', 'G', 'L', 'N'):
                    raise ValueError(f'unsupported or repeated row {row}')
                rows[row] = kind
            elif section == 'COLUMNS' and words[1] == "'MARKER'":
                if words[-1] not in ("'INTORG'", "'INTEND'"):
                    raise ValueError('unsupported MPS column marker')
                integer_section = words[-1] == "'INTORG'"
            elif section in ('COLUMNS', 'RHS'):
                values = columns[words[0]] if section == 'COLUMNS' else rhs
                if section == 'COLUMNS' and integer_section:
                    integers.add(words[0])
                for row, value in zip(words[1::2], words[2::2], strict=True):
                    if row not in rows or row in values:
                        raise ValueError(f'unrecognized or repeated coefficient for row {row}')
                    values[row] = value
            elif section == 'BOUNDS':
                kind, _, variable, *value = words
                if variable not in columns or kind not in ('UP', 'LO', 'FR'):
                    raise ValueError(f'unsupported bound for {variable}')
                bounds[variable].append((kind, *value))
    if not columns or bounds.keys() != columns.keys():
        raise ValueError('expected explicit bounds for every column')
    return rows, columns, rhs, bounds, integers


def row_terms(cols):
    rows = defaultdict(dict)
    for name, col in cols.items():
        for row, value in col.items():
            rows[row][name] = Decimal(value)
    return rows


def verify(rows, terms, rhs, bounds, integers, assignment):
    values = {}
    with assignment.open(newline='', encoding='ascii') as file:
        for name, text in csv.reader(file):
            value = Decimal(text)
            if name in values or name not in bounds or not value.is_finite():
                raise ValueError(f'invalid assignment for {name}')
            values[name] = value
    objective, = (row for row in rows if rows[row] == 'N')
    for variable, options in bounds.items():
        value = values.setdefault(variable, Decimal(0))
        domain = {kind: Decimal(text[0]) if text else None for kind, *text in options}
        if variable in integers and value != value.to_integral_value():
            raise ValueError(f'noninteger value for {variable}')
        if 'FR' not in domain and value < domain.get('LO', 0):
            raise ValueError(f'invalid lower bound for {variable}')
        if 'UP' in domain and value > domain['UP']:
            raise ValueError(f'invalid upper bound for {variable}')
    for row, kind in rows.items():
        value = sum(c * values[var] for var, c in terms[row].items())
        bound = Decimal(rhs.get(row, 0))
        if (kind == 'E' and value != bound or kind == 'G' and value < bound
                or kind == 'L' and value > bound):
            raise ValueError(f'row {row} violated: {value} versus {bound}')
        if row == objective:
            cost = value
    print(f'Verified original objective {cost}')
    return cost, values


def residual_cut(rows, columns, rhs, bounds, objective, binary, lp, cutoff):
    dual = json.loads(lp.read_text(), parse_float=Decimal)
    if dual['status'] != 'MPSOLVER_OPTIMAL':
        raise ValueError('expected an optimal LP response')
    row_duals = {}
    for (row, kind), value in zip(((r, k) for r, k in rows.items() if k != 'N'),
                                  dual['dual_value'], strict=True):
        row_duals[row] = min(0, value) if kind == 'L' else value
    offset = sum(Decimal(rhs.get(row, 0)) * y for row, y in row_duals.items())
    costs = {}
    for name, co in columns.items():
        reduction = Decimal(co.get(objective, 0)) - sum(
            Decimal(c) * row_duals[row] for row, c in co.items() if row != objective
        )
        domain = dict(bounds[name]) if bounds[name] != [('FR',)] else {'FR': None}
        if reduction == 0:
            continue
        if 'FR' in domain or reduction < 0 and 'UP' not in domain:
            raise ValueError(f'LP dual does not bound column {name}')
        extreme = Decimal(domain['UP'] if reduction < 0 else domain.get('LO', 0))
        offset += reduction * extreme
        if name in binary:
            costs[name] = reduction
    # All omitted residual contributions are nonnegative. Round the retained
    # contributions toward zero, so the integer cut applies to every solution
    # whose original objective is at most the chosen cutoff.
    scale = 10**4
    signed = {}
    budget = int(((cutoff - offset) * scale).to_integral_value(rounding=ROUND_FLOOR))
    for name, value in costs.items():
        weight = int((abs(value) * scale).to_integral_value(rounding=ROUND_FLOOR))
        if weight == 0:
            continue
        signed[name] = weight if value > 0 else -weight
        if value < 0:
            budget -= weight
    print(f'Certified LP lower bound {offset}, {len(signed)} residual cost terms')
    return signed, budget


def threshold_cliques(exactly_one, choice_thresholds):
    cliques = set()
    for group in exactly_one:
        by_clock = defaultdict(lambda: defaultdict(list))
        for choice in group:
            for clock, at_most, bound in choice_thresholds.get(choice, ()):
                by_clock[clock, at_most][bound].append(choice)
        for (clock, at_most), bounds in by_clock.items():
            members = []
            for bound in sorted(bounds, reverse=not at_most):
                members.extend(bounds[bound])
                if len(members) > 1:
                    cliques.add((clock, at_most, bound, tuple(sorted(members))))
    return sorted(cliques)


def write_model(source, output, incumbent, require_better, aggregate, dual=None, order_only=False,
                grouped_thresholds=False):
    rows, columns, rhs, bounds, integer = read(source)
    if 'G' in rows.values():
        raise ValueError('the clock reformulation expects only equality and upper-bound rows')
    terms = row_terms(columns)
    objective, = (row for row in rows if rows[row] == 'N')
    if objective in rhs:
        raise ValueError('expected zero objective offset')
    cutoff, values = verify(rows, terms, rhs, bounds, integer, incumbent) if incumbent else (None, {})
    binary = [v for v in columns if v in integer and bounds[v] == [('UP', '1')]]
    binary_index = {name: i for i, name in enumerate(binary, start=1)}
    cost_cutoff = cutoff - Decimal('.1') if require_better else cutoff
    cut = residual_cut(rows, columns, rhs, bounds, objective, binary_index, dual, cost_cutoff) if dual else None
    clocks = {}
    removed_rows = set()
    lower_rows = {}

    def integral(value):
        if int(value) != value:
            raise ValueError(f'nonintegral value {value}')
        return int(value)

    for name, col in columns.items():
        if name in binary_index:
            continue
        options = dict((kind, Decimal(value[0]) if value else None)
                       for kind, *value in bounds[name])
        if name not in integer:
            row, = col
            if rows[row] != 'E' or col[row] != '-1':
                raise ValueError(f'unexpected continuous column {name}')
            del terms[row][name]
            if options.keys() == {'FR'}:
                removed_rows.add(row)
            elif options.keys() == {'LO'}:
                lower_rows[row] = int((options['LO'] + Decimal(rhs.get(row, 0))).to_integral_value(rounding=ROUND_CEILING))
            else:
                raise ValueError(f'unexpected bounds for {name}')
        elif options.keys() == {'LO'}:
            if any(rows[row] != 'L' or value != '-1' for row, value in col.items()):
                raise ValueError(f'unexpected unbounded integer column {name}')
            removed_rows.update(col)
        elif options.keys() == {'LO', 'UP'}:
            clocks[name] = tuple(integral(options[k]) for k in ('LO', 'UP'))
        else:
            raise ValueError(f'unexpected integer bounds for {name}')

    def lookup(name):
        return f'bool2int(x[{binary_index[name]}])' if name in binary_index else name

    def expression(co):
        return ' + '.join(f'({integral(c)}) * {lookup(v)}' for v, c in co.items())

    guards = {}
    by_literal = defaultdict(dict)
    bounds_by_form = {}
    x_one = []
    plain = []
    for row, kind in rows.items():
        if row == objective or row in removed_rows:
            continue
        co = terms[row]
        limit = integral(Decimal(rhs.get(row, 0)))
        if row in lower_rows:
            plain.append(f'{expression(co)} >= {lower_rows[row]}')
            continue
        trigger = [name for name, c in co.items() if name in binary_index and c == 10000] if kind == 'L' else []
        if len(trigger) == 1 and all(v in clocks for v in co if v != trigger[0]):
            literal, = trigger
            form = tuple(sorted((v, integral(c)) for v, c in co.items() if v != literal))
            bound = limit - 10000
            # M*x + f(t) <= limit always imposes f(t) <= limit. If x
            # is selected it additionally imposes f(t) <= limit - M.
            bounds_by_form[form] = min(limit, bounds_by_form.get(form, limit))
            by_literal[literal][form] = min(bound, by_literal[literal].get(form, bound))
            continue
        if kind == 'E' and limit == 1 and all(v in binary_index and c == 1 for v, c in co.items()):
            x_one.append(tuple(co))
        if order_only and any(v in clocks for v in co):
            raise ValueError(f'cannot remove clocks that occur in an unconditional row {row}')
        operator = '=' if kind == 'E' else '<='
        plain.append(f'{expression(co)} {operator} {limit}')

    for conditions in by_literal.values():
        for threshold in conditions.items():
            guards.setdefault(threshold, len(guards) + 1)
    cuts = set()
    if aggregate:
        for group in x_one:
            by_form = defaultdict(dict)
            for literal in group:
                for form, bound in by_literal[literal].items():
                    weight = bounds_by_form[form] - bound
                    if weight > 0:
                        by_form[form][literal] = weight
            for form, co in by_form.items():
                if len(co) > 1:
                    cuts.add((form, tuple(sorted(co.items()))))

    cost = {v: 10 * c for v, c in terms[objective].items()}
    cost_upper = sum(integral(c) for c in cost.values())
    if not all(v in binary_index and c >= 0 for v, c in cost.items()):
        raise ValueError('expected nonnegative binary costs')
    threshold_cut_count = 0
    with output.open('w', encoding='ascii') as out:
        def emit(line):
            print(line, file=out)

        emit(f'array[1..{len(binary)}] of var bool: x;')
        if order_only:
            # Truth values of t <= k form a monotone chain. Any such chain
            # within the clock domain can be extended to an integer t.
            if any(len(form) != 1 for form in bounds_by_form):
                raise ValueError('order encoding requires one clock per threshold')
            limits = {name: list(bounds) for name, bounds in clocks.items()}
            for ((name, sign),), b in bounds_by_form.items():
                if sign == -1:
                    limits[name][0] = max(limits[name][0], -b)
                elif sign == 1:
                    limits[name][1] = min(limits[name][1], b)
                else:
                    raise ValueError('order encoding requires unit coefficients')
            thresholds = defaultdict(dict)
            choice_thresholds = defaultdict(list)
            for literal, conditions in by_literal.items():
                for ((name, sign),), bound in conditions.items():
                    at_most = sign == 1
                    key = bound if at_most else -bound - 1
                    lo, hi = limits[name]
                    if lo > hi:
                        raise ValueError(f'inconsistent clock domain {name}')
                    if key < lo or key >= hi:
                        if (key >= hi) != at_most:
                            emit(f'constraint not x[{binary_index[literal]}];')
                        continue
                    if key not in thresholds[name]:
                        q = f'{name}_at_most_{len(thresholds[name])}'
                        thresholds[name][key] = q
                        emit(f'var bool: {q};')
                    negate = '' if at_most else 'not '
                    emit(f'constraint x[{binary_index[literal]}] -> {negate}{thresholds[name][key]};')
                    if grouped_thresholds:
                        choice_thresholds[literal].append((name, at_most, key))
            for entries in thresholds.values():
                chain = [q for _, q in sorted(entries.items())]
                for lo, hi in zip(chain, chain[1:]):
                    emit(f'constraint {lo} -> {hi};')
            if grouped_thresholds:
                # The group is exclusive, and every included choice requires
                # the same polarity of this threshold, possibly via the chain.
                cliques = threshold_cliques(x_one, choice_thresholds)
                for name, at_most, bound, members in cliques:
                    opposite = 'not ' if at_most else ''
                    clique_terms = [lookup(v) for v in members]
                    clique_terms.append(f'bool2int({opposite}{thresholds[name][bound]})')
                    emit(f'constraint {" + ".join(clique_terms)} <= 1;')
                threshold_cut_count = len(cliques)
            print(f'{sum(map(len, thresholds.values()))} ordered Boolean thresholds')
        else:
            for variable, (lo, hi) in clocks.items():
                emit(f'var {lo}..{hi}: {variable};')
            for form, bound in bounds_by_form.items():
                emit(f'constraint {expression(dict(form))} <= {bound};')
            for (form, bound), index in guards.items():
                emit(f'var bool: g{index} = ({expression(dict(form))} <= {bound});')
            for literal, forms in by_literal.items():
                for form in forms.items():
                    emit(f'constraint x[{binary_index[literal]}] -> g{guards[form]};')
        for line in plain:
            emit(f'constraint {line};')
        for form, co in sorted(cuts):
            emit(f'constraint {expression(dict(form))} + {expression(dict(co))} <= {bounds_by_form[form]};')
        emit(f'var 0..{cost_upper}: objective = {expression(cost)};')
        if cutoff is not None:
            emit(f'constraint objective <= {integral(10 * cutoff) - require_better};')
        if cut is not None:
            weights, budget = cut
            emit(f'constraint {expression(weights)} <= {budget};')
        if incumbent and not require_better:
            warm = ','.join('true' if values[name] else 'false' for name in binary)
            emit(f'solve :: warm_start(x, [{warm}]) minimize objective;')
        else:
            emit('solve satisfy;' if require_better else 'solve minimize objective;')
    print(f'{len(binary)} Boolean columns, {len(clocks)} clocks, {len(removed_rows)} eliminated rows, {len(guards)} shared thresholds, {len(cuts)} group cuts')
    if grouped_thresholds:
        print(f'{threshold_cut_count} threshold cliques from exactly-one groups')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--incumbent', type=Path)
    parser.add_argument('--require-better', action='store_true')
    parser.add_argument('--aggregate', action='store_true')
    parser.add_argument('--dual', type=Path)
    parser.add_argument('--order-only', action='store_true')
    parser.add_argument('--grouped-thresholds', action='store_true')
    args = parser.parse_args()
    if (args.require_better or args.dual) and not args.incumbent:
        parser.error('a cutoff requires a verified incumbent')
    if args.order_only and args.aggregate:
        parser.error('aggregate cuts require the clock variables')
    if args.grouped_thresholds and not args.order_only:
        parser.error('--grouped-thresholds requires --order-only')
    with localcontext(prec=60) as context:
        context.traps[Inexact] = True
        write_model(args.source, args.output, args.incumbent, args.require_better, args.aggregate,
                    args.dual, args.order_only, args.grouped_thresholds)


if __name__ == '__main__':
    main()
