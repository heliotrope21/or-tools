"""Split map10 by parcel purchases and upper-bound every branch from its affordable paths."""

import argparse
from collections import Counter
from functools import cache, reduce
import json
import operator
from pathlib import Path

from map10_diagram import affordable_supports, bits, minimal_masks
from map10_partition import charge_bound
from map10_path_relaxation import cluster_paths
from reblock_prefix import clause, linear_constraint


def summary(families, rewards):
    mandatory = Counter()
    frequency = Counter()
    for node, reward in rewards.items():
        if families[node]:
            must = reduce(operator.and_, families[node])
            mandatory[must] += reward
            for p in bits(must):
                frequency[p] += reward
    return mandatory, frequency


def write_case(path, names, costs, budget, families, rewards, required, bought, banned, bound, score_floor, limit, caps):
    variables = [f'variables {{ name: "{name}" domain: [{int(bool(bought & (1 << p)))}, '
                 f'{int(not banned & (1 << p))}] }}' for p, name in enumerate(names)]
    rows = [linear_constraint('budget', dict(enumerate(costs)), 0, budget)]
    score = len(variables)
    variables.append(f'variables {{ name: "score" domain: [{score_floor}, {sum(rewards.values())}] }}')
    rows.append(linear_constraint('remaining_budget_bound', {score: 1}, 0, bound))
    if bound >= score_floor:
        grouped = Counter()
        required_terms = set()
        for node, family in families.items():
            projected = cluster_paths(family, limit, prefer_frequent=True)
            if node in rewards:
                grouped[projected] += rewards[node]
            if node in required:
                required_terms.add(projected)
        refs = {}

        def support(mask):
            if mask.bit_count() == 1:
                return mask.bit_length() - 1
            if mask not in refs:
                lit = len(variables)
                refs[mask] = lit
                variables.append(f'variables {{ name: "support_{lit}" domain: [0, 1] }}')
                rows.append(f'constraints {{ enforcement_literal: {lit} bool_and {{ literals: {list(bits(mask))} }} }}')
            return refs[mask]

        coefs = Counter()
        constant = grouped.pop((0,), 0)
        grouped.pop((), None)
        for family in sorted(required_terms | grouped.keys()):
            if family == (0,):
                continue
            terms = [support(m) for m in family]
            if family in required_terms:
                rows.append(clause(terms))
            if family not in grouped:
                continue
            if len(terms) == 1:
                coefs[terms[0]] += grouped[family]
            else:
                v = len(variables)
                variables.append(f'variables {{ name: "reward_{v}" domain: [0, 1] }}')
                coefs[v] += grouped[family]
                rows.append(clause([-v - 1, *terms]))
        coefs[score] = -1
        rows.append(linear_constraint('reward_count', coefs, -constant, -constant))
    for positive, negative, cap in caps:
        lits = [*bits(positive), *(-p - 1 for p in bits(negative))]
        if cap < score_floor:
            rows.append(clause([-lit - 1 for lit in lits]))
        elif cap < bound:
            rows.append(f'constraints {{ enforcement_literal: {lits} linear {{ vars: [{score}] coeffs: [1] '
                        f'domain: [0, {cap}] }} }}')
    obj = f'objective {{ vars: [{score}] coeffs: [-1] scaling_factor: -1 }}'
    path.write_text('\n'.join([f'name: "{path.stem}"', *variables, *rows, obj]) + '\n')


def generate(source, folder, depth, limit, floor, bound_depth, bound_stop):
    parcels, raw_costs, budget, rewards, required, root = affordable_supports(source)
    costs = [raw_costs[p] for p in parcels]
    if not 0 <= floor <= sum(rewards.values()) or not 0 <= depth <= len(parcels) or limit < 1:
        raise ValueError('invalid depth, family projection limit, or score floor')
    folder.mkdir(parents=True, exist_ok=True)
    manifest = {}

    @cache
    def cost(mask):
        return sum(costs[p] for p in bits(mask))

    def children(families, pivot, remaining):
        bit = 1 << pivot
        outside = {n: tuple(m for m in ff if not m & bit) for n, ff in families.items()}
        money = remaining - costs[pivot]
        inside = {n: minimal_masks({m & ~bit for m in ff if cost(m & ~bit) <= money}) for n, ff in families.items()}
        return bit, outside, inside, money

    def subbounds(families, remaining, levels, positive, negative):
        mandatory, frequency = summary(families, rewards)
        upper = charge_bound(mandatory, costs, remaining) if remaining >= 0 else 0
        if levels == 0 or upper < bound_stop or not frequency:
            return [(positive, negative, upper)]
        pivot = max(frequency, key=lambda p: (frequency[p], -p))
        bit, outside, inside, money = children(families, pivot, remaining)
        return (subbounds(outside, remaining, levels - 1, positive, negative | bit)
                + subbounds(inside, money, levels - 1, positive | bit, negative))

    def visit(name, families, bought, banned, remaining, level):
        mandatory, frequency = summary(families, rewards)
        upper = charge_bound(mandatory, costs, remaining) if remaining >= 0 else 0
        if level == depth or upper < floor or not frequency:
            path = folder / f'{name}.pbtxt'
            caps = subbounds(families, remaining, bound_depth, 0, 0) if upper >= bound_stop and bound_depth else []
            upper = min(upper, max((x[2] for x in caps), default=upper))
            write_case(path, parcels, costs, budget, families, rewards, required,
                       bought, banned, upper, floor, limit, caps)
            manifest[name] = dict(bought=[parcels[p] for p in bits(bought)], banned=[parcels[p] for p in bits(banned)],
                                  bound=upper, conditional_bounds=len(caps), file=path.name)
            print(f'{name}: bound {upper}', flush=True)
            return
        pivot = max(frequency, key=lambda p: (frequency[p], -p))
        bit, outside, inside, money = children(families, pivot, remaining)
        visit(name + '0', outside, bought, banned | bit, remaining, level + 1)
        visit(name + '1', inside, bought | bit, banned, money, level + 1)

    visit('case', root, 0, 0, budget, 0)
    (folder / 'cases.json').write_text(json.dumps(manifest, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--depth', type=int, default=3)
    parser.add_argument('--supports', type=int, default=10)
    parser.add_argument('--min-score', type=int, default=496)
    parser.add_argument('--bound-depth', type=int, default=0, help='inner subpartition depth for budget bounds')
    parser.add_argument('--bound-stop', type=int, help='skip subdivision when already below this score')
    args = parser.parse_args()
    if args.bound_depth < 0:
        parser.error('bound depth must be nonnegative')
    generate(args.mps, args.directory, args.depth, args.supports, args.min_score, args.bound_depth,
             args.min_score if args.bound_stop is None else args.bound_stop)


if __name__ == '__main__':
    main()
