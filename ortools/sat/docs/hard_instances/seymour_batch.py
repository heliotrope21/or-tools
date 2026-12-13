"""Partition a minimum Seymour exchange by the first omitted seed column."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic

from seymour_exchange import branch_constraints, build, components, load, reduce_cover


def run(args):
    start = monotonic()
    args.folder.mkdir(parents=True, exist_ok=False)
    _, rows = reduce_cover(load(args.source))
    names, large = components(rows)[-1]
    seed = set(json.loads(args.witness.read_text())).intersection(names)
    base = args.folder / 'base.pbtxt'
    build(args.source, args.witness, base, args.radius, minimal=True, exact=True, packing=True)
    prefix = base.read_text()
    runner = Path(__file__).with_name('run_experiment.py')

    def solve(i, retry=False):
        name = f'strong{i}' if retry else f'pin{i}'
        model = args.folder / (name + '.pbtxt')
        extra = branch_constraints(names, large, seed, args.radius, (i, len(seed)), True, True, ranked=retry)
        model.write_text(prefix + '\n'.join(extra) + '\n')
        remaining = int(args.seconds - (monotonic() - start))
        if remaining < 6:
            return i, 'SKIPPED'
        trial = args.folder / name
        limit = args.retry if retry else args.limit
        random_seed = 7 if retry else 2
        subprocess.run([sys.executable, str(runner), str(model), str(trial),
                        '--workers', '1', '--seconds', str(min(limit, remaining)),
                        '--parameters', f'linearization_level:0 cp_model_probing_level:1 random_seed:{random_seed}'],
                       check=True, stdout=subprocess.DEVNULL)
        result = json.loads((trial / 'result.json').read_text())
        status = result['status']
        if status == 'INFEASIBLE':
            log = (trial / result['log']).read_text()
            if result['returncode'] != 20 or '\nstatus: INFEASIBLE\n' not in log:
                raise ValueError(f'unconfirmed infeasibility for {i}')
        print(i, status, result['wall_seconds'], flush=True)
        return i, status

    with ThreadPoolExecutor(args.jobs) as pool:
        results = dict(pool.map(solve, range(len(seed))))
        if args.retry:
            pending = [i for i in range(len(seed)) if results[i] == 'UNKNOWN']
            results.update(pool.map(lambda i: solve(i, retry=True), pending))
    unresolved = [i for i in range(len(seed)) if results[i] != 'INFEASIBLE']
    summary = dict(radius=args.radius, branches=len(seed), unresolved=unresolved,
                   seconds=monotonic() - start)
    (args.folder / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'witness', 'folder'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--radius', required=True, type=int,
                        help='requires all smaller exchanges already excluded')
    parser.add_argument('--jobs', type=int, default=8)
    parser.add_argument('--seconds', type=int, default=1700)
    parser.add_argument('--limit', type=int, default=150)
    parser.add_argument('--retry', type=int, default=0,
                        help='seconds per UNKNOWN branch with exact private-row counts')
    args = parser.parse_args()
    if args.retry and not 6 <= args.retry <= args.seconds:
        parser.error('retry must be zero or within 6..seconds')
    if not (1 <= args.jobs <= 12 and 6 <= args.limit <= args.seconds <= 1800 and args.radius > 0):
        parser.error('require 1..12 jobs, 6 <= limit <= seconds <= 1800 and positive radius')
    run(args)
