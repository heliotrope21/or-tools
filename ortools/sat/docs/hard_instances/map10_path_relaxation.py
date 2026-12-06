"""Bound map10 with a disjunction of parcel requirements for each terminal."""
import argparse
from collections import Counter, defaultdict
from functools import reduce
from operator import and_
from pathlib import Path

from map10_diagram import affordable_supports, bits, minimal_masks


def cluster_paths(family, limit, *, prefer_frequent=False):
    """Every original path contains the common parcels of its final group."""
    if len(family) <= limit:
        return family
    groups = [family]
    while len(groups) < limit:
        index = max(range(len(groups)), key=lambda i: len(groups[i]))
        paths = groups.pop(index)
        common = reduce(and_, paths)
        frequency = Counter(p for path in paths for p in bits(path ^ common))
        # Case models favor the more frequent parcel on equally balanced
        # splits. Global hull models use the parcel index to break that tie.
        pivot = max(frequency, key=lambda p: (min(frequency[p], len(paths) - frequency[p]),
                                               frequency[p] if prefer_frequent else 0, -p))
        bit = 1 << pivot
        groups.extend([tuple(m for m in paths if m & bit), tuple(m for m in paths if not m & bit)])
    return minimal_masks({reduce(and_, paths) for paths in groups})


def projected_paths(family, count):
    if not family:
        return ()
    # Give the shortest paths first choice of a parcel. This also retains
    # paths that use rare parcels left out by a global frequency cutoff.
    common = reduce(and_, family)
    remaining = [m ^ common for m in family]
    frequency = Counter(p for m in remaining for p in bits(m))
    projection = common
    for _ in range(count):
        if not any(remaining):
            break
        shortest = min((m for m in remaining if m), key=lambda m: (m.bit_count(), m))
        p = max(bits(shortest), key=lambda p: (frequency[p], -p))
        projection |= 1 << p
        remaining = [m & ~(1 << p) for m in remaining]
    return minimal_masks({m & projection for m in family})


def write_model(output, data, limit, projected, floor, ceiling):
    parcels, costs, budget, rewards, required, families = data
    groups = Counter()
    forced = set()
    for node, paths in families.items():
        approximations = {tuple(sorted(cluster_paths(paths, limit)))}
        if projected:
            approximations.add(tuple(sorted(projected_paths(paths, projected))))
        key = tuple(sorted(approximations))
        groups[key] += rewards.get(node, 0)
        if node in required:
            forced.add(key)
    variables, rows = [], []
    def var(name, lo, hi):
        variables.append(f'variables {{ name: "{name}" domain: [{lo}, {hi}] }}')
        return len(variables) - 1
    def row(ids, coeffs, lo, hi):
        rows.append(f'constraints {{ linear {{ vars: {ids} coeffs: {coeffs} domain: [{lo}, {hi}] }} }}')
    for p in parcels:
        var(p, 0, 1)
    row(list(range(len(parcels))), [costs[p] for p in parcels], 0, budget)
    weights = {}
    for i, (group, weight) in enumerate(sorted(groups.items())):
        reward = var(f'terminal_{i}', int(group in forced), 1)
        if weight:
            weights[reward] = weight
        for j, offers in enumerate(group):
            choices = [var(f'path_{i}_{j}_{k}', 0, 1) for k in range(len(offers))]
            row(choices + [reward], [1] * len(choices) + [-1], 0, 0)
            needs = defaultdict(list)
            for choice, offer in zip(choices, offers, strict=True):
                for p in bits(offer):
                    needs[p].append(choice)
            for p, uses in needs.items():
                row(uses + [p], [1] * len(uses) + [-1], -1, 0)
    score = var('score', floor, ceiling)
    row([*weights, score], [*weights.values(), -1], 0, 0)
    output.write_text('\n'.join([f'name: "{output.stem}"', *variables, *rows,
                                f'objective {{ vars: [{score}] coeffs: [-1] scaling_factor: -1 }}']) + '\n')
    print(f'{len(groups)} reward groups, {len(variables)} variables, {len(rows)} rows')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--groups', type=int, default=8)
    parser.add_argument('--project', type=int, default=12)
    parser.add_argument('--floor', type=int, default=0)
    args = parser.parse_args()
    if args.groups < 1 or args.project < 0 or args.floor < 0:
        parser.error('invalid grouping or score limit')
    data = affordable_supports(args.source)
    write_model(args.output, data, args.groups, args.project, args.floor, sum(data[3].values()))
