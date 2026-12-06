"""Replay the saved map10 partition, requiring native INFEASIBLE on every leaf."""

import argparse
import hashlib
import json
import math
from pathlib import Path
from time import monotonic

from map10_case_cuts import write_branch
from map10_diagram import affordable_supports
from map10_proof import solve_projection
from map10_verify import verify


def replay(mps, witness, certificate, folder, workers, seconds):
    started = monotonic()
    guide = json.loads(certificate.read_text())
    if hashlib.sha256(mps.read_bytes()).hexdigest() != guide['mps_sha256']:
        raise ValueError('MPS digest differs from the partition input')
    choices, checked = verify(mps, witness)
    if checked['objective'] != guide['objective']:
        raise ValueError('incumbent objective differs from the certificate')
    target = 1 - checked['objective']
    data = affordable_supports(mps)
    folder.mkdir(parents=True, exist_ok=False)
    stack = [('', set(), set())]
    visited = set()
    leaves = {}
    status = 'OPTIMAL'
    while stack:
        path, bought, banned = stack.pop()
        visited.add(path)
        if path in guide['splits']:
            pivot = guide['splits'][path]
            if pivot not in data[0] or pivot in bought | banned:
                raise ValueError(f'invalid or already decided parcel at {path}')
            stack.extend([(path + '1', bought | {pivot}, banned),
                          (path + '0', bought, banned | {pivot})])
            continue
        name = 'case' + path
        model = folder / (name + '.pbtxt')
        probes = [guide['probes'][path]] if path in guide['probes'] else []
        write_branch(model, data, choices, bought, banned, 48, target, probe_choices=probes)
        limit = min(90, math.floor(started + seconds - monotonic()))
        if limit < 2:
            status = 'TIME_LIMIT'
            break
        result = solve_projection(model, folder / name, workers, limit)
        leaves[name] = dict(status=result['status'], seconds=result['wall_seconds'],
                            sha256=hashlib.sha256(model.read_bytes()).hexdigest())
        if result['status'] != 'INFEASIBLE':
            status = 'OPEN'
            break
    if status == 'OPTIMAL' and (set(guide['splits']) - visited
                                or any('case' + path not in leaves for path in guide['probes'])):
        raise ValueError('unused split or portfolio in certificate')
    elapsed = monotonic() - started
    report = dict(status=status, incumbent=checked, target=target, workers=workers,
                  elapsed_seconds=round(elapsed, 3), within_budget=elapsed <= seconds, leaves=leaves)
    (folder / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{status}, {len(leaves)} leaves, {elapsed:.3f}s', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path, help='New directory for regenerated models and responses')
    docs = Path(__file__).resolve().parent
    parser.add_argument('--witness', type=Path, default=docs / 'map10_incumbent_495.json')
    parser.add_argument('--certificate', type=Path, default=docs / 'map10_certificate.json')
    parser.add_argument('--workers', type=int, default=4, choices=range(4, 13))
    parser.add_argument('--seconds', type=int, default=1800, choices=range(1, 1801), metavar='1..1800')
    args = parser.parse_args()
    replay(args.mps, args.witness, args.certificate, args.output, args.workers, args.seconds)
