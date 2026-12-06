"""Reconstruct maximal reachability for selected paid parcels and check the original map10 MPS."""

import argparse
import csv
from decimal import Decimal
from functools import cache
import json
from pathlib import Path
import re

from csched008_reformulate import read_mps


def read_choices(path, paid, fzn_log):
    if fzn_log:
        vectors = re.findall(r'^parcel = array1d\(1\.\.(\d+), \[([^\]]+)\]\);$', path.read_text(), re.M)
        if not vectors:
            raise ValueError('no complete parcel vector in FlatZinc log')
        size, items = vectors[-1]
        flags = [item.strip() for item in items.split(',')]
        if int(size) != len(paid) or len(flags) != len(paid) or set(flags) - {'true', 'false'}:
            raise ValueError('unexpected FlatZinc parcel vector')
        return {name for name, flag in zip(sorted(paid), flags, strict=True) if flag == 'true'}
    if path.suffix == '.csv':
        values = {}
        with path.open() as f:
            for name, value in csv.reader(f):
                if name in paid:
                    bit = Decimal(value)
                    if bit not in (0, 1) or name in values:
                        raise ValueError(f'invalid or repeated paid parcel {name}')
                    values[name] = int(bit)
        if values.keys() != paid:
            raise ValueError('incomplete paid-parcel vector in the MPS solution CSV')
        return {name for name, bit in values.items() if bit}
    choices = json.loads(path.read_text())
    if (not isinstance(choices, list) or not all(isinstance(name, str) for name in choices)
            or len(choices) != len(set(choices)) or set(choices) - paid):
        raise ValueError('expected a list of distinct original paid parcel names')
    return set(choices)


def verify(mps, witness, fzn_log=False):
    senses, rows, rhs, bounds, integers = read_mps(mps)
    paid = set(rows['c_budget'])
    selected = read_choices(witness, paid, fzn_log)
    if senses.keys() != rows.keys() or not paid <= integers:
        raise ValueError('missing budget parcels or original rows')
    values = {y: int(y in selected or y not in paid) for y in integers}
    reach_states = {x for x in bounds if x.startswith('x_')}
    owners, predecessors, fixed_zero = {}, {}, set()
    for row, sense in senses.items():
        terms = rows[row]
        if sense == 'G':
            x, = [v for v, w in terms.items() if w == -1 and v in reach_states]
            y, = [v for v, w in terms.items() if w == 1 and v in integers]
            if len(terms) != 2 or rhs[row] or x in owners:
                raise ValueError(f'unexpected parcel link {row}')
            owners[x] = y
        elif sense == 'L' and row != 'c_budget':
            x, = [v for v, w in terms.items() if w == 1 and v in reach_states]
            parents = [v for v, w in terms.items() if w == -1 and v in reach_states]
            if len(parents) + 1 != len(terms) or rhs[row] or x in predecessors:
                raise ValueError(f'unexpected reachability row {row}')
            predecessors[x] = parents
        elif sense == 'E' and rhs[row] == 0:
            x, = terms
            if terms[x] != 1:
                raise ValueError(f'unexpected fixed state {row}')
            fixed_zero.add(x)
    if owners.keys() != reach_states:
        raise ValueError('missing parcel links for reachability states')

    # At fixed parcels, a state can be positive only if its parcel is selected
    # and some predecessor can be positive. Setting all such states to one
    # simultaneously attains their upper bounds on the layered graph.
    @cache
    def reachable(x):
        return int(x not in fixed_zero and values[owners[x]]
                   and (x not in predecessors or any(reachable(p) for p in predecessors[x])))

    values.update((x, reachable(x)) for x in reach_states)
    for v in bounds.keys() - values.keys():
        values[v] = bounds[v]['FX']
    for v, domain in bounds.items():
        n = values[v]
        if (n < domain.get('LO', 0) or ('UP' in domain and n > domain['UP'])
                or ('FX' in domain and n != domain['FX']) or (v in integers and not isinstance(n, int))):
            raise ValueError(f'{v}={n} violates its original domain {domain}')
    objectives = []
    for row, sense in senses.items():
        activity = sum(values[v] * a for v, a in rows[row].items())
        b = rhs[row]
        if sense == 'N':
            objectives.append(activity - b)
        elif ((sense == 'E' and activity != b) or (sense == 'G' and activity < b)
              or (sense == 'L' and activity > b) or sense not in ('E', 'G', 'L')):
            raise ValueError(f'{row}: activity {activity} violates original {sense} row with RHS {b}')
    objective, = objectives
    return selected, dict(objective=objective, paid_parcels=len(selected), required_parcels=len(integers - paid),
                          spent=sum(rows['c_budget'][y] for y in selected), budget=rhs['c_budget'],
                          variables=len(values), constraints=len(senses) - 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('witness', type=Path, help='JSON array of paid parcel names or full MPS solution CSV')
    parser.add_argument('--fzn-log', action='store_true', help='read the last map10_reachability.py parcel vector')
    parser.add_argument('--expect', type=int, help='require this original minimization objective')
    parser.add_argument('--save', type=Path, help='write the checked choices as JSON')
    args = parser.parse_args()
    selected, result = verify(args.mps, args.witness, args.fzn_log)
    if args.expect is not None and result['objective'] != args.expect:
        raise ValueError(f"expected objective {args.expect}, got {result['objective']}")
    if args.save:
        args.save.write_text(json.dumps(sorted(selected)) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
