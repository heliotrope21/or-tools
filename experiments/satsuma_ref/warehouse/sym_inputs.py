"""Paired facility controls with identical domains and one changed lookup.

Each seed defines two inputs. The second breaks all column ties in the
first job's delivery costs without changing the row extrema or total.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from random import Random

from prepare import HERE, ROOT, digest, encode

# Jobs, warehouses, warehouses per orbit in the symmetric member.
SHAPES = ((20, 8, 2), (25, 10, 2), (31, 12, 4), (34, 14, 2),
          (32, 16, 2), (36, 16, 4), (40, 16, 2), (44, 16, 4))


def make_pair(n, m, width, seed):
    rng = Random(seed)
    groups = m // width

    def expand(row):
        return [value for value in row for _ in range(width)]

    base = (n + m - 1) // m
    capacity = expand([base + rng.randrange(3) for _ in range(groups)])
    opening = expand([rng.randint(20, 110) for _ in range(groups)])
    costs = [expand([10 + 8 * j for j in range(groups)])]
    for _ in range(n - 1):
        row = [rng.randint(4, 85) for _ in range(groups)]
        if len(set(row)) == 1:
            row[-1] += 1
        costs.append(expand(row))

    # Job zero's witness remains on the unchanged minimum. Both instances
    # have the same checked upper bound, which is never passed as a hint.
    assignment = [i % m for i in range(1, n)]
    rng.shuffle(assignment)
    assignment.insert(0, 0)
    loads = [assignment.count(j) for j in range(m)]
    ub = sum(row[j] for row, j in zip(costs, assignment)) + sum(opening)
    common = dict(seed=seed, capacity=capacity, opening=opening,
                  assignment=assignment, loads=loads, ub_value=ub)

    middle = [i for i in range(-width // 2, width // 2 + 1) if i]
    delta = list(range(width)) + middle * (groups - 2) + list(range(1 - width, 1))
    changed = [c + d for c, d in zip(costs[0], delta)]
    if (len(set(changed)) != m or sum(delta) or min(changed) != min(costs[0])
            or max(changed) != max(costs[0])):
        raise ValueError("Invalid cost perturbation")
    return dict(common, costs=costs), dict(common, costs=[changed] + costs[1:])


def create(folder):
    folder.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve()
    source_sha = digest(source.read_bytes())
    result = []
    for pair, (n, m, width) in enumerate(SHAPES, 1):
        seed = 20321200 + pair
        siblings = make_pair(n, m, width, seed)
        for group, details in zip(("symmetric", "distinct"), siblings):
            name = f"wh-{group}-{seed}"
            keys = zip(details["capacity"], details["opening"], zip(*details["costs"]))
            counts = Counter(keys)
            expected = width if group == "symmetric" else 1
            if set(counts.values()) != {expected}:
                raise ValueError(f"Wrong orbit sizes for {name}")
            data, variables, constraints = encode("warehouse", "base", details)
            filename = name + ".fzn"
            (folder / filename).write_bytes(data)
            result.append(dict(name=name, family="warehouse", pair=pair, group=group,
                               variant="base", file=filename, sha256=digest(data),
                               bytes=len(data), n=n, columns=m, variables=variables,
                               main_rows=constraints, details=details, source="synthetic",
                               raw=str(source.relative_to(ROOT)), source_sha256=source_sha,
                               seed=seed, orbits=sorted(counts.values())))
    if len(result) != 16 or len({r["sha256"] for r in result}) != 16:
        raise ValueError("Incorrect or duplicate roster")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--models", type=Path, default=ROOT / "build/warehouse-sym")
    ap.add_argument("--manifest", type=Path, default=HERE / "sym_manifest.json")
    ap.add_argument("--write-manifest", action="store_true")
    args = ap.parse_args()
    entries = create(args.models)
    if args.write_manifest:
        with args.manifest.open("x") as stream:
            print(json.dumps(entries, indent=2), file=stream)
    elif entries != json.loads(args.manifest.read_text()):
        raise ValueError("Changed paired roster")
    print(len(entries), "verified models", digest(args.manifest.read_bytes()))
