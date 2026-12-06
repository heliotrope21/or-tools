"""Compile every affordable parcel support of the map10 reachability circuit."""

import argparse
from collections import Counter
from functools import lru_cache, reduce
import operator
from pathlib import Path

from map10_reachability import build_reachability


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def minimal_masks(candidates):
    """Remove supersets, using inverted lists when the family is large."""
    ordered = sorted(candidates, key=lambda m: (m.bit_count(), m))
    if len(ordered) <= 24:
        kept = []
        for m in ordered:
            if not any(m & old == old for old in kept):
                kept.append(m)
        return tuple(kept)

    # Column p contains one bit per candidate that includes parcel p.
    # Intersecting the columns for m marks every superset of m in one pass.
    columns = {}
    size = (len(ordered) + 7) // 8
    for i, mask in enumerate(ordered):
        byte, offset = divmod(i, 8)
        for p in bits(mask):
            if p not in columns:
                columns[p] = bytearray(size)
            columns[p][byte] |= 1 << offset
    columns = {p: int.from_bytes(col, 'little') for p, col in columns.items()}
    remaining = (1 << len(ordered)) - 1
    kept = []
    while remaining:
        mask = ordered[(remaining & -remaining).bit_length() - 1]
        kept.append(mask)
        supersets = remaining
        for p in bits(mask):
            supersets &= columns[p]
        remaining ^= supersets
    return tuple(kept)


def affordable_supports(source):
    parcels, costs, budget, nodes, active, rewards, required = build_reachability(source, 6)
    prices = [costs[p] for p in parcels]

    @lru_cache(maxsize=400000)
    def price(mask):
        if not mask:
            return 0
        bit = mask & -mask
        return prices[bit.bit_length() - 1] + price(mask ^ bit)

    families = {0: (), 1: (0,)}
    for node in sorted(active):
        if node < 2:
            continue
        op, children = nodes[node]
        if op == 'parcel':
            p, = children
            families[node] = (1 << p,) if prices[p] <= budget else ()
        elif op == 'or':
            families[node] = minimal_masks(set().union(*(families[c] for c in children)))
        elif op == 'and':
            combined = (0,)
            for c in children:
                unions = {a | b for a in combined for b in families[c] if price(a | b) <= budget}
                combined = minimal_masks(unions)
            families[node] = combined
        else:
            raise ValueError(f'unknown reachability operation {op}')
    outputs = {node: families[node] for node in rewards.keys() | required}
    print(f'{sum(map(len, outputs.values()))} minimal affordable support occurrences, '
          f'{len({m for family in outputs.values() for m in family})} distinct masks, '
          f'maximum family size {max(map(len, outputs.values()))}')
    return parcels, costs, budget, rewards, required, outputs


def branch_supports(parcels, costs, budget, families, forced, forbidden):
    """Spend the forced budget before filtering and removing purchased literals."""
    prices = [costs[p] for p in parcels]
    must = sum(1 << p for p in forced)
    banned = sum(1 << p for p in forbidden)
    available = budget - sum(prices[p] for p in forced)

    @lru_cache(maxsize=None)
    def affordable(mask):
        return sum(prices[p] for p in bits(mask)) <= available

    return {node: minimal_masks({m & ~must for m in family if not m & banned and affordable(m & ~must)})
            for node, family in families.items()}


def factor_families(families, count):
    """Factor a family as low OR (pivot AND high), sharing repeated gates."""
    ids = {}
    # References 0 and 1 are false and true; parcel j has reference 2+j.
    gates = [None] * (2 + count)
    families = {node: tuple(sorted(masks)) for node, masks in families.items()}
    frequencies = Counter(p for family in families.values() for m in family for p in bits(m))

    def gate(op, children):
        absorbing, identity = (0, 1) if op == 'and' else (1, 0)
        children = set(children)
        if absorbing in children:
            return absorbing
        children.discard(identity)
        if not children:
            return identity
        if len(children) == 1:
            return children.pop()
        key = op, tuple(sorted(children))
        if key not in ids:
            ids[key] = len(gates)
            gates.append(key)
        return ids[key]

    @lru_cache(maxsize=None)
    def factor(family):
        if not family:
            return 0
        if family[0] == 0:
            return 1
        common = reduce(operator.and_, family)
        if common:
            residual = factor(tuple(m ^ common for m in family))
            return gate('and', [residual, *(p + 2 for p in bits(common))])
        coverage = Counter(p for m in family for p in bits(m))
        p = max(coverage, key=lambda p: (coverage[p], frequencies[p], p))
        bit = 1 << p
        low = factor(tuple(m for m in family if not m & bit))
        high = factor(tuple(m ^ bit for m in family if m & bit))
        return gate('or', (low, gate('and', (2 + p, high))))

    roots = {node: factor(families[node]) for node in sorted(families)}
    return gates, roots


def write_diagram(output, parcels, costs, budget, rewards, required, families, min_score=0, *, forced=(), forbidden=()):
    forced, forbidden = set(forced), set(forbidden)
    n = len(parcels)
    if forced & forbidden or not (forced | forbidden) <= set(range(n)):
        raise ValueError('forced and forbidden parcel indices must be valid and disjoint')
    if not 0 <= min_score <= sum(rewards.values()):
        raise ValueError('minimum score must be in the reward domain')
    if forced or forbidden:
        families = branch_supports(parcels, costs, budget, families, forced, forbidden)
    gates, roots = factor_families(families, n)

    def linear(indices, coeffs, lo, hi):
        return f'constraints {{ linear {{ vars: {indices} coeffs: {coeffs} domain: [{lo}, {hi}] }} }}'

    def clause(lits):
        return f'constraints {{ bool_or {{ literals: {lits} }} }}'

    def guarded_and(guard, lits):
        return f'constraints {{ enforcement_literal: {guard} bool_and {{ literals: {lits} }} }}'

    # Parcel indices start at zero in the native response. Nonconstant diagram
    # references differ from their native indices by two.
    variables = [f'variables {{ name: "{name}" domain: [{int(i in forced)}, {int(i not in forbidden)}] }}'
                 for i, name in enumerate(parcels)]
    rows = [linear(list(range(n)), [costs[p] for p in parcels], 0, budget)]
    for i in range(n + 2, len(gates)):
        op, children = gates[i]
        idx = i - 2
        args = [j - 2 for j in children]
        variables.append(f'variables {{ name: "{op}_{idx}" domain: [0, 1] }}')
        if op == 'and':
            rows.append(guarded_and(idx, args))
            rows.append(clause([idx, *(-j - 1 for j in args)]))
        else:
            rows.append(clause([-idx - 1, *args]))
            rows.append(guarded_and(-idx - 1, [-j - 1 for j in args]))
    for root in sorted({roots[i] for i in required} - {1}):
        rows.append(clause([] if root == 0 else [root - 2]))

    by_root = Counter()
    for node, weight in rewards.items():
        by_root[roots[node]] += weight
    by_root.pop(0, None)
    constant = by_root.pop(1, 0)
    idx = len(variables)
    variables.append(f'variables {{ name: "score" domain: [{min_score}, {sum(rewards.values())}] }}')
    rows.append(linear([*(k - 2 for k in by_root), idx], [*by_root.values(), -1], -constant, -constant))
    objective = f'objective {{ vars: [{idx}] coeffs: [-1] scaling_factor: -1 }}'
    output.write_text('\n'.join([f'name: "{output.stem}"', *variables, *rows, objective]) + '\n')
    print(f'{len(variables)} native variables and {len(rows)} rows for the exact support diagram')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--min-score', type=int, default=0)
    parser.add_argument('--force', type=int, nargs='+', default=(), help='Zero-based indices in sorted parcel names')
    parser.add_argument('--forbid', type=int, nargs='+', default=(), help='Zero-based indices in sorted parcel names')
    args = parser.parse_args()
    write_diagram(args.output, *affordable_supports(args.mps), args.min_score, forced=args.force, forbidden=args.forbid)


if __name__ == '__main__':
    main()
