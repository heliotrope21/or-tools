"""Prove a map10 incumbent by partitioning purchases and solving CP-SAT relaxations."""

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
from time import monotonic

from map10_case_cuts import write_branch
from map10_cases import summary
from map10_cut_master import selected_parcels
from map10_diagram import affordable_supports, bits, branch_supports
from map10_partition import charge_bound
from map10_verify import verify


def solve_projection(model, out, workers, limit):
    parameters = ('num_full_subsolvers:3 subsolvers:"max_lp" subsolvers:"reduced_costs" '
                  'subsolvers:"quick_restart" random_seed:3')
    subprocess.run([sys.executable, str(Path(__file__).with_name('run_experiment.py')),
                    str(model), str(out), '--workers', str(workers), '--seconds', str(limit),
                    '--parameters', parameters], stdout=subprocess.DEVNULL, check=True)
    result = json.loads((out / 'result.json').read_text())
    status = result['status']
    if status in ('OPTIMAL', 'FEASIBLE', 'INFEASIBLE'):
        response = (out / result['response']).read_text().splitlines()
        code = 20 if status == 'INFEASIBLE' else 10
        if result['returncode'] != code or f'status: {status}' not in response:
            raise ValueError(f'{out}: inconsistent native response')
    return result


class Improvement(Exception):
    """The original MPS confirmed a better parcel selection."""


def prove(source, witness, folder, workers, seconds):
    start = monotonic()
    deadline = start + seconds
    folder.mkdir(parents=True, exist_ok=False)
    selected, incumbent = verify(source, witness, False)
    floor = 1 - incumbent['objective']
    data = affordable_supports(source)
    names, costs, budget, rewards, required, families = data
    prices = [costs[p] for p in names]
    index = {name: i for i, name in enumerate(names)}
    results = {}

    def visit(key, bought, banned, inherited):
        if monotonic() >= deadline:
            raise TimeoutError
        residual = branch_supports(names, costs, budget, families, bought, banned)
        mandatory, frequency = summary(residual, rewards)
        left = budget - sum(prices[p] for p in bought)
        upper = min(inherited, charge_bound(mandatory, prices, left)) if left >= 0 else 0
        current = dict(bought=[names[p] for p in sorted(bought)],
                       banned=[names[p] for p in sorted(banned)], upper=upper)
        results[key] = current
        if upper < floor:
            current['reason'] = 'budget'
            return upper
        # Spend native search on small conditional models. If a relaxation still
        # admits spurious portfolios, separate one witness, then split exactly.
        if len(bought) + len(banned) >= 5 or not frequency:
            probes = []
            for iteration in range(2):
                model = folder / f'{key}-{iteration}.pbtxt'
                out = folder / f'{key}-{iteration}'
                write_branch(model, data, selected, current['bought'], current['banned'],
                             48, floor, probes)
                limit = min(25, math.floor(deadline - monotonic()))
                if limit < 2:
                    raise TimeoutError
                result = solve_projection(model, out, workers, limit)
                report = out / 'result.json'
                status = result['status']
                trial = dict(trial=out.name, status=status, wall_seconds=result['wall_seconds'])
                current.setdefault('trials', []).append(trial)
                if status == 'INFEASIBLE':
                    current.update(upper=floor - 1, reason='infeasible')
                    return floor - 1
                if status not in ('OPTIMAL', 'FEASIBLE'):
                    if status not in ('UNKNOWN', 'WATCHDOG_TIMEOUT'):
                        raise ValueError(f'{out}: {status}')
                    break
                portfolio = selected_parcels(report)
                mask = sum(1 << index[p] for p in portfolio)
                reachable = {n for n, paths in residual.items() if any(m & mask == m for m in paths)}
                actual = sum(rewards.get(n, 0) for n in reachable)
                trial.update(projected=int(result['objective']), reachable_score=actual)
                if status == 'OPTIMAL':
                    upper = min(upper, int(result['bound']))
                    current['upper'] = upper
                if actual >= floor and required <= reachable:
                    candidate = folder / 'improved.json'
                    candidate.write_text(json.dumps(sorted(portfolio)) + '\n')
                    _, checked = verify(source, candidate, False)
                    if checked['objective'] != -actual:
                        raise ValueError('original and support scores disagree')
                    current['improved_objective'] = -actual
                    raise Improvement
                probes.append(report)
        if not frequency:
            # A family may have no globally mandatory parcel even while it has
            # several nonempty alternative supports. Split on any remaining one.
            candidates = {p for paths in residual.values() for m in paths for p in bits(m)}
            if not candidates:
                raise ValueError('all terminals constant but the decision is unresolved')
            pivot = min(candidates)
        else:
            pivot = max(frequency, key=lambda p: (frequency[p], -p))
        current['split'] = names[pivot]
        low = visit(key + '0', bought, banned | {pivot}, upper)
        high = visit(key + '1', bought | {pivot}, banned, upper)
        current.update(upper=max(low, high), reason='partition')
        return current['upper']

    status = 'OPEN'
    try:
        upper = visit('case', set(), set(), sum(rewards.values()))
        if upper < floor:
            status = 'OPTIMAL'
    except Improvement:
        status = 'IMPROVED'
    except TimeoutError:
        status = 'TIME_LIMIT'
    elapsed = monotonic() - start
    report = dict(status=status, incumbent=incumbent, target=floor, workers=workers,
                  elapsed_seconds=round(elapsed, 3), nodes=results)
    (folder / 'proof.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{status} after {elapsed:.3f}s, {len(results)} tree nodes; {folder}/proof.json', flush=True)
    return status


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('witness', type=Path)
    parser.add_argument('output', type=Path, help='New directory for the run')
    parser.add_argument('--workers', type=int, default=8, choices=range(4, 13))
    parser.add_argument('--seconds', type=int, default=1800)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 1800:
        parser.error('choose a wall-time budget between 1 and 1800 seconds')
    prove(args.mps, args.witness, args.output, args.workers, args.seconds)
