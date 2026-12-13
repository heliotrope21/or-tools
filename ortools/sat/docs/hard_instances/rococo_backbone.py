"""Require installed high-capacity links to contain a tree for high-demand pairs."""

import argparse
from pathlib import Path

from rococo_cutsets import menu_projection, read_mps, recover_network


def connectivity_rows(data, names):
    menus, endpoints, demands = recover_network(data)
    senses, rows, _, _, _ = data
    objective, = (rows[r] for r in senses if senses[r] == 'N')
    _, precedence = menu_projection(data, menus, objective)
    vertices = sorted({v for pair in endpoints for v in pair})
    threshold = 128
    high_pairs = [(u, v) for u, v, forward, back in demands if max(forward, back) > threshold]
    reached = {vertices[0]}
    for _ in vertices:
        for u, v in high_pairs:
            if u in reached or v in reached:
                reached.update((u, v))
    if reached != set(vertices):
        raise ValueError('high-demand pairs must span all physical vertices')

    arcs = {}
    variables = []
    constraints = []

    def linear(name, indices, coefficients, lo, hi):
        constraints.append(f'constraints {{ name: "{name}" linear {{ vars: {indices} '
                           f'coeffs: {coefficients} domain: [{lo}, {hi}] }} }}')

    for menu, (u, v) in zip(menus, endpoints, strict=True):
        increments = dict(menu)
        after = {}
        for row in precedence.values():
            if row.keys() <= increments.keys():
                first, second = sorted(row, key=row.get, reverse=True)
                after[first] = second
        first, = increments.keys() - set(after.values())
        second = after[first]
        if increments[first] != threshold or increments[second] <= 0:
            raise ValueError('second menu increment must enable capacity above 128')
        for a, b in ((u, v), (v, u)):
            arcs[a, b] = len(names) + len(variables)
            variables.append(f'variables {{ name: "tree_{a}_{b}" domain: [0, 1] }}')
        linear(f'installed_{u}_{v}', [arcs[u, v], arcs[v, u], names.index(second)], [1, 1, -1], -1, 0)
    root = vertices[-1]
    for v in vertices:
        incoming = [i for (_, dest), i in arcs.items() if dest == v]
        degree = int(v != root)
        linear(f'parent_{v}', incoming, [1] * len(incoming), degree, degree)
    # Every nonempty shore excluding the root must receive a directed tree arc.
    # For singletons this is already the parent equality above.
    for mask in range(1, 1 << root):
        if mask.bit_count() == 1:
            continue
        incoming = [i for (u, v), i in arcs.items() if mask & (1 << v) and not mask & (1 << u)]
        linear(f'enter_{mask}', incoming, [1] * len(incoming), 1, len(incoming))
    return variables, constraints


def write_backbone(source, base, output):
    if output.resolve() == base.resolve():
        raise ValueError('choose a new output path')
    import re
    model = base.read_text()
    names = re.findall(r'^variables \{ name: "([^"]+)"', model, re.M)
    variables, constraints = connectivity_rows(read_mps(source), names)
    output.write_text(model + '\n'.join([*variables, *constraints]) + '\n')
    print(f'{len(variables)} directed arc variables, {len(constraints)} tree constraints')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('base', type=Path, help='Full or capacity-only native model from rococo_cutsets.py')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    write_backbone(args.mps, args.base, args.output)
