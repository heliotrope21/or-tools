"""Separate map10 terminal rewards from parcel deletions on the reachability circuit."""

import argparse
from collections import Counter
from functools import reduce
import json
import operator
from pathlib import Path
import random
import re

from map10_reachability import build_reachability
from map10_support_bounds import parcel_blockers, write_projection


def selected_parcels(report):
    """The reported portfolio is a probe. All cuts are derived again from the circuit."""
    result = json.loads(report.read_text())
    if result['status'] not in ('FEASIBLE', 'OPTIMAL'):
        raise ValueError('a probe result must contain a portfolio')
    names = re.findall(r'^variables \{ name: "([^"]+)"', Path(result['instance']).read_text(), re.M)
    response = (report.parent / result['response']).read_text()
    values = map(int, re.findall(r'^solution: (-?\d+)$', response, re.M))
    return {n for n, value in zip(names, values, strict=True) if n.startswith('y_') and value}


def indices(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def deletion_proofs(order, count, available, preference):
    # 0 as a certificate means "always false"; None means reachable.
    proof = [0, None] + [None] * (count - 2)
    for node, op, children in order:
        if op == 'parcel':
            p, = children
            if not available & (1 << p):
                proof[node] = 1 << p
        elif op == 'and':
            choices = (proof[c] for c in children if proof[c] is not None)
            proof[node] = min(choices, key=lambda m: (m.bit_count(), (m & preference).bit_count(), m),
                              default=None)
        elif all(proof[c] is not None for c in children):
            proof[node] = reduce(operator.or_, (proof[c] for c in children), 0)
    return proof


def add_cut(family, mask):
    if mask not in family and not any(known & mask == known for known in family):
        family.difference_update([known for known in family if known & mask == mask])
        family.add(mask)


def generate(source, output, witness, reports, samples, seed, degree, floor):
    names, costs, budget, gates, active, rewards, required = build_reachability(source, 6)
    index = {name: p for p, name in enumerate(names)}
    reference = set(json.loads(witness.read_text()))
    if not reference <= index.keys():
        raise ValueError('unrecognized reference parcel')
    observed = [reference, *(selected_parcels(report) for report in reports)]
    if any(not probe <= index.keys() for probe in observed):
        raise ValueError('unrecognized probe parcel')
    order = [(n, *gates[n]) for n in sorted(active) if n >= 2]
    base = parcel_blockers(len(names), gates, active, rewards.keys() | required, degree)
    families = {n: {sum(1 << p for p in cut) for cut in cuts} for n, cuts in base.items()}
    rng = random.Random(seed)
    full = (1 << len(names)) - 1
    anchors = [sum(1 << index[y] for y in probe) for probe in observed]
    def separate(mask):
        proofs = deletion_proofs(order, len(gates), mask, rng.getrandbits(len(names)))
        for node, collection in families.items():
            if proofs[node] is not None:
                add_cut(collection, proofs[node])
        return sum(w for n, w in rewards.items() if proofs[n] is None)
    for i, anchor in enumerate(anchors):
        actual = separate(anchor)
        spent = sum(costs[names[p]] for p in indices(anchor))
        print(f'Probe {i}: spent {spent}/{budget}, maximal circuit reward {actual}')
    for i in range(samples):
        anchor = anchors[i % len(anchors)]
        # Probe both nearby portfolios and denser sets to expose different blockers.
        density = (0.03, 0.08, 0.16, 0.35, 0.55, 0.75)[i % 6]
        keep = (0.5, 0.75, 0.9, 1.0)[(i // 6) % 4]
        mask = sum(1 << p for p in range(len(names))
                   if rng.random() < (keep if anchor & (1 << p) else density))
        separate(mask & full)
    counts = Counter(mask.bit_count() for cuts in families.values() for mask in cuts)
    print('Cut sizes:', sorted(counts.items()))
    write_projection(output, names, costs, budget, rewards, required,
                     {n: [tuple(indices(m)) for m in cuts] for n, cuts in families.items()}, floor)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('witness', type=Path)
    parser.add_argument('--probe', action='append', type=Path, default=[])
    parser.add_argument('--samples', type=int, default=96)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--degree', type=int, choices=(1, 2, 3), default=2)
    parser.add_argument('--min-score', type=int, default=495)
    args = parser.parse_args()
    if args.samples < 0:
        parser.error('--samples must be nonnegative')
    generate(args.mps, args.output, args.witness, args.probe, args.samples, args.seed, args.degree, args.min_score)


if __name__ == '__main__':
    main()
