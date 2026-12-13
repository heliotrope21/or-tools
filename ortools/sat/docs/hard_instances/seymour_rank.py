"""Separate lifted small set-cover inequalities for Seymour's large component."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

from seymour_components import components
from seymour_reduce import load, reduce_cover, write_cover

SCALE = 10000


def cover_cost(rows, weights):
    """Minimum weight covering all rows using only columns in weights."""
    masks = defaultdict(int)
    for i, row in enumerate(rows):
        for v in row:
            masks[v] |= 1 << i
    options = [{(masks[v], weights[v]) for v in row if v in weights}
               for row in rows]

    @lru_cache(None)
    def cost(left):
        if not left:
            return 0
        i = (left & -left).bit_length() - 1
        return min(w + cost(left & ~cover) for cover, w in options[i])

    return cost((1 << len(rows)) - 1)


def lift(group, values):
    """Start with zero-valued columns fixed off, then release them one by one."""
    union = frozenset().union(*group)
    weights = {v: 1 for v in union if values[v]}
    k = cover_cost(group, weights)
    if sum(values[v] for v in weights) >= SCALE * k:
        return None
    for v in sorted(union - weights.keys()):
        remaining = [row for row in group if v not in row]
        weights[v] = k - cover_cost(remaining, weights)
    return tuple(sorted((v, w) for v, w in weights.items() if w)), k


def separate(rows, values, depth=12):
    if any(sum(values[v] for v in row) < SCALE for row in rows):
        raise ValueError('guide violates a covering row')
    active = [r for r in rows if 5 * sum(values[v] for v in r) <= SCALE * 6
              and max(values[v] for v in r) < SCALE]
    incident = defaultdict(set)
    for i, row in enumerate(active):
        for v in row:
            if values[v]:
                incident[v].add(i)
    cuts = {}
    for i, first in enumerate(active):
        group = [first]
        union = first
        frontier = set()
        seen = set()
        for _ in range(depth - 1):
            for v in group[-1]:
                frontier.update(incident[v])
            seen.add(i)
            frontier.difference_update(seen)
            if not frontier:
                break

            def key(j):
                new = active[j] - union
                return sum(values[v] for v in new), len(new), j

            i = min(frontier, key=key)
            group.append(active[i])
            union = union | active[i]
            if len(group) >= 3:
                cut = lift(group, values)
                if cut:
                    cuts[cut] = tuple(group)
    return cuts


def generate(source, witness, response, output):
    _, rows = reduce_cover(load(source))
    names, large = components(rows)[-1]
    ids = {v: i for i, v in enumerate(names)}
    indexed = [frozenset(ids[v] for v in row) for row in large]
    # Use the full reduced-model guide from seymour_cycles.py.
    bits = map(int, re.findall(r'^solution: (-?\d+)$', response.read_text(), re.M))
    guide = dict(zip(sorted(set().union(*rows)), bits, strict=True))
    if not all(0 <= x <= SCALE for x in guide.values()):
        raise ValueError('invalid fractional guide')
    cuts = separate(indexed, [guide[v] for v in names])
    seed = set(json.loads(witness.read_text())).intersection(names)
    write_cover(output, large, set(), seed)
    with output.open('a') as out:
        for (terms, k), group in sorted(cuts.items()):
            # Recheck with every column available, including those priced at zero.
            weights = dict.fromkeys(frozenset().union(*group), 0)
            weights.update(terms)
            if cover_cost(group, weights) != k:
                raise ValueError('invalid lifted inequality')
            indices, coefs = zip(*terms)
            print(f'constraints {{ linear {{ vars: {list(indices)} coeffs: {list(coefs)} domain: [{k}, {sum(coefs)}] }} }}', file=out)
    print(len(cuts), 'cuts by lower bound:', Counter(k for _, k in cuts))
    print(sum(max(w for _, w in terms) > 1 for terms, _ in cuts), 'non-unit cuts')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'witness', 'response', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    generate(args.source, args.witness, args.response, args.output)
