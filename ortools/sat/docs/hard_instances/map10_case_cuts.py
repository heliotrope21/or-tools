"""Build a local upper bound by covering affordable paths with omitted parcels."""
import argparse
from collections import Counter
import json
import operator
from pathlib import Path
import random

from map10_diagram import affordable_supports, bits, branch_supports
from map10_support_bounds import write_projection


def path_cuts(paths, orders, degree=3):
    if not paths:
        return [()]
    if 0 in paths:
        return []
    covers = Counter()
    for i, mask in enumerate(paths):
        for p in bits(mask):
            covers[p] |= 1 << i
    all_paths = (1 << len(paths)) - 1
    cuts = set()
    def search(chosen, remaining, depth):
        if not remaining:
            cuts.add(chosen)
        elif depth:
            first = (remaining & -remaining).bit_length() - 1
            for p in bits(paths[first]):
                search(chosen | (1 << p), remaining & ~covers[p], depth - 1)
    search(0, all_paths, degree)
    for omitted in orders:
        remaining = all_paths
        chosen = 0
        while remaining:
            first = (remaining & -remaining).bit_length() - 1
            candidates = paths[first] & omitted
            if not candidates:
                break
            p = max(bits(candidates), key=lambda p: (covers[p] & remaining).bit_count())
            remaining &= ~covers[p]
            chosen |= 1 << p
        if not remaining:
            cuts.add(chosen)
    minimal = []
    for mask in sorted(cuts, key=lambda m: (m.bit_count(), m)):
        if not any(mask & old == old for old in minimal):
            minimal.append(mask)
    return [tuple(bits(m)) for m in minimal]


def write_branch(output, data, reference, bought, banned, samples, floor):
    parcels, costs, budget, rewards, required, families = data
    index = {v: i for i, v in enumerate(parcels)}
    forced = {index[v] for v in bought}
    forbidden = {index[v] for v in banned}
    if forced & forbidden:
        raise ValueError('inconsistent parcel decisions')
    residual = branch_supports(parcels, costs, budget, families, forced, forbidden)
    rng = random.Random(17)
    anchor = set(reference)
    orders = [sum(1 << i for i, name in enumerate(parcels) if name not in anchor)]
    for i in range(samples):
        keep = (0.15, 0.35, 0.65, 0.95)[i % 4]
        density = (0.05, 0.15, 0.3, 0.5)[(i // 4) % 4]
        orders.append(sum(1 << p for p, name in enumerate(parcels)
                          if rng.random() >= (keep if name in anchor else density)))
    cache = {}
    for family in set(residual.values()):
        cache[family] = path_cuts(family, orders)
    write_projection(output, parcels, costs, budget, rewards, required,
                     {n: cache[f] for n, f in residual.items()}, floor)
    with output.open('a') as out:
        for p in sorted(forced | forbidden):
            lit = p if p in forced else -p - 1
            out.write(f'constraints {{ bool_or {{ literals: [{lit}] }} }}\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('reference', type=Path)
    parser.add_argument('--buy', nargs='*', default=[])
    parser.add_argument('--ban', nargs='*', default=[])
    parser.add_argument('--samples', type=int, default=48)
    parser.add_argument('--floor', type=int, default=496)
    args = parser.parse_args()
    write_branch(args.output, affordable_supports(args.mps), json.loads(args.reference.read_text()),
                 args.buy, args.ban, args.samples, args.floor)
