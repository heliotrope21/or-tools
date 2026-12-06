"""Build a local upper bound by covering affordable paths with omitted parcels."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random

from map10_cut_master import selected_parcels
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


def write_branch(output, data, reference, bought, banned, samples, floor, probes=(), *, probe_choices=()):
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
    full = (1 << len(parcels)) - 1
    portfolios = []
    choices = [(report, selected_parcels(report)) for report in probes]
    choices.extend((f'saved portfolio {i}', set(names)) for i, names in enumerate(probe_choices, 1))
    for report, selected in choices:
        if not set(bought) <= selected <= index.keys() or selected.intersection(banned):
            raise ValueError(f'{report}: portfolio does not satisfy these fixed parcel choices')
        if sum(costs[p] for p in selected) > budget:
            raise ValueError(f'{report}: portfolio exceeds the budget')
        portfolio = sum(1 << index[p] for p in selected)
        portfolios.append((report, portfolio))
        orders.append(full ^ portfolio)
    cache = {}
    for family in set(residual.values()):
        cache[family] = path_cuts(family, orders)
    for report, portfolio in portfolios:
        score = 0
        for node, paths in residual.items():
            reachable = any(mask & portfolio == mask for mask in paths)
            allowed = all(any(portfolio & (1 << p) for p in cut) for cut in cache[paths])
            if reachable != allowed:
                raise ValueError(f'{report}: incomplete separation for terminal {node}')
            if reachable:
                score += rewards.get(node, 0)
        print(f'{report}: separated all terminals at exact portfolio score {score}', flush=True)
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
    parser.add_argument('--probe', action='append', type=Path, default=[], metavar='RESULT',
                        help='Include the omitted parcels of a native projection solution, repeat for each round')
    args = parser.parse_args()
    write_branch(args.output, affordable_supports(args.mps), json.loads(args.reference.read_text()),
                 args.buy, args.ban, args.samples, args.floor, args.probe)
