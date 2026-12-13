"""Check all one- or two-link extensions of an original rococo incumbent, allowing low links everywhere."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic

from rococo_routes import read_mps, read_solution, recover_network, restrict, verify


def search(mps, witness, root, size=1, trees=None):
    start = monotonic()
    root.mkdir(parents=True, exist_ok=False)
    data = read_mps(mps)
    incumbent = read_solution(witness, data)
    limit = verify(data, incumbent) - 1
    menus, _, _ = recover_network(data)
    candidates = [e for e, menu in enumerate(menus) if sum(incumbent[v] * a for v, a in menu) <= 128]

    def solve(e):
        key = '_'.join(map(str, e))
        trial = root / f'edge{key}'
        model = trial.with_suffix('.pbtxt')
        if trees is None:
            restrict(mps, data, model, [witness], False, limit, 0, e, allow_low=True)
        else:
            restrict(mps, data, model, [witness], False, limit, 0, None, allow_low=True, high_tree=e)
        subprocess.run([sys.executable, str(Path(__file__).with_name('run_experiment.py')),
                        str(model), str(trial), '--workers', '4', '--seconds', '20'],
                       check=True, stdout=subprocess.DEVNULL)
        report = trial / 'result.json'
        result = json.loads(report.read_text())
        status = result['status']
        if status in ('FEASIBLE', 'OPTIMAL'):
            values = read_solution(report, data)
            cost = verify(data, values)
            if cost > limit or cost != int(result['objective']):
                raise ValueError('unexpected original cost')
            (trial / 'solution.json').write_text(json.dumps({v: x for v, x in values.items() if x}) + '\n')
        elif status == 'INFEASIBLE':
            if result['returncode'] != 20 or 'status: INFEASIBLE' not in (trial / 'response.txt').read_text().splitlines():
                raise ValueError('unconfirmed native infeasibility')
        return key, [status, result['objective']]

    with ThreadPoolExecutor(max_workers=3) as pool:
        branches = combinations(candidates, size) if trees is None else json.loads(trees.read_text())
        results = dict(pool.map(solve, branches))
    summary = dict(seconds=monotonic() - start, cutoff=limit, results=results)
    (root / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('witness', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--size', type=int, choices=(1, 2), default=1)
    parser.add_argument('--trees', type=Path, help='Tree list from rococo_tree_candidates.py')
    args = parser.parse_args()
    search(args.mps, args.witness, args.output, args.size, args.trees)
