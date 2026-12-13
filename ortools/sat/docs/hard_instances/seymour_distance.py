"""Minimize new columns among covers below a given large-component cost."""
import argparse
import json
from pathlib import Path

from seymour_components import components
from seymour_reduce import load, reduce_cover, write_cover


def build(source, witness, output, limit, closure=None):
    _, rows = reduce_cover(load(source))
    names, large = components(rows)[-1]
    seed = set(json.loads(witness.read_text())).intersection(names)
    if any(row.isdisjoint(seed) for row in large) or not 0 <= limit < len(seed):
        raise ValueError('need a valid reference cover and a strict cost limit')
    write_cover(output, large, set())
    lines = output.read_text().splitlines()
    if not lines.pop().startswith('objective {'):
        raise ValueError('expected a final objective')
    if closure is not None:
        # Require the exact same variable order, seed hint and constraint prefix.
        write_cover(output, large, set(), seed)
        prefix = output.read_text()
        augmented = closure.read_text()
        if not augmented.startswith(prefix):
            raise ValueError('closure does not extend this large component')
        cuts = augmented[len(prefix):].splitlines()
        if not all(line.startswith('constraints { linear {') for line in cuts):
            raise ValueError('unexpected closure format')
        lines.extend(cuts)
    all_ids = list(range(len(names)))
    new = [i for i, v in enumerate(names) if v not in seed]
    lines.append(f'constraints {{ linear {{ vars: {all_ids} coeffs: {[1]*len(names)} domain: [0, {limit}] }} }}')
    lines.append(f'objective {{ vars: {new} coeffs: {[1]*len(new)} }}')
    output.write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'witness', 'output'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--limit', type=int, required=True)
    parser.add_argument('--closure', type=Path, help='verified cover.pbtxt from seymour_closure.py')
    args = parser.parse_args()
    build(args.source, args.witness, args.output, args.limit, args.closure)
