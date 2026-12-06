"""Replace map10 reachability variables by maximal Boolean reachability.

Each continuous reachability variable is bounded by one binary parcel and
the sum of its predecessor states. Rounding positive states up to one
preserves all these inequalities and weakly improves the objective.
"""

import argparse
from collections import Counter
from functools import cache
from pathlib import Path
from time import perf_counter

from csched008_reformulate import read_mps


def build_reachability(source, derived_limit):
    started = perf_counter()
    senses, rows, rhs, bounds, integers = read_mps(source)
    xs = {v for v in bounds if v.startswith("x_") and v not in integers}
    ys = {v for v in integers if v.startswith("y_")}
    other = bounds.keys() - xs - ys
    assert len(other) == 1
    constant, = other
    if bounds[constant] != {"FX": 0} or any(bounds[v] != {"UP": 1} for v in xs | ys):
        raise ValueError("Expected unit domains and one fixed zero variable")
    owners = {}
    fixed = {}
    required = set()
    parents = {}
    weights = {}
    target = Counter()
    for row, coefficients in rows.items():
        terms = list(coefficients.items())
        kind = senses[row]
        value = rhs.get(row, 0)
        if kind == 'N':
            assert value == 0
            for var, coeff in terms:
                assert coeff == -1 and var not in integers
                if var != constant:
                    target[var] += 1
        elif row == 'c_budget':
            assert kind == 'L'
            weights = dict(terms)
            budget = value
        elif kind == 'E':
            assert len(terms) == 1 and terms[0][1] == 1 and value in (0, 1)
            var = terms[0][0]
            if var in other:
                assert value == 0
            elif var in integers:
                assert value == 1
                required.add(var)
            else:
                fixed[var] = value
        elif kind == 'G':
            assert value == 0 and len(terms) == 2
            x, = (v for v, a in terms if v in xs and a == -1)
            y, = (v for v, a in terms if v in ys and a == 1)
            assert x not in owners
            owners[x] = y
        else:
            assert kind == 'L' and value == 0 and all(v in xs for v, _ in terms)
            x, = (v for v, a in terms if a == 1)
            assert x not in parents
            p = [v for v, a in terms if a == -1]
            assert len(p) == len(terms) - 1
            # Variables are keyed by scenario, layer, and habitat site.
            sx, tx, _ = map(int, x.split('_')[1:])
            assert all((sx, tx - 1) == tuple(map(int, v.split('_')[1:3])) for v in p)
            parents[x] = p
    assert owners.keys() == xs
    assert weights.keys().isdisjoint(required) and weights.keys() | required == ys
    assert all(a > 0 for a in weights.values())

    free_ys = sorted(weights)
    parcel_to_bit = {y: 1 << i for i, y in enumerate(free_ys)}
    weight_by_bit = {parcel_to_bit[y]: cost for y, cost in weights.items()}

    @cache
    def cost(mask):
        if not mask:
            return 0
        bit = mask & -mask
        return cost(mask ^ bit) + weight_by_bit[bit]

    # References are ids in interned expression templates, 0=false and 1=true.
    nodes = [(), ()]
    ids = {}

    def gate(operation, literals):
        key = (operation, tuple(sorted(set(literals))))
        if key in ids:
            return ids[key]
        idx = len(nodes)
        ids[key] = idx
        nodes.append(key)
        return idx

    def all_or(values):
        values = set(values)
        if 1 in values:
            return 1
        values.discard(0)
        if not values:
            return 0
        if len(values) == 1:
            return next(iter(values))
        return gate('or', values)

    def all_and(values):
        values = set(values)
        if 0 in values:
            return 0
        values.discard(1)
        if not values:
            return 1
        if len(values) == 1:
            return next(iter(values))
        return gate('and', values)

    literal_by_bit = {1 << i: gate('parcel', [i]) for i in range(len(free_ys))}

    @cache
    def mask_to_ref(mask):
        bits = []
        while mask:
            bit = mask & -mask
            bits.append(literal_by_bit[bit])
            mask ^= bit
        return all_and(bits)

    @cache
    def reach(x, honor_fixed=True):
        if honor_fixed and x in fixed:
            return (fixed[x], (0,) if fixed[x] else ())
        needed = parcel_to_bit.get(owners[x], 0)
        if x not in parents:
            return mask_to_ref(needed), (needed,)
        choices = [reach(p) for p in parents[x]]
        # A support is the set of parcels needed along a path. Larger
        # supersets and sets exceeding the budget can be discarded.
        if all(masks is not None for _, masks in choices):
            candidates = {m | needed for _, ms in choices for m in ms
                          if cost(m | needed) <= budget}
            masks = sorted(candidates, key=lambda m: (m.bit_count(), m))
            minimal = []
            for m in masks:
                if not any(m & old == old for old in minimal):
                    minimal.append(m)
                    if len(minimal) > derived_limit:
                        break
            if len(minimal) <= derived_limit:
                return all_or(mask_to_ref(m) for m in minimal), tuple(minimal)
        return all_and([mask_to_ref(needed), all_or(ref for ref, _ in choices)]), None

    objective = Counter()
    required_formulas = set()
    for x, coeff in target.items():
        ref, _ = reach(x)
        objective[ref] += coeff
    objective.pop(0, None)
    for x, is_required in fixed.items():
        if is_required:
            ref, _ = reach(x, honor_fixed=False)
            required_formulas.add(ref)
    assert 0 not in required_formulas
    required_formulas.discard(1)
    active = set(objective) | required_formulas
    for i in reversed(range(2, len(nodes))):
        if i in active and nodes[i][0] != 'parcel':
            active.update(nodes[i][1])
    print(f"Kept {len(active)} expressions for {len(objective)} objective terms "
          f"in {perf_counter() - started:.2f} seconds")
    return free_ys, weights, budget, nodes, active, objective, required_formulas


def write_reformulation(source, output, derived_limit):
    free_ys, weights, budget, nodes, active, objective, required_formulas = build_reachability(source, derived_limit)

    with output.open("w", encoding="ascii") as out:
        def emit(s):
            print(s, file=out)

        def symbol(i):
            if i <= 1:
                return ('false', 'true')[i]
            op, args = nodes[i]
            if op == 'parcel':
                return f"parcel[{args[0] + 1}]"
            return f"g{i}"

        emit(f"array[1..{len(free_ys)}] of var bool: parcel;")
        for i in sorted(active):
            if i <= 1:
                continue
            op, args = nodes[i]
            if op == 'parcel':
                continue
            connective = ' /\\ ' if op == 'and' else ' \\/ '
            emit(f"var bool: g{i} = {connective.join(symbol(a) for a in args)};")
        for i in sorted(required_formulas):
            emit(f"constraint {symbol(i)};")
        expenses = [f"{weights[y]}*bool2int(parcel[{i}])" for i, y in enumerate(free_ys, 1)]
        rewards = [f"{v}*bool2int({symbol(i)})" for i, v in sorted(objective.items())]
        emit(f"constraint {' + '.join(expenses)} <= {budget};")
        emit(f"var int: objective = {' + '.join(rewards)};")
        emit("solve maximize objective;")
    print("wrote", output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mps", type=Path)
    parser.add_argument("minizinc", type=Path)
    parser.add_argument("--support-limit", type=int, default=6)
    args = parser.parse_args()
    if args.support_limit < 0:
        parser.error("--support-limit must be nonnegative")
    write_reformulation(args.mps, args.minizinc, args.support_limit)


if __name__ == "__main__":
    main()
