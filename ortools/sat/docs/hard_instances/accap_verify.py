"""Verify a FlatZinc solution using the original ACCAP constraints."""

import argparse
from itertools import combinations, permutations
import json
from pathlib import Path
import re


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('log', type=Path)
    parser.add_argument('--expect', type=int, required=True)
    parser.add_argument('--incumbent', type=Path, help='Write a verified MiniZinc warm start')
    args = parser.parse_args()

    data = json.loads(args.data.read_text())
    time = data['xCoor']
    duration = data['opDur']
    demand = data['cNum']
    matches = re.findall(
        r'^yCoor = array1d\(1\.\.\d+,\s*\[([\d,\s]+)\]\);$',
        args.log.read_text(), re.M,
    )
    if not matches:
        raise ValueError('expected a counter assignment in the FlatZinc log')
    counters = [int(value) for value in matches[-1].split(',')]
    flights = data['flights']
    counter_limit = sum(demand)
    if not len(counters) == len(time) == len(duration) == len(demand) == flights:
        raise ValueError('expected one value per flight')
    if any(not 1 <= counter <= counter_limit for counter in counters):
        raise ValueError('starting counter outside the original domain')
    high = [counter + width - 1 for counter, width in zip(counters, demand)]
    end = [start + length for start, length in zip(time, duration)]
    for i, j in combinations(range(flights), 2):
        if time[i] < end[j] and time[j] < end[i]:
            if counters[i] <= high[j] and counters[j] <= high[i]:
                raise ValueError(f'flights {i + 1} and {j + 1} overlap')
    highest = max(high)
    if highest > counter_limit:
        raise ValueError('highest counter outside the original domain')
    spans = [
        max([0] + [high[i - 1] - counters[j - 1] for i, j in permutations(group['set'], 2)])
        for group in data['FA']
    ]
    objective = highest + sum(spans)
    if objective != args.expect:
        raise ValueError(f'expected objective {args.expect}, recomputed {objective}')
    print(f'Highest counter {highest}, total airline spread {sum(spans)}, objective {objective}')
    if args.incumbent:
        args.incumbent.write_text(f'incumbent_y = {counters};\n', encoding='ascii')


if __name__ == '__main__':
    main()
