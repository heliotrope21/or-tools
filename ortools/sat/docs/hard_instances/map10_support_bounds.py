"""Bound map10 rewards by finding small sets of parcels that intersect every support.

Making all other parcels available maximizes a monotone reachability expression.
If a terminal is unreachable in this assignment, every affordable support for
the terminal uses at least one of the unavailable parcels.
"""

import argparse
from collections import Counter
from functools import reduce
from itertools import combinations, islice
import operator
from pathlib import Path

from map10_reachability import build_reachability


def parcel_blockers(parcel_count, gates, active, outputs, degree):
    """Find every inclusion-minimal blocking set with at most degree members."""
    ordered = [(node, *gates[node]) for node in sorted(active) if node >= 2]
    blockers = {node: [] for node in outputs}
    for size in range(degree + 1):
        # Each bit represents an assignment with the listed parcels unavailable.
        candidates = combinations(range(parcel_count), size)
        smaller = {node: list(sets) for node, sets in blockers.items()}
        while batch := list(islice(candidates, 4096)):
            full = (1 << len(batch)) - 1
            absent = [0] * parcel_count
            for i, parcels in enumerate(batch):
                for p in parcels:
                    absent[p] |= 1 << i
            blocked = {0: full, 1: 0}
            for node, op, args in ordered:
                if op == 'parcel':
                    blocked[node] = absent[args[0]]
                else:
                    combine = operator.or_ if op == 'and' else operator.and_
                    blocked[node] = reduce(combine, map(blocked.__getitem__, args))
            for node in outputs:
                fresh = blocked[node]
                for prior in smaller[node]:
                    if not fresh:
                        break
                    fresh &= ~reduce(operator.and_, (absent[p] for p in prior), full)
                while fresh:
                    bit = fresh & -fresh
                    blockers[node].append(batch[bit.bit_length() - 1])
                    fresh ^= bit
    return blockers


def write_projection(output, parcels, costs, budget, rewards, required, blockers, min_score):
    blockers = {node: tuple(sorted({tuple(sorted(cut)) for cut in cuts}, key=lambda cut: (len(cut), cut)))
                for node, cuts in blockers.items()}
    if not 0 <= min_score <= sum(rewards.values()):
        raise ValueError('minimum score must be in the reward domain')
    groups = Counter()
    for node, weight in rewards.items():
        groups[blockers[node]] += weight

    n = len(parcels)
    variables = [f'variables {{ name: "{p}" domain: [0, 1] }}' for p in parcels]
    constraints = []

    def linear(indices, coeffs, lo, hi):
        return f'linear {{ vars: {indices} coeffs: {coeffs} domain: [{lo}, {hi}] }}'

    def clause(lits):
        return f'constraints {{ bool_or {{ literals: {lits} }} }}'

    costs = [costs[p] for p in parcels]
    constraints.append('constraints { ' + linear(list(range(n)), costs, 0, budget) + ' }')
    for cut in sorted({cut for node in required for cut in blockers[node]}):
        constraints.append(clause(list(cut)))

    coefs = Counter()
    always = 0
    for cuts, value in sorted(groups.items()):
        if () in cuts:
            continue
        if not cuts:
            always += value
        elif len(cuts) == 1 and len(cuts[0]) == 1:
            coefs[cuts[0][0]] += value
        else:
            reward = len(variables)
            variables.append(f'variables {{ name: "reachable_{reward}" domain: [0, 1] }}')
            for cut in cuts:
                constraints.append(clause([-reward - 1, *cut]))
            coefs[reward] = value
    # Every true reward in the exact model satisfies these implications.
    # Maximizing therefore gives an upper bound on its reachable count.
    score = len(variables)
    variables.append(f'variables {{ name: "score" domain: [{min_score}, {sum(rewards.values())}] }}')
    constraints.append('constraints { ' + linear([*coefs, score], [*coefs.values(), -1], -always, -always) + ' }')
    objective = f'objective {{ vars: [{score}] coeffs: [-1] scaling_factor: -1 }}'
    output.write_text('\n'.join([f'name: "{output.stem}"', *variables, *constraints, objective]) + '\n')
    counts = Counter(len(cut) for cuts in blockers.values() for cut in cuts)
    print(f'{len(groups)} collections of blockers, occurrences by size {dict(sorted(counts.items()))}, '
          f'{len(variables)} variables, {len(constraints)} rows')


def write_bound(source, output, degree, min_score):
    parcels, costs, budget, gates, active, rewards, required = build_reachability(source, 6)
    blockers = parcel_blockers(len(parcels), gates, active, rewards.keys() | required, degree)
    write_projection(output, parcels, costs, budget, rewards, required, blockers, min_score)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--degree', type=int, choices=(1, 2, 3), default=2)
    parser.add_argument('--min-score', type=int, default=0, help='Restrict the search to scores at least this high')
    args = parser.parse_args()
    write_bound(args.mps, args.output, args.degree, args.min_score)


if __name__ == '__main__':
    main()
