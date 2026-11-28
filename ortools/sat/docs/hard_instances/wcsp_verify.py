"""Re-evaluate a reduced WCSP solution against the input cost tables."""

import argparse
from pathlib import Path
import re


def values(data, name):
    array = re.search(rf"^{name}\s*=\s*\[([^\]]*)\];", data, re.M)
    if not array:
        raise ValueError(f"missing {name}")
    return (int(v[0]) for v in re.finditer(r"\d+", array[1]))


def evaluate(data, assignment):
    score = 0
    unaries = values(data, "costs1")
    for variable, count in zip(values(data, "func1x"), values(data, "num_tuples1"), strict=True):
        matches = []
        for _ in range(count):
            cost, value = next(unaries), next(unaries)
            if value == assignment[variable - 1]:
                matches.append(cost)
        cost, = matches
        score += cost

    pairs = values(data, "costs2")
    for first, second, count in zip(values(data, "func2x"), values(data, "func2y"),
                                    values(data, "num_tuples2"), strict=True):
        matches = []
        for _ in range(count):
            cost, a, b = next(pairs), next(pairs), next(pairs)
            if a == assignment[first - 1] and b == assignment[second - 1]:
                matches.append(cost)
        cost, = matches
        score += cost
    return score


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    parser.add_argument("mapping", type=Path)
    parser.add_argument("log", type=Path)
    args = parser.parse_args()
    data = args.data.read_text(encoding="ascii")
    domains = [list(map(int, line.split())) for line in args.mapping.read_text().splitlines()]
    log = args.log.read_text(encoding="utf-8")
    chosen = {int(i): int(v) for i, v in re.findall(r"^p(\d+) = (\d+);$", log, re.M)}
    if chosen.keys() != set(range(len(domains))):
        raise ValueError("solver output does not supply the full assignment")
    if any(not 1 <= chosen[i] <= len(domain) for i, domain in enumerate(domains)):
        raise ValueError("a reduced value is outside its domain")
    assignment = [domain[chosen[i] - 1] for i, domain in enumerate(domains)]
    expected = int(re.findall(r"^objective = (\d+);$", log, re.M)[-1])
    score = evaluate(data, assignment)
    top = int(re.search(r"^top\s*=\s*(\d+);", data, re.M)[1])
    if score != expected or score >= top:
        raise ValueError(f"original objective is {score}, solver reported {expected}")
    print(f"Verified original objective {score}")


if __name__ == "__main__":
    main()
