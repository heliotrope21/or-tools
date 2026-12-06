"""Solve map10 starting from the unmodified MPS with no supplied incumbent."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
from time import monotonic

from map10_proof import prove


def solve(mps, folder, seconds, workers, primal_seconds):
    started = monotonic()
    folder.mkdir(parents=True, exist_ok=False)
    primal = folder / 'primal'
    primal_workers = min(5, workers)
    params = ('num_full_subsolvers:4 subsolvers:"max_lp" subsolvers:"core" '
              'subsolvers:"quick_restart" subsolvers:"reduced_costs" random_seed:1')
    subprocess.run([sys.executable, str(Path(__file__).with_name('run_experiment.py')),
                    str(mps), str(primal), '--workers', str(primal_workers),
                    '--seconds', str(min(primal_seconds, seconds)), '--parameters', params,
                    '--save-solution'], check=True)
    result = json.loads((primal / 'result.json').read_text())
    report = dict(workers=workers, budget_seconds=seconds, primal_status=result['status'],
                  primal_seconds=result['wall_seconds'], primal_objective=result['objective'],
                  proof_rounds=[])
    status = 'NO_INCUMBENT'
    if result['status'] in ('FEASIBLE', 'OPTIMAL') and 'solution' in result:
        witness = primal / result['solution']
        status = 'TIME_LIMIT'
        while (remaining := math.floor(started + seconds - monotonic())) > 1:
            folder_name = f"proof-{len(report['proof_rounds']) + 1}"
            proof = folder / folder_name
            status = prove(mps, witness, proof, workers, remaining)
            run = json.loads((proof / 'proof.json').read_text())
            report['proof_rounds'].append(dict(directory=folder_name, status=status,
                                               objective=run['incumbent']['objective'],
                                               seconds=run['elapsed_seconds']))
            if status != 'IMPROVED':
                break
            witness = proof / 'improved.json'
            status = 'TIME_LIMIT'
    elapsed = monotonic() - started
    report.update(status=status, elapsed_seconds=round(elapsed, 3), within_budget=elapsed <= seconds)
    (folder / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path, help='New directory for the run')
    parser.add_argument('--workers', type=int, default=8, choices=range(4, 13))
    parser.add_argument('--seconds', type=int, default=1800, choices=range(1, 1801), metavar='1..1800')
    parser.add_argument('--primal-seconds', type=int, default=60, help='Initial MPS search wall-time budget')
    args = parser.parse_args()
    if args.primal_seconds < 1:
        parser.error('--primal-seconds must be positive')
    solve(args.mps, args.output, args.seconds, args.workers, args.primal_seconds)
