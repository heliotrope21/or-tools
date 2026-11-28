"""Recover the 45 native routing subcircuits in rococoB10-011000.

Every integral balance component contains one source-to-sink path. Any
remaining cycles can be dropped because routing variables contribute only
nonnegative load to the retained capacity inequalities.
"""

import argparse
from collections import defaultdict, deque
from pathlib import Path

from csched008_reformulate import read_mps


def write_reformulation(source, output):
    senses, rows, rhs, bounds, variables = read_mps(source)
    if set(bounds) != variables or any(set(b) != {"UP"} for b in bounds.values()):
        raise ValueError("Expected nonnegative integer variables with upper bounds")
    bounds = {v: b["UP"] for v, b in bounds.items()}
    fixed = {}
    for row, terms in rows.items():
        if len(terms) == 1 and senses[row] == 'E':
            (v, a), = terms.items()
            assert a == 1 and rhs[row] in (0, 1)
            fixed[v] = rhs[row]
    root_rows = {r for r in rows if senses[r] == 'E' and len(rows[r]) == 9 and rhs[r] == 1}
    balance_rows = {r for r in rows if senses[r] == 'E' and len(rows[r]) == 16 and rhs[r] == 0}
    capacity_rows = {r for r in rows if senses[r] == 'G' and len(rows[r]) == 88 and rhs[r] == 0}
    flow_incidences = defaultdict(list)
    for r in root_rows | balance_rows:
        for v, a in rows[r].items():
            assert bounds[v] == 1 and a in (-1, 1)
            if fixed.get(v) == 0:
                continue
            flow_incidences[v].append((r,-a if r in root_rows else a))
    route_variables = set(flow_incidences)
    assert route_variables.isdisjoint(fixed)
    capacity_uses = defaultdict(list)
    for r in capacity_rows:
        for v, a in rows[r].items():
            if v in route_variables:
                assert a < 0
                capacity_uses[v].append((r, -a))
            elif fixed.get(v) != 0:
                assert a == 1 and bounds[v] > 1
    assert capacity_uses.keys() == route_variables
    assert {len(a) for a in capacity_uses.values()} <= {1, 2}
    # Each arc must have opposite coefficients at its two endpoints after
    # multiplying some flow rows by -1.
    signed_graph = defaultdict(list)
    for edge, incidence in flow_incidences.items():
        assert len(incidence) == 2
        (u, a), (v, b) = incidence
        signed_graph[u].append((v, -a * b, edge))
        signed_graph[v].append((u, -a * b, edge))

    components = []
    sign = {}
    for root in sorted(root_rows):
        if root in sign:
            continue
        sign[root] = 1
        pending = deque([root])
        nodes = set()
        arcs = set()
        while pending:
            u = pending.popleft()
            nodes.add(u)
            for v, sign_flip, arc in sorted(signed_graph[u]):
                expected_sign = sign[u] * sign_flip
                if v not in sign:
                    sign[v] = expected_sign
                    pending.append(v)
                assert sign[v] == expected_sign
                arcs.add(arc)
        assert len(nodes) == 10 and len(nodes & root_rows) == 2
        start, = (r for r in nodes & root_rows if sign[r] == 1)
        end, = (r for r in nodes & root_rows if sign[r] == -1)
        successors = defaultdict(dict)
        for a in arcs:
            tail, = (r for r, v in flow_incidences[a] if sign[r] * v == -1)
            head, = (r for r, v in flow_incidences[a] if sign[r] * v == 1)
            assert head not in successors[tail]
            successors[tail][head] = a
        assert not successors[end] and all(start not in nexts for nexts in successors.values())
        components.append((sorted(nodes), start, end, successors))

    assert len(components) == 45 and set(sign) == root_rows | balance_rows
    linear_rows = set(rows) - root_rows - balance_rows
    for key in linear_rows - capacity_rows:
        assert route_variables.isdisjoint(rows[key])
    objective_row, = (r for r in linear_rows if senses[r] == 'N')
    objective, = rows[objective_row]
    assert rows[objective_row][objective] == 1
    linear_rows.remove(objective_row)

    with output.open('w', encoding='ascii') as out:
        def emit(line):
            print(line, file=out)

        emit('include "subcircuit.mzn";')
        for v in sorted(variables - fixed.keys()):
            typ = 'bool' if bounds[v] == 1 else f'0..{bounds[v]}'
            emit(f'var {typ}: {v};')
        for i, (nodes, start, end, successors) in enumerate(components, 1):
            node_index = {v: j for j, v in enumerate(nodes, 1)}
            names = []
            for node in nodes:
                index = node_index[node]
                name = f'succ_{i}_{index}'
                names.append(name)
                if node == end:
                    # The artificial sink-to-source arc closes the path.
                    emit(f'int: {name} = {node_index[start]};')
                    continue
                allowed = {node_index[t] for t in successors[node]}
                if node != start:
                    allowed.add(index)
                assert allowed
                ds = ','.join(map(str, sorted(allowed)))
                emit(f'var {{{ds}}}: {name};')
                for other, arc in sorted(successors[node].items()):
                    emit(f'constraint {arc} = ({name} = {node_index[other]});')
            emit('constraint subcircuit([' + ', '.join(names) + ']);')
        operator = {'E': '=', 'L': '<=', 'G': '>='}
        for row in sorted(linear_rows):
            value = rhs[row]
            expression = []
            for v, a in rows[row].items():
                if v in fixed:
                    value -= a * fixed[v]
                    continue
                var = f'bool2int({v})' if bounds[v] == 1 else v
                expression.append(f'({a})*{var}')
            if expression:
                emit(f"constraint {' + '.join(expression)} {operator[senses[row]]} {value};")
            else:
                assert value == 0
        emit(f'solve minimize {objective};')
    print(f"{len(components)} routing pairs, {len(route_variables)} arc literals, "
          f"{len(linear_rows)} retained linear rows")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mps", type=Path)
    parser.add_argument("minizinc", type=Path)
    args = parser.parse_args()
    write_reformulation(args.mps, args.minizinc)


if __name__ == "__main__":
    main()
