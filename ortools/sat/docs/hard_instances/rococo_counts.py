"""Partition the connected high-capacity network by its number of links."""

import argparse
from pathlib import Path
import re

from rococo_cutsets import menu_projection, read_mps, recover_network, require


def generate(source, base, folder, cutoff=None):
    data = read_mps(source)
    menus, ends, demands = recover_network(data)
    objective, = (data[1][r] for r, sense in data[0].items() if sense == 'N')
    prices, _, order = menu_projection(data, menus, objective, include_order=True)
    model = base.read_text()
    names = re.findall(r'^variables \{ name: "([^"]+)"', model, re.M)
    if cutoff is not None:
        indices = [names.index(v) for v in prices]
        model += (f'constraints {{ linear {{ vars: {indices} coeffs: {list(prices.values())} '
                  f'domain: [0, {cutoff}] }} }}\n')
    high = [names.index(menu[1][0]) for menu in order]
    require(all(menu[0][1] == 128 and menu[1][1] == 384 for menu in order), 'unexpected menu')
    require(all(any(max(f, b) > 128 and (shore >> u ^ shore >> v) & 1
                    for u, v, f, b in demands) for shore in range(1, 512)), 'disconnected demands')
    # Kruskal maximizes the number of selected edges in every cheap prefix
    # among trees. Including the cheapest rejected edges extends this to
    # connected sets of any fixed cardinality.
    components = [{i} for i in range(10)]
    tree_cost = 0
    extras = []
    for price, (u, v) in sorted((sum(prices[x] for x, _ in menu[:2]), pair)
                                for menu, pair in zip(order, ends, strict=True)):
        if components[u] == components[v]:
            extras.append(price)
        else:
            merged = components[u] | components[v]
            for node in merged:
                components[node] = merged
            tree_cost += price
    folder.mkdir(parents=True, exist_ok=True)
    for low, top in [(9, 9), (10, 10), (11, 11), (12, 13), (14, 45)]:
        minimum = tree_cost + sum(extras[:low - 9])
        print(f'{low}..{top} high links cost at least {minimum}')
        row = (f'constraints {{ name: "high_count" linear {{ vars: {high} '
               f'coeffs: {[1] * len(high)} domain: [{low}, {top}] }} }}')
        (folder / f'count{low}.pbtxt').write_text(model + '\n' + row + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('base', type=Path, help='Threshold capacity model with backbone constraints')
    parser.add_argument('folder', type=Path)
    parser.add_argument('--cutoff', type=int, help='inclusive equipment cost cap')
    args = parser.parse_args()
    generate(args.mps, args.base, args.folder, args.cutoff)
