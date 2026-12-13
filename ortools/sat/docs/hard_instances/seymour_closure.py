"""Iterate lifted-cover and odd-walk separation on Seymour's large component."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic

from seymour_components import components
from seymour_cycles import separate as odd_walks
from seymour_rank import SCALE, cover_cost, separate as lifted_covers
from seymour_reduce import load, reduce_cover, write_cover


def linear(terms, rhs, scale):
    ids, weights = zip(*terms)
    return (f'constraints {{ linear {{ vars: {list(ids)} coeffs: {list(weights)} '
            f'domain: [{rhs * scale}, {sum(weights) * scale}] }} }}\n')


def run(source, witness, folder, rounds, replay=None):
    start = monotonic()
    folder.mkdir(parents=True, exist_ok=False)
    _, rows = reduce_cover(load(source))
    names, large = components(rows)[-1]
    ids = {v: i for i, v in enumerate(names)}
    indexed = [frozenset(ids[v] for v in row) for row in large]
    seed = set(json.loads(witness.read_text())).intersection(names)
    final = folder / 'cover.pbtxt'
    write_cover(final, large, set(), seed)
    vector = [int(v in seed) for v in names]
    guide = ''.join(f'variables {{ name: "{v}" domain: [0, {SCALE}] }}\n' for v in names)
    guide += ''.join(linear([(i, 1) for i in sorted(row)], 1, SCALE) for row in indexed)
    guide += f'objective {{ vars: {list(range(len(names)))} coeffs: {[1]*len(names)} }}\n'
    cuts = set()
    history = []
    vectors = json.loads(replay.read_text()) if replay else []
    if replay and len(vectors) < rounds:
        raise ValueError('not enough guide vectors')
    for step in range(rounds):
        if replay:
            x = vectors[step]
        else:
            model = folder / f'guide{step}.pbtxt'
            trial = folder / f'guide{step}'
            model.write_text(guide + ''.join(linear(t, k, SCALE) for t, k in sorted(cuts)))
            subprocess.run([sys.executable, str(Path(__file__).with_name('run_experiment.py')),
                            str(model), str(trial), '--workers', '4', '--seconds', '17',
                            '--parameters', 'num_full_subsolvers:2 subsolvers:"max_lp" subsolvers:"reduced_costs"'],
                           check=True, stdout=subprocess.DEVNULL)
            report = json.loads((trial / 'result.json').read_text())
            if report['status'] not in ('OPTIMAL', 'FEASIBLE'):
                raise ValueError('no fractional guide')
            raw = (trial / 'response.txt').read_text()
            x = list(map(int, re.findall(r'^solution: (-?\d+)$', raw, re.M)))
        if len(x) != len(names) or any(type(v) is not int or not 0 <= v <= SCALE for v in x):
            raise ValueError('invalid guide')
        if any(sum(x[v] * w for v, w in terms) < k * SCALE for terms, k in cuts):
            raise ValueError('guide violates earlier cuts')
        lifted = lifted_covers(indexed, x)
        for (terms, k), group in lifted.items():
            weights = dict.fromkeys(frozenset().union(*group), 0)
            weights.update(terms)
            if cover_cost(group, weights) != k:
                raise ValueError('invalid lift')
        odd = odd_walks([sorted(row) for row in indexed], x, SCALE)
        new = set(lifted).union(odd) - cuts
        for terms, k in new:
            if (sum(vector[v] * w for v, w in terms) < k or
                    sum(x[v] * w for v, w in terms) >= k * SCALE):
                raise ValueError('cut verification failed')
        cuts.update(new)
        with final.open('a') as out:
            for terms, k in sorted(new):
                out.write(linear(terms, k, 1))
        history.append(dict(step=step, guide=sum(x)/SCALE, lifted=len(lifted),
                            odd=len(odd), new=len(new), total=len(cuts),
                            seconds=round(monotonic()-start, 3)))
        print(history[-1], flush=True)
        (folder / 'history.json').write_text(json.dumps(history, indent=2) + '\n')
        if not new:
            break


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'witness', 'folder'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--rounds', type=int, choices=range(1, 21), default=6)
    parser.add_argument('--replay', type=Path, help='regenerate cuts from saved guide vectors')
    args = parser.parse_args()
    run(args.source, args.witness, args.folder, args.rounds, args.replay)
