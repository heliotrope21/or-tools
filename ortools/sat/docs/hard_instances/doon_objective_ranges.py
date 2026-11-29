"""Generate a partition of the integer improvement range from a CP-SAT result."""

import argparse
import json
from pathlib import Path
import re


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', type=Path, help='The optimized FlatZinc model')
    parser.add_argument('result', type=Path, help='Its run_experiment.py result.json')
    parser.add_argument('output', type=Path)
    parser.add_argument('--parts', type=int, required=True)
    args = parser.parse_args()
    result = json.loads(args.result.read_text())
    if Path(result['instance']).resolve() != args.model.resolve() or result['status'] != 'FEASIBLE':
        parser.error('expected a feasible CP-SAT result for the input model')
    lower = int(result['bound'])
    incumbent = int(result['objective'])
    if not 1 <= args.parts <= incumbent - lower:
        parser.error('the number of parts must fit the integer improvement range')

    model = args.model.read_text()
    if re.search(r'^solve .*\bminimize objective;\s*$', model, re.M) is None:
        parser.error('the input must minimize the named integer objective')
    bounds = list(re.finditer(r'^var (-?\d+)\.\.(-?\d+)(?=: objective\b)', model, re.M))
    if len(bounds) != 1:
        parser.error('expected one objective variable declaration')
    bound, = bounds
    if not int(bound[1]) <= lower < incumbent <= int(bound[2]):
        parser.error('the proof interval must fit the declared objective domain')

    args.output.mkdir(parents=True, exist_ok=True)
    width = incumbent - lower
    for i in range(args.parts):
        start = lower + i * width // args.parts
        end = lower + (i + 1) * width // args.parts - 1
        path = args.output / f'doon_{start}_{end}.fzn'
        path.write_text(model[:bound.start()] + f'var {start}..{end}' + model[bound.end():])
        print(path)


if __name__ == '__main__':
    main()
