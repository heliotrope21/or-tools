"""Retain all high-capacity trees whose fundamental cuts permit a cheaper network."""

import argparse
import json
from bisect import bisect_left
from pathlib import Path
import re

from rococo_tree_bound import tree_bound, tree_data
from rococo_cutsets import menu_projection, read_mps, recover_network, require


def fundamental_cuts(tree, ends, traffic):
    for edge in tree:
        seen = {ends[edge][0]}
        while True:
            reached = seen.union(*(ends[e] for e in tree if e != edge and seen.intersection(ends[e])))
            if reached == seen:
                break
            seen = reached
        shore = sum(1 << v for v in seen)
        if shore & 512:
            shore ^= 1023
        crossing = sum(1 << e for e, (u, v) in enumerate(ends) if (shore >> u ^ shore >> v) & 1)
        yield edge, crossing, *traffic[shore - 1]


def affordable(tree, ends, costs, traffic, count, cutoff):
    cuts = list(fundamental_cuts(tree, ends, traffic))
    low = sorted((costs[e][0], e) for e in range(45) if e not in tree)

    def visit(start, remaining, selected, spent):
        # Even if all remaining small links cross each fundamental cut, the
        # corresponding tree edge must pay for the residual capacity.
        total = spent + sum(price for price, _ in low[start:start + remaining])
        for e, crossing, demand, heavy in cuts:
            slots = (crossing & selected).bit_count() + remaining
            need = max(heavy, demand - 128 * slots)
            tier = bisect_left((128, 512, 768, 1024, 1920), need, lo=1)
            if tier == 5:
                return False
            total += costs[e][tier]
            if total > cutoff:
                return False
        if not remaining:
            return True
        for i in range(start, len(low) - remaining + 1):
            price, edge = low[i]
            if visit(i + 1, remaining - 1, selected | (1 << edge), spent + price):
                return True
        return False

    return visit(0, count, 0, 0)


def generate(mps, base, output, cutoff):
    ends, costs, traffic = tree_data(mps)
    retained = set()
    for count in range(37):
        trees = set()
        bound = tree_bound(ends, costs, traffic, count, cutoff=cutoff, candidates=trees)
        if bound > cutoff:
            continue
        retained.update(tree for tree in trees if affordable(tree, ends, costs, traffic, count, cutoff))
        print(count, len(trees), len(retained), flush=True)
    output.with_suffix('.json').write_text(json.dumps(sorted(retained)) + '\n')
    data = read_mps(mps)
    menus, _, _ = recover_network(data)
    objective, = (data[1][r] for r in data[0] if data[0][r] == 'N')
    prices, _, order = menu_projection(data, menus, objective, include_order=True)
    model = base.read_text()
    names = re.findall(r'^variables \{ name: "(\w+)"', model, re.M)
    require(set(names) == prices.keys(), 'expected capacity-only model')
    with output.open('w') as out:
        out.write(model + '\n')
        choices = {}
        for tree in sorted(retained):
            choices[tree] = len(names) + len(choices)
            print('variables { domain: [0, 1] }', file=out)
        print(f'constraints {{ exactly_one {{ literals: {list(choices.values())} }} }}', file=out)
        for e, menu in enumerate(order):
            refs = [v for tree, v in choices.items() if e in tree]
            idx = names.index(menu[1][0])
            print(f'constraints {{ linear {{ vars: {[idx, *refs]} coeffs: {[-1] + [1]*len(refs)} domain: [0, 0] }} }}', file=out)
        print(f'constraints {{ linear {{ vars: {list(range(len(names)))} coeffs: {[prices[v] for v in names]} domain: [0, {cutoff}] }} }}', file=out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('base', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--cutoff', type=int, default=19564)
    args = parser.parse_args()
    generate(args.mps, args.base, args.output, args.cutoff)
