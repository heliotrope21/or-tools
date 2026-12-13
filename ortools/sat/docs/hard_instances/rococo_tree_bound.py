"""Bound the rococoB10 branch with exactly nine links of at least 512 capacity."""

import argparse
from itertools import accumulate
from pathlib import Path

from rococo_cutsets import menu_projection, read_mps, recover_network, require


def tree_data(mps):
    data = read_mps(mps)
    menus, ends, demands = recover_network(data)
    senses, rows, _, _, _ = data
    objective, = (rows[r] for r in senses if senses[r] == 'N')
    prices, _, order = menu_projection(data, menus, objective, include_order=True)
    capacities = [tuple(accumulate(a for _, a in menu)) for menu in order]
    require(all(caps == (128, 512, 768, 1024, 1920) for caps in capacities), 'unexpected menu capacities')
    costs = [tuple(accumulate(prices[v] for v, _ in menu)) for menu in order]
    traffic = []
    # Vertex 9 is the root. Each nonempty subset of vertices 0..8 is one shore.
    for shore in range(1, 512):
        outgoing = incoming = high_out = high_in = 0
        for u, v, forward, back in demands:
            left, right = shore >> u & 1, shore >> v & 1
            if left == right:
                continue
            out, inc = (forward, back) if left else (back, forward)
            outgoing += out
            incoming += inc
            if max(forward, back) > 128:
                high_out += out
                high_in += inc
        require(max(high_out, high_in) > 0, 'high-demand commodity graph must connect every shore')
        traffic.append((max(outgoing, incoming), max(high_out, high_in)))
    return ends, costs, traffic


def low_prices(costs, m):
    # For m selected low-only edges, their true cost is at least m*price
    # minus the sum of positive discounts over all non-tree edges.
    low = sorted(row[0] for row in costs)
    price = low[m - 1] if m else 0
    credits = [max(0, price - row[0]) for row in costs]
    return credits, m * price - sum(credits)


def tree_bound(ends, costs, traffic, m, *, cutoff=None, candidates=None):
    infinity = float('inf')
    credits, constant = low_prices(costs, m)
    edge_ids = {edge: e for e, edge in enumerate(ends)}
    n = 10
    # All children exclude vertex 9, so their masks are 1..511. The root can
    # combine those children with exactly the same recurrence.
    nodes = [tuple(v for v in range(9) if mask >> v & 1) for mask in range(512)]
    trees = [[infinity] * n for _ in range(512)]
    attach = [[infinity] * n for _ in range(512)]
    root = [infinity] * 512
    root[0] = 0

    def forest(others, r):
        # T contains the least-indexed unassigned vertex, making the split
        # into one child component and remaining siblings exhaustive.
        anchor = others & -others
        rest = others ^ anchor
        subset = rest
        best = infinity
        while True:
            child = subset | anchor
            siblings = others ^ child
            previous = root[siblings] if r == 9 else trees[siblings | (1 << r)][r]
            best = min(best, previous + attach[child][r])
            if not subset:
                return best
            subset = (subset - 1) & rest

    for shore in range(1, 512):
        for r in nodes[shore]:
            others = shore ^ (1 << r)
            trees[shore][r] = forest(others, r) if others else 0
        size = len(nodes[shore])
        total, high = traffic[shore - 1]
        need = max(high, total - 128 * min(m, size * (10 - size) - 1))
        tier = next((i for i, c in enumerate((128, 512, 768, 1024, 1920)) if i >= 1 and c >= need), None)
        if tier is not None:
            for p in range(n):
                if shore >> p & 1:
                    continue
                for r in nodes[shore]:
                    e = edge_ids[min(p, r), max(p, r)]
                    value = trees[shore][r] + costs[e][tier] + credits[e]
                    attach[shore][p] = min(attach[shore][p], value)
        root[shore] = forest(shore, 9)
    if candidates is not None and root[-1] + constant <= cutoff:
        def enumerate_forest(others, parent, budget):
            if not others:
                yield 0, ()
                return
            anchor = others & -others
            subset = others
            while subset:
                if subset & anchor:
                    siblings = others ^ subset
                    rest = root[siblings] if parent == 9 else trees[siblings | (1 << parent)][parent]
                    if rest + attach[subset][parent] <= budget:
                        total, high = traffic[subset - 1]
                        size = subset.bit_count()
                        need = max(high, total - 128 * min(m, size * (10 - size) - 1))
                        tier = next(i for i, cap in enumerate((128, 512, 768, 1024, 1920))
                                    if i >= 1 and cap >= need)
                        for child in nodes[subset]:
                            e = edge_ids[min(parent, child), max(parent, child)]
                            price = costs[e][tier] + credits[e]
                            if price + rest + trees[subset][child] > budget:
                                continue
                            for cost, edges in enumerate_forest(subset ^ (1 << child), child, budget - rest - price):
                                for other_cost, others_edges in enumerate_forest(siblings, parent, budget - cost - price):
                                    yield cost + price + other_cost, (e,) + edges + others_edges
                subset = (subset - 1) & others

        for _, edges in enumerate_forest(511, 9, cutoff - constant):
            candidates.add(tuple(sorted(edges)))
    return root[-1] + constant


def write_native(output, ends, costs, traffic):
    variables, rows = [], []
    def var(name, lo=0, hi=1):
        variables.append(f'variables {{ name: "{name}" domain: [{lo}, {hi}] }}')
        return len(variables) - 1
    def linear(terms, lo, hi, guard=None):
        literal = '' if guard is None else f'enforcement_literal: {guard} '
        rows.append(f'constraints {{ {literal}linear {{ vars: {list(terms)} coeffs: {list(terms.values())} '
                    f'domain: [{lo}, {hi}] }} }}')

    equipment = []
    cost_terms = {}
    for e, cost in enumerate(costs):
        options = [var(f'edge_{e}_at_least_{c}') for c in (512, 768, 1024, 1920)]
        equipment.append(options)
        increments = (cost[1], cost[2] - cost[1], cost[3] - cost[2], cost[4] - cost[3])
        cost_terms.update(zip(options, increments, strict=True))
        for a, b in zip(options, options[1:]):
            linear({a: 1, b: -1}, 0, 1)
    linear({options[0]: 1 for options in equipment}, 9, 9)
    choices = [var(f'low_count_{m}') for m in range(37)]
    linear(dict.fromkeys(choices, 1), 1, 1)
    m_var = var('number_of_128_only_links', 0, 36)
    linear({**dict(zip(choices, range(37))), m_var: -1}, 0, 0)

    for shore, (total, high) in enumerate(traffic, 1):
        crossing = [e for e, (u, v) in enumerate(ends) if (shore >> u ^ shore >> v) & 1]
        boundary = {equipment[e][0]: 1 for e in crossing}
        linear(boundary, 1, len(boundary))
        # If this is a fundamental cut its unique high edge must carry the
        # stated load. For >=2 crossing tree edges, the extra coefficient
        # makes these rows redundant, exactly as in the per-edge tree DP.
        units = (total + 127) // 128
        terms = {v: weight for e in crossing for v, weight in zip(equipment[e], (4 + units, 2, 2, 7))}
        hi = sum(terms.values())
        linear(terms, units + max((high + 127) // 128, units - len(crossing) + 1), hi)
        linear({**terms, m_var: 1}, 2 * units, hi + 36)

    max_cost = sum(c[-1] for c in costs)
    value = var('equipment_cost_bound', 0, max_cost)
    for m, choice in enumerate(choices):
        credits, constant = low_prices(costs, m)
        terms = dict(cost_terms)
        for e, credit in enumerate(credits):
            terms[equipment[e][0]] += credit
        terms[value] = -1
        linear(terms, -constant, -constant, choice)
    objective = f'objective {{ vars: [{value}] coeffs: [1] }}'
    output.write_text('\n'.join([f'name: "{output.stem}"', *variables, *rows, objective]) + '\n')
    print(f'{len(variables)} variables, {len(rows)} rows; CP-SAT model contains no DP-derived objective bound')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    ends, costs, traffic = tree_data(args.mps)
    write_native(args.output, ends, costs, traffic)
    bounds = [tree_bound(ends, costs, traffic, m) for m in range(37)]
    print('Lower bounds in order of increasing count of 128-only links:', bounds)
    print('Nine high links, minimum over all low-link counts:', min(bounds))


if __name__ == '__main__':
    main()
