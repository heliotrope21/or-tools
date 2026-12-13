"""Test strict improvements with a bounded number of new columns in a reduced cover."""
import argparse
import json
from pathlib import Path

from seymour_components import components
from seymour_reduce import load, reduce_cover, write_cover


def build(source, witness, output, radius, minimal):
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
    output.write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('witness', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--radius', type=int, required=True)
    parser.add_argument('--minimal', action='store_true')
    args = parser.parse_args()
    build(args.source, args.witness, args.output, args.radius, args.minimal)
