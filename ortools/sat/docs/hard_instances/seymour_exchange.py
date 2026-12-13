"""Test strict improvements with a bounded number of new columns in a reduced cover."""
import argparse
import json
from itertools import combinations
from pathlib import Path

from seymour_components import components
from seymour_reduce import load, reduce_cover, write_cover


def incompatible_removals(names, rows, seed, radius):
    """Disjoint private rows require distinct additions when their owners go."""
    ids = {v: i for i, v in enumerate(names)}
    private = {ids[v]: [] for v in seed}
    for row in rows:
        owners = row & seed
        if len(owners) == 1:
            owner, = owners
            private[ids[owner]].append(sum(1 << ids[v] for v in row - seed))

    def exceeds(group):
        masks = [mask for i in group for mask in private[i]]
        if len(masks) <= radius:
            return False
        used = count = 0
        for mask in sorted(masks, key=lambda m: (m.bit_count(), m)):
            if not mask & used:
                used |= mask
                count += 1
                if count > radius:
                    return True
        return False

    available = []
    for i in sorted(private):
        if exceeds([i]):
            yield [i]
        else:
            available.append(i)
    for pair in combinations(available, 2):
        if exceeds(pair):
            yield list(pair)


def pivot_cuts(names, rows, seed, pivot, radius):
    """Bound additions outside each disjoint packing exposed by a removal."""
    private = [row - seed for row in rows if row & seed == {pivot}]
    ordered = sorted(private, key=lambda a: (len(a), sorted(a)))
    cuts = set()
    for first in private:
        union = set()
        count = 0
        for row in [first] + ordered:
            if union.isdisjoint(row):
                union.update(row)
                count += 1
        if count > radius:
            return ['constraints { bool_or {} }']
        indices = [j for j, v in enumerate(names) if v not in seed and v not in union]
        cuts.add(f'constraints {{ linear {{ vars: {indices} coeffs: {[1]*len(indices)} domain: [0,{radius-count}] }} }}')
    return sorted(cuts)


def ranked_pivot_cuts(names, rows, seed, pivot, radius):
    """For subsets of exposed rows, count required additions exactly."""
    from seymour_rank import cover_cost

    private = [row - seed for row in rows if row & seed == {pivot}]
    cuts = set()
    # Dropping rows incident to v can shrink the union without lowering rank.
    for v in [None] + sorted(set().union(*private)):
        subset = [row for row in private if v not in row]
        if not subset:
            continue
        union = frozenset().union(*subset)
        k = cover_cost(subset, dict.fromkeys(union, 1))
        if k > radius:
            return ['constraints { bool_or {} }']
        indices = [j for j, w in enumerate(names) if w not in seed and w not in union]
        cuts.add(f'constraints {{ linear {{ vars: {indices} coeffs: {[1]*len(indices)} domain: [0,{radius-k}] }} }}')
    return sorted(cuts)


def branch_constraints(names, large, seed, radius, branch, largest_first, pivot,
                       ranked=False):
    lines = []
    if (pivot or ranked) and (branch is None or branch[1] != len(seed)):
        raise ValueError('pivot cuts require a single forced removal per branch')
    if branch is not None:
        index, count = branch
        if not 0 <= index < count <= len(seed):
            raise ValueError('invalid removal branch')
        # Every strict improvement must remove a seed column. Partition by
        # the first block with an omission, ordering by private-row count.
        private = {v: 0 for v in seed}
        for row in large:
            group = row & seed
            if len(group) == 1:
                private[next(iter(group))] += 1
        order = sorted(seed, key=lambda v: (-private[v] if largest_first else private[v], v))
        lo = len(order) * index // count
        hi = len(order) * (index + 1) // count
        for v in order[:lo]:
            lines.append(f'constraints {{ bool_or {{ literals: [{names.index(v)}] }} }}')
        omitted = [-names.index(v) - 1 for v in order[lo:hi]]
        lines.append(f'constraints {{ bool_or {{ literals: {omitted} }} }}')
        if pivot:
            lines.extend(pivot_cuts(names, large, seed, order[lo], radius))
        if ranked:
            lines.extend(ranked_pivot_cuts(names, large, seed, order[lo], radius))
    return lines


def build(source, witness, output, radius, minimal, exact=False, branch=None,
          packing=False, largest_first=False, pivot=False):
    _, rows = reduce_cover(load(source))
    names, large = components(rows)[-1]
    seed = set(json.loads(witness.read_text())).intersection(names)
    if any(row.isdisjoint(seed) for row in large):
        raise ValueError('seed does not cover the largest component')
    write_cover(output, large, set())
    outside = [i for i, v in enumerate(names) if v not in seed]
    lines = output.read_text().splitlines()
    objective = lines.pop()
    if not objective.startswith('objective {'):
        raise ValueError('missing objective')
    for indices, limit in ((outside, radius), (list(range(len(names))), len(seed) - 1)):
        lines.append(f'constraints {{ linear {{ vars: {indices} coeffs: {[1]*len(indices)} domain: [0, {limit}] }} }}')
    if exact:
        # This branch assumes all smaller exchanges have been excluded.
        retained = [i for i, v in enumerate(names) if v in seed]
        for indices, count in ((outside, radius), (retained, len(seed) - radius - 1)):
            lines.append(f'constraints {{ linear {{ vars: {indices} coeffs: {[1]*len(indices)} domain: [{count}, {count}] }} }}')
    if minimal:
        # Consider a strictly better cover minimizing added columns, then
        # maximizing retained seed columns. It drops exactly radius_used + 1.
        # Each new column must be indispensable even after restoring any
        # single seed column. Witness this with fully dropped owner sets.
        ids = {v: i for i, v in enumerate(names)}
        owners = {}
        additions = {v: set() for v in names if v not in seed}
        next_id = len(names)
        for row in large:
            group = tuple(sorted(ids[v] for v in row & seed))
            if len(group) > radius + 1:
                continue
            if group not in owners:
                if len(group) == 1:
                    owners[group] = -group[0] - 1
                else:
                    lit = next_id
                    next_id += 1
                    owners[group] = lit
                    lines.append('variables { domain: [0, 1] }')
                    lines.append(f'constraints {{ enforcement_literal: {lit} bool_and {{ literals: {[-j-1 for j in group]} }} }}')
            for v in row - seed:
                additions[v].add(group)
        for v, groups in additions.items():
            def require_group(choices):
                lits = [-ids[v] - 1, *(owners[g] for g in sorted(choices))]
                lines.append(f'constraints {{ bool_or {{ literals: {lits} }} }}')
            require_group(groups)
            for old in sorted({i for group in groups for i in group}):
                require_group(g for g in groups if old not in g)
    if packing:
        conflicts = list(incompatible_removals(names, large, seed, radius))
        print(len(conflicts), 'private-row conflicts')
        for conflict in conflicts:
            lines.append(f'constraints {{ bool_or {{ literals: {conflict} }} }}')
    lines.extend(branch_constraints(names, large, seed, radius, branch, largest_first, pivot))
    output.write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('witness', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--radius', type=int, required=True)
    parser.add_argument('--minimal', action='store_true')
    parser.add_argument('--exact', action='store_true',
                        help='Assume smaller improvements excluded, require exactly r additions and r+1 removals')
    parser.add_argument('--branch', nargs=2, type=int, metavar=('INDEX', 'COUNT'))
    parser.add_argument('--packing', action='store_true')
    parser.add_argument('--largest-first', action='store_true', help='branch on columns with many private rows first')
    parser.add_argument('--pivot', action='store_true',
                        help='bound additions outside disjoint private rows of a forced removal')
    args = parser.parse_args()
    if args.radius < 0:
        parser.error('radius must be nonnegative')
    build(args.source, args.witness, args.output, args.radius, args.minimal,
          args.exact, args.branch, args.packing, args.largest_first, args.pivot)
