"""Condition map10 reachability rewards on selected high-impact parcels.

A reward can be charged to any parcel that every surviving path must buy.
The resulting fractional knapsack bounds are valid for every completion.
"""

import argparse
from collections import Counter
from fractions import Fraction
from functools import cache
from pathlib import Path

from map10_reachability import build_reachability
from reblock_prefix import clause, linear_constraint


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def required_parcels(gates, rewards, forced, chosen, available, cost):
    """Return rewarded compulsory masks, using -1 to denote unreachable gates."""
    must = [-1] * len(gates)
    must[1] = 0
    for i, gate in enumerate(gates[2:], 2):
        op, children = gate
        if op == 'parcel':
            bit = 1 << children[0]
            if forced & bit:
                mask = 0 if chosen & bit else -1
            else:
                mask = bit
        elif op == 'and':
            mask = 0
            for child in children:
                mask |= must[child]
        else:
            mask = -1
            for child in children:
                mask &= must[child]
        if mask >= 0 and cost(mask) <= available:
            must[i] = mask
    grouped = Counter()
    for i, weight in rewards.items():
        if must[i] >= 0:
            grouped[must[i]] += weight
    return grouped


def charge_bound(grouped, costs, available):
    """Charge each reward once, splitting it among its compulsory parcels."""
    scale = 1_000_000
    unconstrained = grouped.get(0, 0)
    upper = sum(grouped.values())
    groups = sorted((mask.bit_count(), mask, weight) for mask, weight in grouped.items() if mask)
    for price in (2, 4, 6, 8, 10):
        charges = [0] * len(costs)
        for _, mask, weight in groups:
            remaining = scale * weight
            parcels = sorted(bits(mask), key=lambda p: charges[p] - price * costs[p])
            for p in parcels:
                allocation = min(remaining, max(0, price * costs[p] - charges[p]))
                charges[p] += allocation
                remaining -= allocation
                if remaining == 0:
                    break
            if remaining:
                # A formerly uncharged tail can still be assigned to any
                # mandatory parcel. Its full cost limits its knapsack gain.
                p = max(parcels, key=costs.__getitem__)
                charges[p] += remaining
        money = available
        profit = 0
        for p in sorted(range(len(costs)), key=lambda p: Fraction(charges[p], costs[p]), reverse=True):
            take = min(money, costs[p])
            profit += (charges[p] * take) // costs[p]
            money -= take
            if not money:
                break
        upper = min(upper, unconstrained + profit // scale)
    return upper


def partition_bounds(circuit, size):
    parcels, weights, budget, gates, _, rewards, _ = circuit
    costs = [weights[p] for p in parcels]

    @cache
    def cost(mask):
        return sum(costs[p] for p in bits(mask))

    root = required_parcels(gates, rewards, 0, 0, budget, cost)
    frequency = Counter()
    for mask, weight in root.items():
        for p in bits(mask):
            frequency[p] += weight
    core = sorted(range(len(parcels)), key=lambda p: (-frequency[p], p))[:size]
    fixed = sum(1 << p for p in core)
    upper = []
    for state in range(1 << size):
        chosen = sum(1 << core[i] for i in bits(state))
        available = budget - cost(chosen)
        if available < 0:
            upper.append(0)
            continue
        grouped = required_parcels(gates, rewards, fixed, chosen, available, cost)
        upper.append(charge_bound(grouped, costs, available))
    return core, upper


def write_native(path, circuit, core, upper, target):
    parcels, costs, budget, gates, active, rewards, required = circuit
    variables = [f'variables {{ name: "{p}" domain: [0, 1] }}' for p in parcels]
    rows = [linear_constraint('budget', dict(enumerate(costs[p] for p in parcels)), 0, budget)]
    refs = {}
    for value in (0, 1):
        refs[value] = len(variables)
        variables.append(f'variables {{ name: "constant_{value}" domain: [{value}, {value}] }}')
    for node in sorted(active):
        if node <= 1:
            continue
        op, children = gates[node]
        if op == 'parcel':
            refs[node] = children[0]
            continue
        g = len(variables)
        refs[node] = g
        variables.append(f'variables {{ name: "gate_{node}" domain: [0, 1] }}')
        literals = [refs[c] for c in children]
        # AND uses positive children, OR is the negation of an AND of negations.
        if op == 'or':
            literals = [-v - 1 for v in literals]
            g = -g - 1
        rows.append(f'constraints {{ enforcement_literal: {g} bool_and {{ literals: {literals} }} }}')
        rows.append(clause([g, *(-v - 1 for v in literals)]))
    for node in sorted(required):
        rows.append(clause([refs[node]]))
    score = len(variables)
    variables.append(f'variables {{ name: "score" domain: [{target}, {sum(rewards.values())}] }}')
    terms = Counter()
    for node, w in rewards.items():
        terms[refs[node]] += w
    terms[score] = -1
    rows.append(linear_constraint('score', terms, 0, 0))
    rows.append(linear_constraint('partition_bound', {score: 1}, 0, max(upper)))
    for state, bound in enumerate(upper):
        selected = [p if state & (1 << j) else -p - 1 for j, p in enumerate(core)]
        if bound < target:
            rows.append(clause([-lit - 1 for lit in selected]))
        elif bound < max(upper):
            rows.append(f'constraints {{ name: "partition_{state}" enforcement_literal: {selected} '
                        f'linear {{ vars: [{score}] coeffs: [1] domain: [0, {bound}] }} }}')
    objective = f'objective {{ vars: [{score}] coeffs: [-1] scaling_factor: -1 }}'
    path.write_text('\n'.join([f'name: "{path.stem}"', *variables, *rows, objective]) + '\n')
    print(f'{len(variables)} native variables, {len(rows)} rows')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--core-size', type=int, default=6)
    parser.add_argument('--support-limit', type=int, default=6)
    parser.add_argument('--target', type=int, default=0, help='minimum sought reachability score')
    args = parser.parse_args()
    if args.support_limit < 0:
        parser.error('expected a nonnegative support limit')
    circuit = build_reachability(args.mps, args.support_limit)
    if not 0 <= args.core_size <= len(circuit[0]) or not 0 <= args.target <= sum(circuit[5].values()):
        parser.error('core size or score target outside the model domain')
    core, upper = partition_bounds(circuit, args.core_size)
    print('Core parcels:', [circuit[0][i] for i in core])
    print(f'{len(upper)} states, minimum bound {min(upper)}, maximum bound {max(upper)}')
    print(f'{sum(b < args.target for b in upper)} states below {args.target}')
    write_native(args.output, circuit, core, upper, args.target)


if __name__ == '__main__':
    main()
