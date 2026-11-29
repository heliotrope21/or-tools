"""Generate a partition of the integer improvement range from a CP-SAT result."""

import argparse
import json
from pathlib import Path
import re


OBJECTIVE_DOMAIN = re.compile(r'^var (-?\d+)\.\.(-?\d+)(?=: objective\b)', re.M)


def with_domain(model, domain, lower, upper):
    return model[:domain.start()] + f'var {lower}..{upper}' + model[domain.end():]


def verified_lower_bound(model, domain, lower, incumbent, results):
    intervals = []
    for path in results:
        result = json.loads(path.read_text())
        branch = Path(result['instance']).read_text()
        declaration = OBJECTIVE_DOMAIN.search(branch)
        if declaration is None:
            raise ValueError(f'expected an objective domain in {result["instance"]}')
        low, high = map(int, declaration.groups())
        if branch != with_domain(model, domain, low, high) or result['returncode'] != 0:
            raise ValueError(f'expected a completed solve of an objective-range model in {path}')
        if result['status'] == 'INFEASIBLE':
            bound = high + 1
        elif result['status'] in ('UNKNOWN', 'FEASIBLE', 'OPTIMAL'):
            bound = low if result['bound'] is None else int(result['bound'])
            if not low <= bound <= high:
                raise ValueError(f'bound outside its declared interval in {path}')
        else:
            raise ValueError(f'unsuitable solve status in {path}')
        intervals.append((low, high, bound))

    cursor = lower
    remaining = [incumbent]
    for low, high, bound in sorted(intervals):
        if low != cursor or not low <= high < incumbent:
            raise ValueError('the results must form a partition of the full improvement interval')
        if bound <= high:
            remaining.append(bound)
        cursor = high + 1
    if cursor != incumbent:
        raise ValueError('the branch results do not cover all possible improvements')
    return min(remaining)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model', type=Path, help='The optimized FlatZinc model')
    parser.add_argument('result', type=Path, help='Its run_experiment.py result.json')
    parser.add_argument('output', type=Path)
    parser.add_argument('--parts', type=int, required=True)
    parser.add_argument('--branch-results', type=Path, nargs='+', help='Prior CP-SAT results for a full partition')
    parser.add_argument('--include-incumbent', action='store_true', help='Keep the incumbent in the new domain')
    args = parser.parse_args()
    result = json.loads(args.result.read_text())
    if Path(result['instance']).resolve() != args.model.resolve() or result['status'] != 'FEASIBLE':
        parser.error('expected a feasible CP-SAT result for the input model')
    lower = int(result['bound'])
    incumbent = int(result['objective'])
    model = args.model.read_text()
    if re.search(r'^solve .*\bminimize objective;\s*$', model, re.M) is None:
        parser.error('the input must minimize the named integer objective')
    bounds = list(OBJECTIVE_DOMAIN.finditer(model))
    if len(bounds) != 1:
        parser.error('expected one objective variable declaration')
    bound, = bounds
    if not int(bound[1]) <= lower < incumbent <= int(bound[2]):
        parser.error('the proof interval must fit the declared objective domain')
    if args.branch_results:
        lower = verified_lower_bound(model, bound, lower, incumbent, args.branch_results)
    width = incumbent - lower + int(args.include_incumbent)
    if not 1 <= args.parts <= width:
        parser.error('the number of parts must fit the new integer objective range')

    args.output.mkdir(parents=True, exist_ok=True)
    for i in range(args.parts):
        start = lower + i * width // args.parts
        end = lower + (i + 1) * width // args.parts - 1
        path = args.output / f'doon_{start}_{end}.fzn'
        path.write_text(with_domain(model, bound, start, end))
        print(path)


if __name__ == '__main__':
    main()
