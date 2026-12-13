"""Solve disjoint reduced Seymour cover components and check the combined witness."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic

from seymour_reduce import load, reduce_cover, write_cover


def components(rows):
    incident = defaultdict(list)
    for i, row in enumerate(rows):
        for v in row:
            incident[v].append(i)
    unseen = set(incident)
    groups = []
    while unseen:
        pending = [min(unseen)]
        columns = set()
        indices = set()
        while pending:
            v = pending.pop()
            if v in columns:
                continue
            columns.add(v)
            for i in incident[v]:
                if i not in indices:
                    indices.add(i)
                    pending.extend(rows[i] - columns)
        unseen -= columns
        groups.append((sorted(columns), [rows[i] for i in sorted(indices)]))
    return sorted(groups, key=lambda group: len(group[0]))


def solve(source, hint, folder, seconds):
    start = monotonic()
    folder.mkdir(parents=True, exist_ok=False)
    original = load(source)
    forced, rows = reduce_cover(original)
    seed = set(json.loads(hint.read_text()))
    chosen = set(forced)
    bound = len(forced)
    parts = []
    for index, (names, constraints) in enumerate(components(rows)):
        model = folder / f'part{index}.pbtxt'
        trial = folder / f'part{index}'
        write_cover(model, constraints, set(), seed.intersection(names))
        params = ('num_full_subsolvers:5 subsolvers:"max_lp" subsolvers:"lb_tree_search" '
                  'subsolvers:"objective_lb_search_max_lp" subsolvers:"reduced_costs" '
                  'subsolvers:"quick_restart" random_seed:7')
        remaining = int(seconds - (monotonic() - start))
        if remaining < 2:
            raise TimeoutError('component budget exhausted')
        subprocess.run([sys.executable, str(Path(__file__).with_name('run_experiment.py')),
                        str(model), str(trial), '--workers', '8', '--seconds', str(remaining),
                        '--parameters', params], check=True)
        report = json.loads((trial / 'result.json').read_text())
        if report['status'] not in ('FEASIBLE', 'OPTIMAL') or report['returncode'] != 10:
            raise ValueError('missing native solution')
        response = (trial / 'response.txt').read_text()
        bits = list(map(int, re.findall(r'^solution: (-?\d+)$', response, re.M)))
        if set(bits) - {0, 1} or sum(bits) != int(report['objective']):
            raise ValueError('inconsistent component response')
        chosen.update(v for v, bit in zip(names, bits, strict=True) if bit)
        bound += int(report['bound'])
        parts.append(dict(columns=len(names), rows=len(constraints), objective=sum(bits),
                          bound=int(report['bound']), status=report['status']))
    if any(row.isdisjoint(chosen) for row in original) or bound > len(chosen):
        raise ValueError('invalid reconstructed cover or bound')
    summary = dict(parts=parts, forced=len(forced), lower=bound, upper=len(chosen),
                   seconds=monotonic() - start)
    (folder / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    (folder / 'cover.json').write_text(json.dumps(sorted(chosen)) + '\n')
    print(summary)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('hint', type=Path)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--seconds', type=int, default=1800)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 1800:
        parser.error('seconds must be within 1..1800')
    solve(args.source, args.hint, args.folder, args.seconds)
