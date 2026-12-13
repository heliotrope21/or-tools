"""Add rounded network cutset inequalities to the original integer rococoB10 model."""

import argparse
from collections import defaultdict
from functools import reduce
from itertools import accumulate
from math import gcd
from pathlib import Path
import re

from csched008_reformulate import read_mps


def require(test, message):
    if not test:
        raise ValueError(message)


def propagate(graph, start):
    """Return the verified XOR labeling of one connected component."""
    label = {start: 0}
    stack = [start]
    while stack:
        u = stack.pop()
        for v, flip in graph[u]:
            expected = label[u] ^ flip
            if v not in label:
                label[v] = expected
                stack.append(v)
            require(label[v] == expected, 'inconsistent orientation equations')
    return label


def recover_network(data):
    senses, rows, rhs, bounds, integers = data
    require(set(bounds) == integers and all(set(b) == {'UP'} and b['UP'] >= 0 for b in bounds.values()),
            'expected original nonnegative integer variables with explicit upper bounds')
    fixed = {next(iter(row)): rhs[name] for name, row in rows.items()
             if senses[name] == 'E' and len(row) == 1 and next(iter(row.values())) == 1}
    equations = {v: (r, row) for r, row in rows.items() if senses[r] == 'E' and len(row) == 6
                 for v, a in row.items() if a == 1 and bounds[v]['UP'] > 1}
    links = defaultdict(list)
    load = defaultdict(dict)
    for r, row in rows.items():
        if senses[r] != 'G' or len(row) != 88:
            continue
        supply = [v for v, a in row.items() if a > 0]
        require(len(supply) == 1 and row[supply[0]] == 1 and rhs[r] == 0, 'unexpected capacity row')
        capacity, = supply
        eq, definition = equations[capacity]
        require(rhs[eq] == 0, 'capacity definition must have zero offset')
        menu = tuple(sorted((v, -a) for v, a in definition.items() if v != capacity))
        require(sorted(a for _, a in menu) == [128, 256, 256, 384, 896]
                and all(bounds[v]['UP'] == 1 for v, _ in menu), 'unexpected capacity increments')
        links[menu].append(r)
        for v, a in row.items():
            if v != capacity and fixed.get(v) != 0:
                require(bounds[v]['UP'] == 1 and a < 0 and v not in fixed, 'unexpected capacity load')
                load[v][r] = -a

    menus = sorted(links)
    require(len(menus) == 45 and all(len(rr) == 2 for rr in links.values()), 'expected 45 duplex links')
    require(len({v for m in menus for v, _ in m}) == 5 * len(menus), 'shared increments in different links')
    capacity_rows = [sorted(links[m]) for m in menus]
    edge_of_row = {r: e for e, rr in enumerate(capacity_rows) for r in rr}
    edge_of_arc = {}
    for v, loads in load.items():
        edges = {edge_of_row[r] for r in loads}
        require(len(edges) == 1, 'one route arc must use exactly one physical link')
        edge_of_arc[v], = edges

    incidences = defaultdict(list)
    signatures = {}
    terminals = set()
    for r, row in rows.items():
        if senses[r] != 'E' or len(row) not in (9, 16):
            continue
        terminal = len(row) == 9
        require(rhs[r] == int(terminal) and all(a == 1 if terminal else abs(a) == 1 for a in row.values()),
                'unrecognized flow balance')
        if terminal:
            terminals.add(r)
        outgoing = {v: a for v, a in row.items() if fixed.get(v) != 0}
        require(outgoing.keys() <= edge_of_arc.keys(), 'a flow arc has no capacity cost')
        signatures[r] = tuple(sorted({edge_of_arc[v] for v in outgoing}))
        for v, a in outgoing.items():
            incidences[v].append((r, -a if terminal else a))
    require(incidences.keys() == load.keys() and len(terminals) == 90 and len(signatures) == 450,
            'incomplete flow balance system')
    vertices = sorted(set(signatures.values()))
    require(len(vertices) == 10 and all(len(v) == 9 for v in vertices), 'invalid K10 vertex signatures')
    ends = [tuple(i for i, incident in enumerate(vertices) if e in incident) for e in range(len(menus))]
    require(all(len(pair) == 2 for pair in ends) and len(set(ends)) == 45, 'invalid physical incidence matrix')

    flow_graph = defaultdict(list)
    for v, entries in incidences.items():
        require(len(entries) == 2, 'a route arc needs two flow balances')
        (r, a), (s, b) = entries
        require(tuple(sorted((vertices.index(signatures[r]), vertices.index(signatures[s])))) == ends[edge_of_arc[v]],
                'physical and routing endpoints disagree')
        # Normalized signs at the two ends must be opposite.
        flow_graph[r].append((s, int(a == b)))
        flow_graph[s].append((r, int(a == b)))

    orientation = defaultdict(list)
    pairs = []
    done = set()
    for start in sorted(terminals):
        if start in done:
            continue
        flip = propagate(flow_graph, start)
        done.update(flip)
        stops = terminals & flip.keys()
        require(len(stops) == 2 and len({signatures[r] for r in flip}) == len(flip) == 10,
                'expected one two-terminal commodity spanning all physical vertices')
        finish, = stops - {start}
        require(flip[finish] == 1, 'flow sources and sinks must have opposite signs')
        u, v = vertices.index(signatures[start]), vertices.index(signatures[finish])
        k = len(pairs)
        demand = set()
        used_arcs = {x for r in flip for x in rows[r] if fixed.get(x) != 0}
        for arc in sorted(used_arcs):
            ((r, a), (s, _)) = incidences[arc]
            tail, head = vertices.index(signatures[r]), vertices.index(signatures[s])
            if a * (-1 if flip[r] else 1) == 1:
                tail, head = head, tail
            e = edge_of_arc[arc]
            r0, r1 = capacity_rows[e]
            a0, a1 = load[arc].get(r0, 0), load[arc].get(r1, 0)
            demand.add(tuple(sorted((a0, a1))))
            if a0 != a1:
                # Global direction of row 0 at this edge, and the commodity's
                # higher-demand direction, must explain both weights of every arc.
                bit = int(a0 > a1) ^ int(tail > head)
                orientation['e', e].append((('k', k), bit))
                orientation['k', k].append((('e', e), bit))
        require(len(demand) == 1, 'directional demands vary across arcs of the same commodity')
        lower, upper = demand.pop()
        pairs.append((u, v, lower, upper))
    require(done == signatures.keys() and len({tuple(sorted((u, v))) for u, v, _, _ in pairs}) == 45
            and len(pairs) == 45, 'missing or repeated commodities')

    label = {}
    for vertex in sorted(orientation):
        if vertex not in label:
            label.update(propagate(orientation, vertex))
    demands = [(u, v, hi, lo) if label.get(('k', k), 0) else (u, v, lo, hi)
               for k, (u, v, lo, hi) in enumerate(pairs)]
    return menus, ends, demands


def cutsets(menus, ends, demands):
    unit = reduce(gcd, (a for menu in menus for _, a in menu))
    # Exclude vertex 9 to retain just one representative of a cut and its complement.
    for mask in range(1, 1 << 9):
        incoming = outgoing = 0
        for u, v, forward, back in demands:
            left, right = mask >> u & 1, mask >> v & 1
            if left != right:
                outgoing += forward if left else back
                incoming += back if left else forward
        terms = {v: a // unit for (u, w), menu in zip(ends, menus, strict=True) if (mask >> u ^ mask >> w) & 1
                 for v, a in menu}
        yield mask, terms, (max(incoming, outgoing) + unit - 1) // unit


def threshold_cutsets(ordered_menus, ends, demands):
    """Charge large demands to links whose selected capacity can carry them."""
    peak = max(max(forward, back) for _, _, forward, back in demands)
    # Between consecutive installed capacities eligibility cannot change. The
    # lower endpoint includes every commodity that uses only eligible links.
    thresholds = sorted({c for menu in ordered_menus for c in accumulate(a for _, a in menu) if 0 < c < peak})
    for threshold in thresholds:
        heavy = [d for d in demands if max(d[2:]) > threshold]
        eligible = []
        for menu in ordered_menus:
            activated = []
            capacity = previous = 0
            for v, increment in menu:
                capacity += increment
                value = capacity if capacity > threshold else 0
                if value > previous:
                    activated.append((v, value - previous))
                previous = value
            eligible.append(activated)
        for mask, terms, lb in cutsets(eligible, ends, heavy):
            if lb:
                yield f'above_{threshold}_{mask}', terms, lb


def menu_projection(data, menus, objective, *, include_order=False):
    senses, rows, rhs, _, _ = data
    require(len(objective) == 1 and next(iter(objective.values())) == 1,
            'expected one unscaled minimum cost objective')
    total, = objective
    totals = [row for r, row in rows.items() if senses[r] == 'E' and row.get(total) == 1 and rhs[r] == 0]
    require(len(totals) == 1, 'expected one original total cost definition')
    definitions = {v: (r, row) for r, row in rows.items() if senses[r] == 'E' and len(row) == 6
                   for v, a in row.items() if a == 1}
    by_terms = {frozenset(v for v, _ in m): i for i, m in enumerate(menus)}
    prices = {}
    accounted = set()
    for v, a in totals[0].items():
        if v == total:
            continue
        require(a == -1 and v in definitions, 'expected a sum of link costs')
        r, row = definitions[v]
        terms = {name: -w for name, w in row.items() if name != v}
        menu = by_terms.get(frozenset(terms))
        require(menu is not None and menu not in accounted and rhs[r] == 0 and min(terms.values()) >= 0,
                'link cost does not match its menu')
        accounted.add(menu)
        prices.update(terms)
    require(len(accounted) == len(menus), 'some original link costs could not be recovered')

    precedence = {}
    ordered_menus = [None] * len(menus)
    for names, idx in by_terms.items():
        arcs = []
        for r, row in rows.items():
            if senses[r] == 'G' and len(row) == 2 and row.keys() <= names:
                require(sorted(row.values()) == [-1, 1] and rhs[r] == 0, 'unexpected link precedence row')
                precedence[r] = row
                arcs.append(tuple(sorted(row, key=row.get, reverse=True)))
        sources = names - {v for _, v in arcs}
        require(len(arcs) == 4 and len(sources) == 1, 'invalid link prefix')
        at, = sources
        ordered = [at]
        for _ in range(4):
            nxt = [v for u, v in arcs if u == at]
            require(len(nxt) == 1 and nxt[0] not in ordered, 'invalid link prefix chain')
            at = nxt[0]
            ordered.append(at)
        increments = dict(menus[idx])
        ordered_menus[idx] = [(v, increments[v]) for v in ordered]
    if include_order:
        return prices, precedence, ordered_menus
    return prices, precedence


def verify_fzn(log, data, cuts, prices):
    senses, rows, rhs, bounds, _ = data
    raw = re.findall(r'^(id\d+) = (true|false|-?\d+);$', log.read_text(), re.M)
    values = {v: int(z == 'true') if z in ('true', 'false') else int(z) for v, z in raw}
    for r, row in rows.items():
        if senses[r] == 'E' and len(row) == 1 and next(iter(row.values())) == 1:
            values[next(iter(row))] = rhs[r]
    require(values.keys() == bounds.keys() and all(0 <= val <= bounds[v]['UP'] for v, val in values.items()),
            'expected a full original assignment within its variable bounds')
    for r, row in rows.items():
        activity = sum(values[v] * a for v, a in row.items())
        sense = senses[r]
        if sense == 'N':
            require(activity == sum(values[v] * a for v, a in prices.items()), 'projected cost differs')
            print(f'Validated original objective {activity}')
        else:
            valid = {'E': activity == rhs[r], 'L': activity <= rhs[r], 'G': activity >= rhs[r]}
            require(valid[sense], f'original feasibility violation at {r}')
    margins = [sum(values[v] * a for v, a in row.items()) - lb for _, row, lb in cuts]
    require(min(margins) >= 0, 'rounded cut violation')
    print(f'Validated {len(margins)} cutsets, {margins.count(0)} tight')


def write_model(source, output, with_cuts, capacity_only=False, fzn_log=None, threshold_cuts=False):
    data = read_mps(source)
    senses, rows, rhs, bounds, _ = data
    menus, ends, demands = recover_network(data)
    objectives = [n for n in senses if senses[n] == 'N']
    require(len(objectives) == 1 and rhs[objectives[0]] == 0, 'expected one original minimization objective')
    objective = rows[objectives[0]]
    prices, precedence, ordered_menus = menu_projection(data, menus, objective, include_order=True)
    cuts = list(cutsets(menus, ends, demands))
    if threshold_cuts:
        require(with_cuts or capacity_only, 'threshold cuts require a model with cutset rows')
        cuts.extend(threshold_cutsets(ordered_menus, ends, demands))
    if fzn_log:
        verify_fzn(fzn_log, data, cuts, prices)
    if capacity_only:
        names = sorted(prices)
        objective = prices
        rows = precedence
    else:
        names = sorted(bounds)
    index = {v: i for i, v in enumerate(names)}

    def linear(name, terms, lo, hi):
        return (f'constraints {{ name: "{name}" linear {{ vars: {[index[v] for v in terms]} '
                f'coeffs: {list(terms.values())} domain: [{lo}, {hi}] }} }}')

    with output.open('w') as out:
        def emit(line):
            print(line, file=out)

        emit(f'name: "{output.stem}"')
        for v in names:
            emit(f'variables {{ name: "{v}" domain: [0, {bounds[v]["UP"]}] }}')
        for name in (rows if capacity_only else senses):
            sense = senses[name]
            if sense == 'N':
                continue
            require(sense in ('E', 'L', 'G'), 'unexpected row type')
            terms = rows[name]
            lo = sum(a * bounds[v]['UP'] for v, a in terms.items() if a < 0) if sense == 'L' else rhs[name]
            hi = sum(a * bounds[v]['UP'] for v, a in terms.items() if a > 0) if sense == 'G' else rhs[name]
            emit(linear(name, terms, lo, hi))
        if with_cuts or capacity_only:
            for mask, terms, lb in cuts:
                emit(linear(f'cutset_{mask}', terms, lb, sum(terms.values())))
        emit(f'objective {{ vars: {[index[v] for v in objective]} coeffs: {list(objective.values())} }}')
    print(f'{len(names)} integer variables, {len(rows) - int(not capacity_only)} original rows, '
          f'{len(cuts) if with_cuts or capacity_only else 0} cutset rows')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--cutsets', action='store_true')
    mode.add_argument('--capacity-only', action='store_true', help='relax routing and minimize the original menu cost')
    parser.add_argument('--threshold-cuts', action='store_true',
                        help='also impose cutset rows by commodity peak-demand threshold')
    parser.add_argument('--verify-fzn-log', type=Path, help='verify an original rococo_circuit FlatZinc assignment')
    args = parser.parse_args()
    write_model(args.mps, args.output, args.cutsets, args.capacity_only, args.verify_fzn_log, args.threshold_cuts)
