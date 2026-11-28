#!/usr/bin/env python3
"""Recover a native cumulative scheduling model from the csched008 MPS."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path


def read_mps(path):
    rows, rhs = {}, Counter()
    coefficients, bounds = defaultdict(Counter), defaultdict(dict)
    integers = set()
    in_integer_section = False
    section = None
    with path.open() as model:
        for line in model:
            words = line.split()
            if not words or words[0].startswith("*"):
                continue
            if line[0] not in " \t":
                section = words[0]
                if section == "ENDATA":
                    break
                if section not in ("NAME", "ROWS", "COLUMNS", "RHS", "BOUNDS"):
                    raise ValueError(f"Unsupported section {section}")
                continue
            if section == "ROWS":
                sense, row = words
                rows[row] = sense
            elif section == "BOUNDS":
                kind, _, variable, value = words
                if kind not in ("FX", "LO", "UP"):
                    raise ValueError(f"Unsupported bound {kind}")
                bounds[variable][kind] = int(value)
            elif section == "COLUMNS" and "'MARKER'" in words:
                in_integer_section = words[-1] == "'INTORG'"
            else:
                entries = list(zip(words[1::2], words[2::2]))
                if len(words) != 1 + 2 * len(entries):
                    raise ValueError(f"Invalid entry {line.strip()}")
                if section == "COLUMNS":
                    variable = words[0]
                    if in_integer_section:
                        integers.add(variable)
                    for row, value in entries:
                        coefficients[row][variable] += int(value)
                elif section == "RHS":
                    for row, value in entries:
                        rhs[row] += int(value)
    return rows, coefficients, rhs, bounds, integers


def extract_schedule(path):
    rows, actual, rhs, bounds, integers = read_mps(path)
    expected = {}

    def add_row(row, sense, value, terms):
        if rows.get(row) != sense or rhs[row] != value:
            raise ValueError(f"Unexpected sense or RHS in {row}")
        expected[row] = Counter(terms)

    periods = sorted(int(name[2:]) for name in bounds if name.startswith("z#"))
    horizon = len(periods) - 1
    if periods != list(range(horizon + 1)) or horizon <= 0:
        raise ValueError("Resource profile must cover consecutive periods")
    capacity = bounds["z#0"]["UP"]
    if capacity <= 0 or any(bounds[f"z#{t}"] != {"UP": capacity} for t in periods):
        raise ValueError("Resource profile must have a uniform capacity")
    add_row("makespan", "N", 0, {"mksp": 1})
    add_row("c00_1", "E", 0, {"z#0": 1})
    for t in periods[1:]:
        add_row(f"c01_{t}", "E", 0, {f"z#{t}": 1, f"z#{t-1}": -1})

    choices = defaultdict(list)
    for variable in integers:
        prefix, job, time = variable.split("#")
        if prefix != "x" or bounds[variable] != {"UP": 1}:
            raise ValueError(f"Unexpected integer start choice {variable}")
        choices[int(job)].append(int(time))
    if sorted(choices) != list(range(1, len(choices) + 1)) or not choices:
        raise ValueError("Job indices are not consecutive")
    if set(bounds) != integers | {f"z#{t}" for t in periods} | {
        f"s#{job}" for job in choices
    }:
        raise ValueError("Unexpected auxiliary variable bounds")

    durations, demands, starts = [], [], []
    for job in sorted(choices):
        start_times = sorted(choices[job])
        if start_times[0] <= 0:
            raise ValueError("Start choices must be within the resource profile")
        start_var = f"s#{job}"
        if bounds[start_var] != {"LO": start_times[0], "UP": start_times[-1]}:
            raise ValueError(f"Unexpected start bounds for job {job}")
        duration = rhs[f"c03_{job}"]
        if duration <= 0 or start_times[-1] + duration > horizon:
            raise ValueError(f"Unexpected duration for job {job}")
        demand = -actual[f"c01_{start_times[0]}"][f"x#{job}#{start_times[0]}"]
        if not 0 < demand <= capacity:
            raise ValueError(f"Unexpected demand for job {job}")

        options = {f"x#{job}#{t}": t for t in start_times}
        add_row(f"c02_{job}", "E", 0,
                {start_var: 1, **{x: -t for x, t in options.items()}})
        add_row(f"c03_{job}", "G", duration, {"mksp": 1, start_var: -1})
        add_row(f"c04_{job}", "E", 1, {x: 1 for x in options})
        for variable, t in options.items():
            expected[f"c01_{t}"][variable] = -demand
            expected[f"c01_{t+duration}"][variable] = demand
        durations.append(duration)
        demands.append(demand)
        starts.append(start_times)

    if rows.keys() != expected.keys() or actual.keys() != expected.keys():
        raise ValueError("The recovered schedule does not cover all original rows")
    if any(actual[row] != terms for row, terms in expected.items()):
        raise ValueError("The recovered schedule does not reproduce all coefficients")
    return horizon, capacity, durations, demands, starts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mps", type=Path)
    parser.add_argument("minizinc", type=Path)
    args = parser.parse_args()
    horizon, capacity, durations, demands, starts = extract_schedule(args.mps)
    allowed_starts = ", ".join("{" + ", ".join(map(str, ts)) + "}" for ts in starts)
    args.minizinc.write_text(
        'include "cumulative.mzn";\n'
        f"set of int: Tasks = 1..{len(starts)};\n"
        f"array[Tasks] of int: duration = {durations};\n"
        f"array[Tasks] of int: demand = {demands};\n"
        f"array[Tasks] of set of int: starts = [{allowed_starts}];\n"
        f"array[Tasks] of var 0..{horizon}: start;\n"
        f"var 0..{horizon}: makespan;\n"
        "constraint forall(i in Tasks)(start[i] in starts[i] /\\ "
        "makespan >= start[i] + duration[i]);\n"
        f"constraint cumulative(start, duration, demand, {capacity});\n"
        "solve minimize makespan;\n"
    )
    print(f"Checked the MPS reconstruction: {len(starts)} jobs, capacity {capacity}")


if __name__ == "__main__":
    main()
