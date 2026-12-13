"""Lower-bound rococo routing cost using the first and last links of each demand."""

import argparse
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
import re

from csched008_reformulate import read_mps
from reblock_prefix import linear_constraint
from rococo_cutsets import cutsets, menu_projection, recover_network, require, verify_fzn


def endpoint_witness(data, log, menus, ends, demands, prices, base_cuts):
    """Identify the unique selected terminal arc at each end in the original assignment."""
    verify_fzn(log, data, base_cuts, prices)
    senses, rows, rhs, bounds, _ = data
    values = {v: int(z == 'true') if z in ('true', 'false') else int(z)
              for v, z in re.findall(r'^(id\d+) = (true|false|-?\d+);$', log.read_text(), re.M)}
    zero = {next(iter(row)) for r, row in rows.items() if senses[r] == 'E' and len(row) == 1 and rhs[r] == 0}
    menu_id = {frozenset(v for v, _ in menu): e for e, menu in enumerate(menus)}
    capacities = {}
    for r, row in rows.items():
        if senses[r] == 'E' and len(row) == 6:
            cap, = (v for v, a in row.items() if a == 1)
            key = frozenset(set(row) - {cap})
            if key in menu_id:
                capacities[cap] = menu_id[key]
    edge = {}
    for r, row in rows.items():
        if senses[r] == 'G' and len(row) == 88:
            cap, = (v for v, a in row.items() if a == 1)
            for v in set(row) - zero - {cap}:
                edge[v] = capacities[cap]
    incident = {tuple(e for e, pair in enumerate(ends) if u in pair): u for u in range(10)}
    vertex = {}
    arcs = defaultdict(list)
    terminals = {}
    for r, row in rows.items():
        if senses[r] != 'E' or len(row) not in (9, 16):
            continue
        active = set(row) - zero
        vertex[r] = incident[tuple(sorted({edge[v] for v in active}))]
        for v in active:
            arcs[v].append(r)
        if len(row) == 9:
            selected, = (v for v in active if values[v])
            terminals[r] = edge[selected]
    graph = defaultdict(list)
    for a, b in arcs.values():
        graph[a].append(b)
        graph[b].append(a)
    port = {}
    seen = set()
    for start in terminals:
        if start in seen:
            continue
        component = {start}
        stack = [start]
        while stack:
            new = set(graph[stack.pop()]) - component
            component.update(new)
            stack.extend(new)
        seen.update(component)
        a, b = component.intersection(terminals)
        u, v = vertex[a], vertex[b]
        port[u, v] = next(w for w in ends[terminals[a]] if w != u)
        port[v, u] = next(w for w in ends[terminals[b]] if w != v)
    require(len(port) == 2 * len(demands), 'incomplete terminal assignment')
    return values, port


def generate(source, output, cut_size, check_log):
    data = read_mps(source)
    menus, ends, demands = recover_network(data)
    senses, rows, _, _, _ = data
    obj, = (rows[r] for r in senses if senses[r] == 'N')
    prices, precedence = menu_projection(data, menus, obj)
    base = list(cutsets(menus, ends, demands))
    witness, ports = endpoint_witness(data, check_log, menus, ends, demands, prices, base) if check_log else ({}, {})
    names = list(sorted(prices))
    vals = [witness.get(p, 0) for p in names]
    index = {v: i for i, v in enumerate(names)}
    constraints = []

    def new(name, sample):
        idx = len(names)
        names.append(name)
        vals.append(int(sample))
        return idx

    def row(name, c, lb, ub=None):
        if ub is None:
            ub = sum(max(0, w) for w in c.values())
        if check_log:
            activity = sum(vals[v] * w for v, w in c.items())
            require(lb <= activity <= ub, f'{name} rejects original witness: {activity} outside [{lb},{ub}]')
        constraints.append(linear_constraint(name, c, lb, ub))

    for r, terms in precedence.items():
        row(r, {index[v]: a for v, a in terms.items()}, 0)
    for mask, terms, lb in base:
        row(f'cut_{mask}', {index[v]: a for v, a in terms.items()}, lb)

    link = {frozenset(uv): e for e, uv in enumerate(ends)}
    capacity = [{index[v]: a for v, a in menu} for menu in menus]
    load = [[Counter(), Counter()] for _ in ends]
    selections = []
    for k, (u, v, f, b) in enumerate(demands):
        direct = new(f'direct_{k}', ports.get((u, v)) == v)
        if check_log:
            require(vals[direct] == (ports[v, u] == u), 'inconsistent direct edge in original path')
        first, last = {}, {}
        for x, other, choices, side in ((u, v, first, 'first'), (v, u, last, 'last')):
            for w in range(10):
                if w == x:
                    continue
                if w == other:
                    lit = direct
                else:
                    lit = new(f'{side}_{k}_{w}', ports.get((x, other)) == w)
                choices[w] = lit
                if side == 'last' and lit == direct:
                    continue
                e = link[frozenset((x, w))]
                forward = int((x > w) if side == 'first' else (w > x))
                load[e][forward][lit] += f
                load[e][1 - forward][lit] += b
            row(f'{side}_choice_{k}', dict.fromkeys(choices.values(), 1), 1, 1)
        selections.append((first, last, direct))
    for e, directions in enumerate(load):
        for d, terms in enumerate(directions):
            row(f'link_{e}_{d}', {**capacity[e], **{lit: -w for lit, w in terms.items()}}, 0)

    # For a simple non-direct path, u, first neighbor, last neighbor, v occur
    # in that order (the middle vertices may coincide). The number of cut
    # crossings in that sequence is a lower bound on the path's crossings.
    # Every extra forward/backward pair consumes f+b in each direction.
    nflags = 0
    for sz in range(1, cut_size + 1):
        for vertices in combinations(range(10), sz):
            inside = set(vertices)
            tag = sum(1 << i for i in inside)
            crossing = {lit: a for e, (x, y) in enumerate(ends) if (x in inside) != (y in inside)
                        for lit, a in capacity[e].items()}
            outgo = income = 0
            for k, ((u, v, f, b), (first, last, direct)) in enumerate(zip(demands, selections, strict=True)):
                different = (u in inside) != (v in inside)
                left = [lit for w, lit in first.items() if w != v and (w in inside) != (u in inside)]
                right = [lit for w, lit in last.items() if w != u and (w in inside) != (v in inside)]
                if different:
                    outgo += f if u in inside else b
                    income += b if u in inside else f
                    if not left or not right:
                        continue
                    needed = any(vals[p] for p in left) and any(vals[p] for p in right)
                    extra = new(f'extra_{tag}_{k}', needed)
                    # With a direct route all entries in left and right are zero.
                    row(f'cross_both_{tag}_{k}', {**dict.fromkeys([*left, *right, direct], -1), extra: 1}, -1)
                else:
                    needed = any(vals[p] for p in [*left, *right])
                    extra = new(f'extra_{tag}_{k}', needed)
                    for side, items in enumerate((left, right)):
                        row(f'cross_either_{tag}_{k}_{side}', {**dict.fromkeys(items, -1), extra: 1}, 0)
                nflags += 1
                crossing[extra] = -(f + b)
            row(f'endpoint_cut_{tag}', crossing, max(outgo, income))

    lines = [f'name: "{output.stem}"', *(f'variables {{ name: "{v}" domain: [0, 1] }}' for v in names),
             *constraints, f'objective {{ vars: {[index[v] for v in prices]} coeffs: {list(prices.values())} }}']
    output.write_text('\n'.join(lines) + '\n')
    print(f'{len(names)} variables, {len(constraints)} rows, {nflags} extra crossing indicators')
    if check_log:
        print(f'Every projected row accepts the original solution at cost {sum(witness[v]*w for v,w in prices.items())}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--cut-size', type=int, choices=(1, 2, 3), default=1)
    parser.add_argument('--verify-fzn-log', type=Path)
    args = parser.parse_args()
    generate(args.mps, args.output, args.cut_size, args.verify_fzn_log)
