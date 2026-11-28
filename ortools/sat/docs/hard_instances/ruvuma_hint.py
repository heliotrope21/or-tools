#!/usr/bin/env python3
"""Construct and check a complete hint for the Ruvuma set-partitioning model."""

import argparse
from collections import Counter
from itertools import product
from pathlib import Path


def make_hint(mps_path):
    """Return a feasible assignment after checking every row and bound."""
    rows = set()
    columns = {}
    rhs = {}
    binary = set()
    fixed = {}
    objective = None
    section = None
    with mps_path.open() as mps:
        for line in mps:
            words = line.split()
            if not words or words[0].startswith("*"):
                continue
            if line[0] not in " \t":
                section = words[0]
                if section == "ENDATA":
                    break
                if section not in ("NAME", "ROWS", "COLUMNS", "RHS", "BOUNDS"):
                    raise ValueError(f"Unsupported MPS section {section}")
                continue
            if section == "ROWS":
                sense, name = words
                if sense == "E":
                    rows.add(name)
                elif sense == "N" and objective is None:
                    objective = name
                else:
                    raise ValueError(f"Unexpected row {line.strip()}")
            elif section in ("COLUMNS", "RHS"):
                pairs = list(zip(words[1::2], words[2::2]))
                if len(words) != 1 + 2 * len(pairs):
                    raise ValueError(f"Invalid MPS entry {line.strip()}")
                if section == "RHS":
                    for row, value in pairs:
                        if row in rhs:
                            raise ValueError(f"Duplicate RHS for {row}")
                        rhs[row] = int(value)
                elif "'MARKER'" not in words:
                    col = columns.setdefault(words[0], Counter())
                    for row, coefficient in pairs:
                        col[row] += int(coefficient)
            elif section == "BOUNDS":
                kind, _, name, *values = words
                if kind == "BV" and not values:
                    binary.add(name)
                elif kind == "FX" and len(values) == 1:
                    fixed[name] = int(values[0])
                else:
                    raise ValueError(f"Unexpected bound {line.strip()}")

    proposed = dict(fixed)
    coordinates = set()
    for name in binary:
        tag, layer, row, col, digit = name.split("_")
        values = tuple(int(value) - 1 for value in (layer, row, col, digit))
        if tag != "Choice" or values in coordinates or name in fixed:
            raise ValueError(f"Unexpected binary column {name}")
        coordinates.add(values)
        layer, row, col, digit = values
        proposed[name] = int((3 * row + row // 3 + col + layer) % 9 == digit)
    if coordinates != set(product(range(9), repeat=4)):
        raise ValueError("The binary variables do not form the expected grid")
    if set(proposed) != set(columns) or rows != set(rhs):
        raise ValueError("The assignment does not cover all columns and rows")

    if objective is None:
        raise ValueError("Expected one objective row")
    activity = Counter()
    objective_value = 0
    for name, terms in columns.items():
        for row, coefficient in terms.items():
            if row == objective:
                if coefficient != 0 and name not in fixed:
                    raise ValueError("Expected a constant objective")
                objective_value += coefficient * proposed[name]
            elif row in rows:
                activity[row] += coefficient * proposed[name]
            else:
                raise ValueError(f"Unknown row {row}")
    if any(activity[row] != rhs[row] for row in rows):
        raise ValueError("The constructed assignment violates a row")
    return proposed, objective_value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mps", type=Path)
    parser.add_argument("hint", type=Path)
    args = parser.parse_args()
    assignment, objective = make_hint(args.mps)
    contents = [f"=obj= {objective}"]
    contents.extend(f"{name} {value}" for name, value in sorted(assignment.items()))
    args.hint.write_text("\n".join(contents) + "\n")
    print(f"Verified {len(assignment)} variable values against the original MPS")


if __name__ == "__main__":
    main()
