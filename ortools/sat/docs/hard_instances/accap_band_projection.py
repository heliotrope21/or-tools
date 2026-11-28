"""Project fixed-width airline packing onto pairwise band offsets."""

import argparse
from collections import deque
from itertools import combinations
import json
from pathlib import Path


class Packing:
    def __init__(self, flights, starts, ends, demand):
        self.demand = [demand[f] for f in flights]
        self.neighbors = [
            [j for j, g in enumerate(flights)
             if i != j and starts[f] < ends[g] and starts[g] < ends[f]]
            for i, f in enumerate(flights)
        ]

    def can_pack(self, starts, node_limit=400):
        """Return True, False, or None if the search reaches its node limit."""
        calls = 0

        def search(domains):
            nonlocal calls
            calls += 1
            if calls > node_limit:
                return None
            active = [(len(positions), -len(self.neighbors[f]), f)
                      for f, positions in enumerate(domains) if len(positions) > 1]
            if not active:
                return True
            _, _, f = min(active)
            for pos in domains[f]:
                narrowed = domains[:]
                narrowed[f] = (pos,)
                answer = propagate(narrowed, [f])
                if answer is not False:
                    return answer
            return False

        def propagate(domains, fixed):
            pending = deque(fixed)
            while pending:
                f = pending.popleft()
                pos = domains[f][0]
                stop = pos + self.demand[f]
                for g in self.neighbors[f]:
                    before = domains[g]
                    available = tuple(s for s in before if stop <= s or s + self.demand[g] <= pos)
                    if not available:
                        return False
                    if len(available) == 1 < len(before):
                        pending.append(g)
                    domains[g] = available
            return search(domains)

        return propagate(starts[:], [f for f, positions in enumerate(starts) if len(positions) == 1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    data = json.loads(args.input.read_text())
    starts = data['xCoor']
    ends = [s + d for s, d in zip(starts, data['opDur'], strict=True)]
    demand = data['cNum']
    groups = [[f - 1 for f in g['set']] for g in data['FA']]
    if (
        len(demand) != len(starts)
        or any(h <= 0 for h in demand)
        or any(begin >= end for begin, end in zip(starts, ends))
        or any(not group for group in groups)
        or sorted(f for group in groups for f in group) != list(range(len(starts)))
    ):
        raise ValueError('expected positive flight durations and demands and a partition by airline')
    widths = []
    local = {}
    for group in groups:
        peak = max(sum(demand[f] for f in group if starts[f] <= t < ends[f])
                   for t in {starts[f] for f in group})
        pair_width = max([(demand[f] + demand[g] + 1) // 2
                          for f, g in combinations(group, 2)] + [1])
        width = max(peak, pair_width)
        widths.append(width)
        domains = [tuple(range(width + 1 - demand[f])) for f in group]
        if any(not positions for positions in domains):
            raise ValueError('a flight cannot fit in its airline band')
        packing = Packing(group, starts, ends, demand)
        for i, f in enumerate(group):
            allowed = []
            for pos in domains[i]:
                fixed = domains[:]
                fixed[i] = (pos,)
                if packing.can_pack(fixed) is not False:
                    allowed.append(pos)
            if not allowed:
                raise ValueError('an airline cannot fit in its minimum band')
            local[f] = tuple(allowed)

    forbidden = []
    inconclusive = 0
    for a, b in combinations(range(len(groups)), 2):
        first, second = groups[a], groups[b]
        group = first + second
        packing = Packing(group, starts, ends, demand)
        if all(j < len(first) for i in range(len(first)) for j in packing.neighbors[i]):
            continue
        for shift in range(1 - widths[b], widths[a]):
            domains = [local[f] for f in first] + [tuple(s + shift for s in local[g]) for g in second]
            feasible = packing.can_pack(domains)
            if feasible is False:
                forbidden.append((a + 1, b + 1, shift))
            elif feasible is None:
                inconclusive += 1

    offsets = ', '.join('{' + ','.join(map(str, local[i])) + '}' for i in range(len(starts)))
    shifts = ', '.join(f'{a}, {b}, {shift}' for a, b, shift in forbidden)
    args.output.write_text(
        f'local_offset_supports = [{offsets}];\n'
        f'forbidden_band_shifts = array2d(1..{len(forbidden)}, 1..3, [{shifts}]);\n',
        encoding='ascii',
    )
    print('offsets:', sum(map(len, local.values())), 'forbidden shifts:', len(forbidden),
          'inconclusive:', inconclusive)


if __name__ == '__main__':
    main()
