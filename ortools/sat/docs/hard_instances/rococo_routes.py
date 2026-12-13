"""Route rococo demands on selected equipment topologies and verify original MPS witnesses."""

import argparse
import json
from pathlib import Path
import re

from rococo_cutsets import menu_projection, read_mps, recover_network, require, write_model


def read_solution(report, data):
    result = json.loads(report.read_text())
    if 'instance' not in result:
        verify(data, result)
        return {v: result.get(v, 0) for v in data[3]}
    if Path(result['instance']).suffix == '.fzn':
        require(result['status'] in ('FEASIBLE', 'OPTIMAL') and result['returncode'] == 0, 'expected a FlatZinc solution')
        log = (report.parent / result['log']).read_text()
        printed = re.findall(r'^(id\d+) = (true|false|\d+);$', log, re.M)
        assignment = {v: int(x == 'true') if x in ('true', 'false') else int(x) for v, x in printed}
        for r, row in data[1].items():
            if data[0][r] == 'E' and len(row) == 1 and next(iter(row.values())) == 1:
                assignment[next(iter(row))] = data[2][r]
        require(verify(data, assignment) == int(result['objective']), 'invalid FlatZinc incumbent')
        return assignment
    require(result['status'] in ('FEASIBLE', 'OPTIMAL') and result['returncode'] == 10, 'expected a native solution')
    names = re.findall(r'^variables \{ name: "(\w+)"', Path(result['instance']).read_text(), re.M)
    raw = (report.parent / result['response']).read_text()
    require(f"status: {result['status']}\n" in raw, 'inconsistent native status')
    amounts = map(int, re.findall(r'^solution: (-?\d+)$', raw, re.M))
    return dict(zip(names, amounts, strict=True))


def verify(data, selected):
    senses, rows, rhs, bounds, _ = data
    require(selected.keys() <= bounds.keys(), 'unknown original variable')
    values = dict.fromkeys(bounds, 0)
    values.update(selected)
    require(all(type(n) is int and 0 <= n <= bounds[v]['UP'] for v, n in values.items()), 'invalid variable bound')
    objective, = (r for r in rows if senses[r] == 'N')
    for r, row in rows.items():
        n = sum(values[v] * a for v, a in row.items())
        if r == objective:
            score = n - rhs[r]
        else:
            require({'E': n == rhs[r], 'L': n <= rhs[r], 'G': n >= rhs[r]}[senses[r]], f'invalid original row {r}')
    print(f'Original objective {score}, all {len(rows) - 1} rows and {len(bounds)} domains verified')
    return score


def restrict(mps, data, output, plans, fixed, cutoff, extra_cheap, extra_link, allow_low=False, *, high_tree=None):
    menus, _, _ = recover_network(data)
    proposals = [read_solution(plan, data) for plan in plans]
    active = {e for e, menu in enumerate(menus) if any(p[v] for p in proposals for v, _ in menu)}
    if high_tree is not None:
        active = set(high_tree)
    objective, = (row for name, row in data[1].items() if data[0][name] == 'N')
    if extra_cheap:
        require(extra_cheap > 0 and not fixed, 'extra links require a positive count and adjustable equipment')
        prices, _ = menu_projection(data, menus, objective)
        extra = sorted(set(range(len(menus))) - active, key=lambda e: (sum(prices[v] for v, _ in menus[e]), e))
        active.update(extra[:extra_cheap])
    if isinstance(extra_link, int):
        extra_link = (extra_link,)
    for edge in extra_link or ():
        require(not fixed and 0 <= edge < len(menus), "invalid extra physical edge")
        active.add(edge)
    locked = {v: 0 for e, menu in enumerate(menus) if e not in active for v, _ in menu}
    if allow_low:
        require(not fixed, 'allow-low requires adjustable equipment')
        _, _, order = menu_projection(data, menus, objective, include_order=True)
        for menu in order:
            locked.pop(menu[0][0], None)
    if fixed:
        require(len(proposals) == 1, 'fixed equipment requires exactly one proposal')
        locked = {v: proposals[0][v] for menu in menus for v, _ in menu}
    write_model(mps, output, False)
    model = output.read_text()
    def fix_domain(match):
        var = match[1]
        if var not in locked:
            return match[0]
        n = locked[var]
        require(n in (0, 1), 'non-Boolean equipment choice')
        return f'variables {{ name: "{var}" domain: [{n}, {n}] }}'
    model = re.sub(r'^variables \{ name: "(\w+)" domain: \[0, 1\] \}$', fix_domain, model, flags=re.M)
    if cutoff is not None:
        total, = objective
        index = sorted(data[3]).index(total)
        model += f'constraints {{ name: "cost_cutoff" linear {{ vars: [{index}] coeffs: [1] domain: [0, {cutoff}] }} }}\n'
    total, = objective
    originals = sorted(data[3])
    feasible_hints = [p for p in proposals if p.keys() == data[3].keys()
                      and all(p[v] == value for v, value in locked.items())
                      and (cutoff is None or p[total] <= cutoff)]
    if feasible_hints:
        hint = min(feasible_hints, key=lambda h: h[total])
        verify(data, hint)
        model += f'solution_hint {{ vars: {list(range(len(originals)))} values: {[hint[v] for v in originals]} }}\n'
    output.write_text(model)
    print(f'{len(active)} allowed physical links and {len(locked)} fixed equipment bits')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    sub = parser.add_subparsers(dest='mode', required=True)
    build = sub.add_parser('build')
    build.add_argument('output', type=Path)
    build.add_argument('plans', type=Path, nargs='+')
    build.add_argument('--fix-equipment', action='store_true')
    build.add_argument('--cutoff', type=int)
    build.add_argument('--extra-cheap', type=int, default=0, help='also allow this many low-cost full-capacity links')
    build.add_argument('--extra-link', type=int, help='allow one more edge by its zero-based menu index')
    build.add_argument('--allow-low', action='store_true', help='permit the 128 tier on all excluded links')
    check = sub.add_parser('verify')
    check.add_argument('input', type=Path, help='native result.json or sparse original-variable JSON')
    check.add_argument('--save', type=Path, help='save the verified positive original variable values')
    args = parser.parse_args()
    data = read_mps(args.mps)
    if args.mode == 'build':
        restrict(args.mps, data, args.output, args.plans, args.fix_equipment, args.cutoff, args.extra_cheap, args.extra_link, args.allow_low)
    else:
        raw = json.loads(args.input.read_text())
        report = 'instance' in raw
        selected = read_solution(args.input, data) if report else raw
        score = verify(data, selected)
        if report:
            require(int(raw['objective']) == score, 'native objective differs from the verified original score')
        if args.save:
            args.save.write_text(json.dumps({v: x for v, x in sorted(selected.items()) if x}, indent=2) + '\n')


if __name__ == '__main__':
    main()
