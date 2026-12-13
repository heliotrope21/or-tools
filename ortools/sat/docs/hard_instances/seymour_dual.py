"""Find and verify an integer-scaled fractional row packing for seymour."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

from seymour_reduce import load, reduce_cover


def packing(source, output, scale, report):
    forced, rows = reduce_cover(load(source))
    incident = defaultdict(list)
    for i, row in enumerate(rows):
        for v in row:
            incident[v].append(i)
    if report:
        r = json.loads(report.read_text())
        if r['status'] not in ('OPTIMAL', 'FEASIBLE'):
            raise ValueError('missing packing')
        raw = (report.parent / r['response']).read_text()
        weights = [int(x) for x in re.findall(r'^solution: (-?\d+)$', raw, re.M)]
        if len(weights) != len(rows) or min(weights) < 0:
            raise ValueError('invalid weights')
        if any(sum(weights[i] for i in ids) > scale for ids in incident.values()):
            raise ValueError('overloaded column')
        score = sum(weights) + scale * len(forced)
        print('scaled bound', score, 'integer lower bound', (score + scale - 1) // scale)
        output.write_text(json.dumps(dict(scale=scale, weights={i: w for i, w in enumerate(weights) if w})) + '\n')
        return
    with output.open('w') as out:
        for i in range(len(rows)):
            print(f'variables {{ name: "w{i}" domain: [0, {scale}] }}', file=out)
        for v in sorted(incident):
            ids = incident[v]
            print(f'constraints {{ linear {{ vars: {ids} coeffs: {[1]*len(ids)} domain: [0, {scale}] }} }}', file=out)
        print(f'objective {{ vars: {list(range(len(rows)))} coeffs: {[-1]*len(rows)} scaling_factor: -1 }}', file=out)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--scale', type=int, default=10000)
    parser.add_argument('--verify', type=Path)
    args = parser.parse_args()
    if args.scale <= 0:
        parser.error('scale must be positive')
    packing(args.source, args.output, args.scale, args.verify)
