"""Replay the full rococo optimality argument from the MPS and a feasible witness."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic

from rococo_backbone import write_backbone
from rococo_counts import generate as partition
from rococo_cutsets import require, write_model
from rococo_exchange import search
from rococo_network_proof import prove
from rococo_tree_candidates import generate as tree_candidates


def replay(source, witness, binary, folder):
    start = monotonic()
    folder.mkdir(parents=True, exist_ok=False)
    middle = folder / 'networks'
    prove(source, witness, binary, middle)
    finish(source, witness, folder, start)


def finish(source, witness, folder, start):
    report = json.loads((folder / 'networks/result.json').read_text())
    cutoff = report['cutoff']
    capacity = folder / 'capacity.pbtxt'
    write_model(source, capacity, False, capacity_only=True, threshold_cuts=True)
    backbone = folder / 'backbone.pbtxt'
    write_backbone(source, capacity, backbone)
    partition(source, backbone, folder, cutoff)
    tree_candidates(source, capacity, folder / 'trees.pbtxt', cutoff)
    search(source, witness, folder / 'nine', trees=folder / 'trees.json')
    results = json.loads((folder / 'nine/summary.json').read_text())['results']
    require(len(results) == len(json.loads((folder / 'trees.json').read_text())), 'missing tree')
    report['9'] = dict(candidates=len(results), closed=all(s == 'INFEASIBLE' for s, _ in results.values()))
    for k in (12, 14):
        out = folder / f'run{k}'
        params = ('num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"reduced_costs" '
                  'subsolvers:"quick_restart" random_seed:3')
        subprocess.run([sys.executable, str(Path(__file__).with_name('run_experiment.py')),
                        str(folder / f'count{k}.pbtxt'), str(out), '--workers', '4',
                        '--seconds', '75', '--parameters', params], check=True)
        result = json.loads((out / 'result.json').read_text())
        closed = (result['returncode'] == 20 and result['status'] == 'INFEASIBLE'
                  and 'status: INFEASIBLE' in (out / 'response.txt').read_text().splitlines())
        report['12-13' if k == 12 else '14-45'] = dict(closed=closed)
    report['status'] = ('OPTIMAL' if all(report[key]['closed'] for key in ('9', '10', '11', '12-13', '14-45'))
                        else 'OPEN')
    report['network_seconds'] = report.pop('seconds')
    report['elapsed_seconds'] = monotonic() - start
    report['within_budget'] = report['elapsed_seconds'] <= 1800
    (folder / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    print(report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('witness', type=Path)
    parser.add_argument('binary', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    replay(args.mps, args.witness, args.binary, args.output)
