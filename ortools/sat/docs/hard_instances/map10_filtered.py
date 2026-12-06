"""Prune map10 path supports using a verified score cutoff, then encode the surviving families."""

import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryFile

from map10_diagram import affordable_supports, write_diagram


def filter_families(costs, budget, rewards, families, target, executable):
    """Return each family's masks that can still belong to a target-reaching portfolio."""
    masks = sorted(set().union(*families.values()))
    if (not 1 <= len(costs) <= 192 or any(c <= 0 for c in costs)
            or not 0 <= budget < 2**31 or sum(costs) >= 2**31
            or not 0 <= target < 2**31 or sum(rewards.values()) >= 2**31
            or any(w < 0 for w in rewards.values()) or not rewards.keys() <= families.keys()
            or any(m < 0 or m.bit_length() > len(costs) for m in masks)):
        raise ValueError('supports or costs outside the native filter domain')
    index = {mask: i for i, mask in enumerate(masks)}
    with TemporaryFile('w+', encoding='ascii') as source:
        print(len(costs), budget, target, len(masks), len(rewards), file=source)
        print(*costs, file=source)
        for mask in masks:
            print(*(mask >> shift & (2**64 - 1) for shift in (0, 64, 128)), file=source)
        for node, weight in sorted(rewards.items()):
            options = families[node]
            print(weight, len(options), *(index[m] for m in options), file=source)
        source.seek(0)
        output = subprocess.run([executable], stdin=source, stdout=subprocess.PIPE, text=True, check=True)
    kept_ids = [int(line) for line in output.stdout.splitlines()]
    if (any(i < 0 or i >= len(masks) for i in kept_ids) or kept_ids != sorted(set(kept_ids))):
        raise ValueError('invalid support indices from the native filter')
    kept = {masks[i] for i in kept_ids}
    print(f'Retained {len(kept)} of {len(masks)} distinct supports at cutoff {target}', flush=True)
    return {node: tuple(m for m in options if m in kept) for node, options in families.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mps', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--filter', required=True, type=Path, help='compiled map10_filter.cc executable')
    parser.add_argument('--target', type=int, default=496)
    args = parser.parse_args()
    parcels, costs, budget, rewards, required, families = affordable_supports(args.mps)
    surviving = filter_families([costs[p] for p in parcels], budget, rewards, families,
                                args.target, args.filter.resolve())
    write_diagram(args.output, parcels, costs, budget, rewards, required, surviving, args.target)


if __name__ == '__main__':
    main()
