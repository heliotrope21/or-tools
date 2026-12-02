"""Check the exact four-departure quota runs and combine one parent's score bounds."""

import argparse
import filecmp
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from run_experiment import REPO, parse_result
from tower_capacity_cuts import verify_proof_command


DOCS = Path(__file__).resolve().parent
REQUIRED = (1, 5, 6, 8, 11, 12, 15, 18, 20, 22, 23, 26, 30, 33, 34, 35, 37, 39, 40, 41, 43, 44, 47)


def generator_options(history, original):
    def reports(folder, *names):
        return [history / f'tower-{folder}' / f'{name}-run' / 'result.json' for name in names]

    return [
        '--exact', '--balanced-load', '--handset-score', '--direct', '--forced-winners',
        '--reference', DOCS / 'tower_incumbent_213.dzn', '--lower', '214', '--upper', '217',
        '--score-counts', '--capacity-counts', '--native-mask-proofs', original,
        *reports('capacity-cuts', 'mask', 'mask-recovery'),
        '--outside-new-overload-proofs', *reports('overload-service', 'no-new-overload', 'one-new-overload'),
        '--outside-loss-proofs', *reports('load-bounds', 'no-loss', 'one-two-loss', 'loss-3-6'),
        '--outside-gain-proofs', *reports('service-change', 'gain-7', 'gain-8', 'gain-9', 'gain-10', 'gain-11-retry'),
        *reports('overload-service', 'gain-12'), '--outside-power-window', original,
        history / 'tower-thresholds/original-radius-one-proof/result.json', '--require-far-from', *map(str, REQUIRED),
    ]


def checked_child(report, data, options, group, down, quota):
    result = json.loads(report.read_text())
    instance = Path(result['instance'])
    with TemporaryDirectory() as tmp:
        expected = Path(tmp) / instance.name
        subprocess.run([sys.executable, DOCS / 'tower_capacity_cuts.py', data, expected, *options,
                        '--exact-far-towers', '4', '--required-far-count', str(group),
                        '--far-down-count', str(down), '--required-down-count', str(quota)],
                       check=True, stdout=subprocess.DEVNULL)
        if not filecmp.cmp(expected, instance, shallow=False):
            raise ValueError(f'{report}: source bytes differ from the regenerated quota model')

    command = verify_proof_command(report, 'sat_runner', f'--input={instance}')
    response_file = report.parent.resolve() / 'response.txt'
    if (len(command) != 4 or command[:3] != [str(REPO / 'build/bin/sat_runner'), f'--input={instance}',
                                             f'--output={response_file}'] or result['response'] != response_file.name):
        raise ValueError(f'{report}: expected the native command on this exact model and response')
    # These experiments vary the budgets, portfolio and seed. Other parameters
    # can restrict the feasible set (for example, fixing the solution hint).
    limits = re.fullmatch(r'--params=max_time_in_seconds:(\d+) num_workers:(\d+) log_search_progress:true'
                          r'(?: (?:num_full_subsolvers:\d+|subsolvers:"\w+"|random_seed:\d+))*', command[3])
    if (not limits or int(limits[1]) != result['solver_limit_seconds'] or int(limits[2]) != result['workers']
            or not 1 <= result['workers'] <= 12 or not 1 <= result['solver_limit_seconds'] <= 1800):
        raise ValueError(f'{report}: unexpected solver parameters')
    log = (report.parent / (instance.name + '.log')).read_text()
    logged = parse_result(log, False)
    if (f"Initial optimization model '{instance.stem}':" not in log
            or any(result[k] != value for k, value in logged.items())):
        raise ValueError(f'{report}: solver log and report disagree')

    response = response_file.read_text()
    status = result['status']
    native_status = re.findall(r'^status: (\w+)$', response, re.M)
    codes = {'INFEASIBLE': 20, 'UNKNOWN': 0, 'FEASIBLE': 10, 'OPTIMAL': 10}
    if (status not in codes or codes[status] != result['returncode']
            or (native_status or ['UNKNOWN']) != [status]):
        raise ValueError(f'{report}: incomplete or inconsistent native status')
    bound = None
    if status != 'INFEASIBLE':
        raw_bounds = re.findall(r'^best_objective_bound: (\d+)$', response, re.M)
        if raw_bounds != [result['bound']] or not 214 <= int(raw_bounds[0]) <= 217:
            raise ValueError(f'{report}: missing or inconsistent native score bound')
        bound = int(raw_bounds[0])
    objective = None
    if status in ('FEASIBLE', 'OPTIMAL'):
        values = re.findall(r'^objective_value: (\d+)$', response, re.M)
        if values != [result['objective']] or not 214 <= int(values[0]) <= bound:
            raise ValueError(f'{report}: inconsistent native incumbent score')
        objective = int(values[0])
    return {'quota': quota, 'report': str(report), 'status': status, 'bound': bound, 'objective': objective}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('group', type=int, choices=(2, 3))
    parser.add_argument('down', type=int, choices=(2, 3))
    parser.add_argument('--child', action='append', required=True, nargs=2, metavar=('QUOTA', 'RESULT'))
    parser.add_argument('--history', type=Path, default=REPO / 'build/hard-instance-analysis')
    parser.add_argument('--original', type=Path,
                        default=REPO / 'datasets/selected-cp-sat-hard/fzn/tower_500_500_50_300-05.fzn')
    args = parser.parse_args()
    quotas = range(max(0, args.down - (4 - args.group)), min(args.down, args.group) + 1)
    if {int(q) for q, _ in args.child} != set(quotas):
        parser.error(f'this parent requires all quotas {list(quotas)}')
    options = generator_options(args.history, args.original)
    children = [checked_child(Path(path), args.data, options, args.group, args.down, int(q)) for q, path in args.child]
    caps = []
    for q in quotas:
        runs = [run for run in children if run['quota'] == q]
        bounds = [run['bound'] for run in runs if run['bound'] is not None]
        cap = min(bounds) if len(bounds) == len(runs) else 213
        if any(run['objective'] is not None and run['objective'] > cap for run in runs):
            raise ValueError(f'contradictory native outcomes at quota {q}')
        if cap >= 214:
            caps.append(cap)
    print(json.dumps({'total': 4, 'group': args.group, 'down': args.down, 'score_interval': [214, 217],
                      'excluded': not caps, 'score_upper_bound': max(caps, default=None), 'children': children},
                     indent=2))


if __name__ == '__main__':
    main()
