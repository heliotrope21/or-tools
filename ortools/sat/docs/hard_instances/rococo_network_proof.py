"""Screen 10/11-link networks and check survivors with the original CP-SAT model."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
from time import monotonic

from rococo_cutsets import read_mps, recover_network, require
from rococo_exchange import search
from rococo_routes import read_solution, verify
from rococo_tree_bound import tree_data


def encode(source):
    ends, costs, traffic = tree_data(source)
    _, _, demands = recover_network(read_mps(source))
    loads = {tuple(sorted((u, v))): a + b if max(a, b) > 128 else 0 for u, v, a, b in demands}
    require(sum(a + b for _, _, a, b in demands) - sum(loads.values()) == 2030,
            'unexpected light demand volume')
    lines = []
    for i in sorted(range(len(ends)), key=lambda i: costs[i][1]):
        u, v = ends[i]
        require(0 <= u < v < 10 and all(a > 0 for a in costs[i]) and
                list(costs[i]) == sorted(costs[i]), 'invalid edge or menu')
        lines.append((i, u, v, *costs[i], loads[u, v]))
    return ''.join(' '.join(map(str, row)) + '\n' for row in lines + traffic)


def prove(source, witness, binary, folder):
    started = monotonic()
    folder.mkdir(parents=True, exist_ok=False)
    data = read_mps(source)
    limit = verify(data, read_solution(witness, data)) - 1
    encoded = encode(source)
    (folder / 'network.dat').write_text(encoded)

    def screen(job):
        k, shard = job
        run = subprocess.run([str(binary.resolve()), str(k), str(limit), str(shard), "4"], input=encoded,
                             text=True, capture_output=True, check=True, timeout=1500)
        print(k, shard, run.stderr, flush=True)
        branches = [list(map(int, line.split())) for line in run.stdout.splitlines()]
        require(all(len(set(row)) == len(row) == k and min(row) >= 0 and max(row) < 45
                    for row in branches), 'invalid high-link set')
        return branches

    jobs = [(k, shard) for k in (10, 11) for shard in range(4)]
    branches = [[], []]
    with ThreadPoolExecutor(max_workers=8) as pool:
        for (k, _), rows in zip(jobs, pool.map(screen, jobs), strict=True):
            branches[k - 10].extend(rows)
    summary = {}
    for k, rows in zip((10, 11), branches, strict=True):
        path = folder / f'networks{k}.json'
        path.write_text(json.dumps(rows) + '\n')
        trial = folder / f'routing{k}'
        search(source, witness, trial, trees=path)
        results = json.loads((trial / 'summary.json').read_text())['results']
        require(len(results) == len(rows), 'missing or duplicate branch')
        closed = all(status == 'INFEASIBLE' for status, _ in results.values())
        summary[k] = dict(candidates=len(rows), closed=closed)
    summary['seconds'] = monotonic() - started
    summary['cutoff'] = limit
    (folder / 'result.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('witness', type=Path)
    parser.add_argument('binary', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    prove(args.mps, args.witness, args.binary, args.output)
