"""Validate a finished square41 enumeration and prepare its CP-SAT input."""

import argparse
from collections import Counter
from pathlib import Path
import re


def write_certificate(log, output):
    n = 41
    max_side = 37
    completed = [int(x) for x in re.findall(r"^first corner (\d+) complete, nodes \d+$", log, re.M)]
    bound = re.search(r"^certified lower bound (\d+)$", log, re.M)
    solutions = re.findall(r"^solution (\d+) after \d+ nodes(.*)$", log, re.M)
    if completed != list(range(n // 2, 0, -1)) or not bound or not solutions:
        raise ValueError("the enumeration did not finish with a placement")
    count, placement = solutions[-1]
    count = int(count)
    tiles = [tuple(map(int, t)) for t in re.findall(r"\((\d+),(\d+),(\d+)\)", placement)]
    if count != len(tiles) or count != int(bound[1]) or not 1 <= count <= 18:
        raise ValueError("the final placement and certified lower bound differ")
    coverage = Counter()
    for x, y, side in tiles:
        if not 1 <= side <= max_side or not 0 <= x <= n - side or not 0 <= y <= n - side:
            raise ValueError("a tile exceeds the MPS bounds")
        coverage.update((r, c) for r in range(x, x + side) for c in range(y, y + side))
    if len(coverage) != n * n or set(coverage.values()) != {1}:
        raise ValueError("the tiles do not cover each cell exactly once")
    if any(all(side % divisor == 0 for _, _, side in tiles) for divisor in range(2, max_side + 1)):
        raise ValueError("the placement violates an MPS common-divisor constraint")

    tiles.sort(key=lambda t: (-t[2], t[0], t[1]))
    x, _, side = tiles[0]
    if 2 * x + side > n:
        tiles = [(n - x - side, y, side) for x, y, side in tiles]
        tiles.sort(key=lambda t: (-t[2], t[0], t[1]))
    tiles += [(0, 0, 0)] * (18 - count)
    with output.open("w", encoding="ascii") as out:
        print(f"certified_lower = {count};", file=out)
        for name, values in zip(("hint_x", "hint_y", "hint_length"), zip(*tiles)):
            print(f"{name} = {list(values)};", file=out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("dzn", type=Path)
    args = parser.parse_args()
    write_certificate(args.log.read_text(encoding="utf-8"), args.dzn)


if __name__ == "__main__":
    main()
