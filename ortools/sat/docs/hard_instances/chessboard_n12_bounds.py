"""Derive the row and column cuts used by the chessboard_n12_1 experiment."""

import argparse
import itertools
import json
import math
from pathlib import Path
import re
import subprocess


def attack_knight(first, second):
    return abs(first[0] - second[0]) * abs(first[1] - second[1]) == 2


def attack_bishop(first, second):
    return first != second and abs(first[0] - second[0]) == abs(first[1] - second[1])


def no_rook_matching(row_mask, col_mask, n):
    rows = {i for i in range(n) if row_mask & (1 << i)}
    cols = {i for i in range(n) if col_mask & (1 << i)}
    free = set(itertools.product(rows, cols))
    bishops = {a for a in free if not any(attack_bishop(a, b) for b in free)}
    if len(bishops) != 10:
        raise ValueError("the fully occupied subboard does not force all ten bishops")
    knights = free - bishops
    forced_columns = set()
    for row in set(range(n)) - rows:
        allowed_columns = {
            col for col in set(range(n)) - cols
            if not any(attack_knight(k, (row, col)) for k in knights)
            and not any(attack_bishop(b, (row, col)) for b in bishops)
        }
        if not allowed_columns:
            return True
        if len(allowed_columns) == 1:
            column, = allowed_columns
            if column in forced_columns:
                return True
            forced_columns.add(column)
    return False


def derive_counts(data, incumbent):
    n = data["n"]
    candidates = {}
    for k, b, r, q in itertools.product(*(range(x + 1) for x in data["limit"][:4])):
        empty = n * n - k - b - r - q
        score = sum(p * v for p, v in zip((k, b, r, q, empty), data["value"]))
        diagonal_bound = math.isqrt(k + r - 1) + 1 if k + r else 0
        if (score > incumbent and r + q <= n and k + b <= (n - r - q)**2
                and b + q + diagonal_bound <= 2 * n - 1):
            candidates.setdefault((k, r, q), []).append((b, score))
    expected = {(15, 7, 0): [(9, 358), (10, 359)],
                (15, 6, 0): [(16, 358), (17, 359), (18, 360)]}
    if n != 12 or candidates != expected:
        raise ValueError(f"unexpected improved piece counts: {candidates}")


def reverse(mask, n):
    return int(f"{mask:0{n}b}"[::-1], 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="chessboard_n12_1.json")
    parser.add_argument("enumerator", type=Path, help="Compiled chessboard_n12_subboards")
    parser.add_argument("output", type=Path, help="Output MiniZinc .dzn")
    args = parser.parse_args()

    data = json.loads(args.data.read_text(encoding="utf-8"))
    derive_counts(data, 357)
    result = subprocess.run([args.enumerator.resolve()], text=True, check=True, capture_output=True)
    print(result.stdout, end="")
    masks = {(5, 9): set(), (5, 10): set(), (6, 16): set()}
    completed = {}
    for line in result.stdout.splitlines():
        if line.startswith("candidate "):
            side, bishop_count, row, col = map(int, line.split()[1:])
            masks[side, bishop_count].add((row, col))
        else:
            row = re.fullmatch(r"(\d+) knight=15 bishop=(\d+) .* admissible=(\d+)", line)
            if row:
                side, bishop_count, count = map(int, row.groups())
                completed[side, bishop_count] = count
    if completed != {key: len(value) for key, value in masks.items()}:
        raise ValueError("the subboard enumeration did not finish")
    if masks[6, 16] or not all(no_rook_matching(r, c, data["n"]) for r, c in masks[5, 10]):
        raise ValueError("the enumerated subboards do not prove the ceiling of 358")

    free_masks = set()
    for row, col in masks[5, 9]:
        for r in (row, reverse(row, data["n"])):
            for c in (col, reverse(col, data["n"])):
                free_masks.update(((r, c), (c, r)))
    table = " | ".join(f"{r},{c}" for r, c in sorted(free_masks))
    args.output.write_text(f"free_masks = [|{table}|];\n", encoding="utf-8")


if __name__ == "__main__":
    main()
