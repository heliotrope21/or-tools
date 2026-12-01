"""Solve and certify reblock115 from its original MPS under one wall-clock budget."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from decimal import Decimal, localcontext
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from reblock_closures import read, strengthen
from reblock_dates import verify_native_solution
from reblock_discount import prepare, verified_integer_bound, write_factor_model
from reblock_exact_tail import OBJECTIVE, write_centered
from reblock_prefix import write_native
from reblock_schedule import SCALE, verify

DOCS = Path(__file__).resolve().parent
SOLVE = DOCS.parents[3] / 'build/bin/solve'
LP_SEARCH = 'subsolvers:"max_lp" subsolvers:"lb_tree_search" subsolvers:"objective_lb_search_max_lp"'
FULL_SEARCH = (f'num_full_subsolvers:7 {LP_SEARCH} subsolvers:"quick_restart" '
               'subsolvers:"probing_max_lp" subsolvers:"no_lp" subsolvers:"default_lp"')


def replay(source, output, reference, seconds):
    started = time.monotonic()
    wall_start = time.time()
    output.mkdir(parents=True, exist_ok=False)
    stages = {}

    def elapsed():
        # On macOS the monotonic clock can pause while the host sleeps.
        return max(time.monotonic() - started, time.time() - wall_start)

    def remaining():
        seconds_left = int(seconds - elapsed())
        if seconds_left < 2:
            raise TimeoutError('proof deadline reached')
        return seconds_left

    def command(args, label, seconds_limit):
        timeout = min(remaining(), seconds_limit)
        with (output / f'{label}.log').open('w') as log:
            with subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, start_new_session=True) as process:
                try:
                    code = process.wait(timeout=timeout)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    os.killpg(process.pid, signal.SIGKILL)
                    raise
                if code:
                    raise subprocess.CalledProcessError(code, args)

    def solve(model, label, workers, limit, parameters, *, save_solution=False):
        result_dir = output / f'{label}-run'
        budget = min(limit, remaining() - 1)
        args = [sys.executable, DOCS / 'run_experiment.py', model, result_dir,
                '--workers', str(workers), '--seconds', str(budget), '--parameters', parameters]
        if save_solution:
            args.append('--save-solution')
        command(args, label, budget + 1)
        result = json.loads((result_dir / 'result.json').read_text())
        print(f"{label}: {result['status']} ({result['wall_seconds']}s)", flush=True)
        stages[label] = result['status']
        return result

    point, prices = output / 'cover-point.csv', output / 'prices.json'
    forward, lifted = output / 'forward.mps', output / 'lifted.mps'
    strengthen(source, forward, True)
    if reference is None:
        def find_schedule(seed):
            label = f'find-schedule-{seed}'
            params = f'extra_subsolvers:"max_lp" random_seed:{seed}'
            result = solve(forward, label, 4, 155, params, save_solution=True)
            if result['status'] in ('FEASIBLE', 'OPTIMAL') and 'solution' in result:
                path = output / f'{label}-run' / result['solution']
                return verify(source, path, True), path
            return None

        with ThreadPoolExecutor(max_workers=3) as pool:
            candidates = [entry for entry in pool.map(find_schedule, (1, 2, 3)) if entry is not None]
        if not candidates:
            raise ValueError('the initial CP-SAT search did not return a schedule')
        _, witness = min(candidates)
    else:
        schedule = json.loads(reference.read_text())
        _, columns, _ = read(source)
        coordinates = [tuple(map(int, v.split('_')[1:])) for v in columns]
        periods = 1 + max(t for _, t in coordinates)
        if len(schedule) != 1 + max(b for b, _ in coordinates) or any(
                type(s) is not int or not 0 <= s < periods for s in schedule):
            raise ValueError('expected one valid mining date per block')
        witness = output / 'reference.csv'
        with witness.open('w', newline='') as stream:
            csv.writer(stream).writerows((v, int(schedule[b] <= t))
                                        for v, (b, t) in zip(columns, coordinates, strict=True))
    cutoff = verify(source, witness, True)
    command([SOLVE, '--solver=glop', '--num_threads=1', '--time_limit=20s',
             f'--input={forward}', f'--output_csv={point}'], 'cover-point', 25)
    strengthen(source, lifted, True, point, lifted_covers=True)
    command([SOLVE, '--solver=glop', '--num_threads=1', '--time_limit=45s', f'--input={lifted}',
             f'--dump_response={prices.with_suffix("")}', '--dump_format=json'], 'prices', 50)
    branches = output / 'branches'
    command([sys.executable, DOCS / 'reblock_terminal.py', source, point, witness, prices,
             branches, '--all-omissions', '--insertion-splits', '35'], 'terminal', 60)

    # Terminal branches partition by the first missing block. For block 35,
    # insertability in the final period would strictly improve the optimum.
    omissions = sorted(branches.glob('omit-*.mps'))
    split = [p for p in omissions if p.name.startswith('omit-35-blocked-')]
    if len(split) != 2 or branches / 'omit-35.mps' not in omissions:
        raise ValueError('expected both resource cases of the last-period insertion test')
    omissions_closed = True
    for branch in omissions:
        if branch.name == 'omit-35.mps':
            continue
        native = branch.with_suffix('.pbtxt')
        write_native(branch, native)
        result = solve(native, branch.stem, 6, 200, f'num_full_subsolvers:4 {LP_SEARCH} subsolvers:"quick_restart"')
        if result['status'] != 'INFEASIBLE' or result['returncode'] != 20:
            omissions_closed = False
            print('The omission branch is open.', flush=True)

    target = branches / 'all-mined.mps'
    projected = output / 'prefix-models'
    data = prepare(source, target, projected, windows=True)
    for model in sorted(projected.glob('*.pbtxt')):
        solve(model, model.stem, 4, 20, f'num_full_subsolvers:3 {LP_SEARCH}')
    original_reference = cutoff
    best = cutoff
    raw_lower = None
    prior_lower = None
    blocks = len(data[2])
    for label in ('centered', 'centered-retry'):
        factor = output / ('factor.pbtxt' if prior_lower is None else 'retry-factor.pbtxt')
        centered = output / f'{label}.pbtxt'
        write_factor_model(target, factor, projected, output, witness, *data, window_logs=output)
        write_centered(source, target, factor, witness, centered)
        text = centered.read_text()
        domain = OBJECTIVE.search(text)
        anchor = int(domain[4])
        lower_limit = int(domain[3])
        if prior_lower is not None:
            # Both centers use Q minus at most one indicator per block.
            lower_limit = max(lower_limit, prior_lower)
            if lower_limit > anchor:
                raise ValueError('transferred bound contradicts the checked reference')
            centered.write_text(text[:domain.start(3)] + str(lower_limit) + text[domain.end(3):])
        result = solve(centered, label, 12, remaining(), FULL_SEARCH)
        logdir = output / f'{label}-run'
        lower = verified_integer_bound(centered, logdir / 'result.json', lower_limit, anchor)
        new_lower = cutoff + Decimal(lower - anchor) / SCALE
        raw_lower = new_lower if raw_lower is None else max(raw_lower, new_lower)
        prior_lower = lower
        if result['status'] in ('OPTIMAL', 'FEASIBLE'):
            candidate = logdir / 'original.csv'
            cost = verify_native_solution(source, centered, logdir / result['response'], output=candidate)
            if cost < cutoff + (Decimal(result['objective']) - anchor) / SCALE:
                raise ValueError('centered objective exceeds the returned schedule cost')
            if cost < best:
                best, cutoff, witness = cost, cost, candidate
                prior_lower -= blocks
        if raw_lower == best or seconds - elapsed() < 10:
            break
    exact = omissions_closed and raw_lower == best
    duration = elapsed()
    report = {'status': 'OPTIMAL' if exact and duration <= seconds else 'INCOMPLETE',
              'verified_reference': str(original_reference), 'omissions_closed': omissions_closed,
              'all_mined_lower': str(raw_lower), 'best_verified': str(best),
              'seconds': round(duration, 3), 'stages': stages}
    (output / 'proof.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--reference', type=Path, help='Optional JSON dates for a warm proof replay')
    parser.add_argument('--seconds', type=int, choices=range(10, 1801), metavar='10..1800', default=1800)
    args = parser.parse_args()
    with localcontext(prec=60):
        replay(args.source.resolve(), args.output.resolve(), args.reference, args.seconds)
