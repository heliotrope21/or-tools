"""Tiny assignment oracle for multiple forbidden cells and missing augmenting paths."""
import argparse
from collections import Counter
from itertools import product
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from run_expand import ROOT, digest, measure
from report import parse_model, validate_witness


def trial(rng, k, path):
    n, m = rng.randint(3, 6), rng.randint(2, 5)
    weights = [[rng.randint(1, 4) if k % 3 == 2 else 1 for _ in range(m)] for _ in range(n)]
    capacity = [1 if k % 3 == 0 else rng.randint(2, 7) for _ in range(m)]
    costs = [rng.randint(-10, 10) for _ in range(n * m)]
    banned = {v for v in range(n * m) if rng.randrange(5) == 0}
    banned.add(min(range(m), key=costs.__getitem__))
    if k % 11 == 0:
        banned.update(range(m))
    possible = []
    for x in product(range(m), repeat=n):
        if any(i * m + j in banned for i, j in enumerate(x)):
            continue
        if all(sum(weights[i][j] for i, a in enumerate(x) if a == j) <= capacity[j]
               for j in range(m)):
            possible.append(sum(costs[i * m + j] for i, j in enumerate(x)))
    with path.open("w") as stream:
        print(n*m, n + m + len(banned), 0, file=stream)
        print(*([1] * (n*m)), file=stream)
        print(*costs, file=stream)
        for i in range(n):
            print("E", 1, m, *(t for j in range(m) for t in (i*m+j, 1)), file=stream)
        for j in range(m):
            print("L", capacity[j], n, *(t for i in range(n) for t in (i*m+j, weights[i][j])),
                  file=stream)
        for v in sorted(banned):
            print("L", 0, 1, v, 1, file=stream)
    return min(possible, default=None)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    rng, stats, build = Random(20311025), Counter(), parser.parse_args().build.resolve()
    with TemporaryDirectory() as tmp:
        for k in range(60):
            path = Path(tmp) / f"edges-{k}.bip"
            best = trial(rng, k, path)
            e = dict(name=path.stem, file=path.name, sha256=digest(path), family="gap")
            for a in "EY":
                r = measure.solve(build, path, e, "edges", 1, a, 2)
                assert r["status"] == ("INFEASIBLE" if best is None else "OPTIMAL")
                assert r["objective"] == r["bound"] == best
                if r["checked"]:
                    validate_witness(parse_model(path), r)
                    assert r["pa_bound"] <= best
                stats[a, r["status"]] += 1
    print("PASS 60 exhaustive models and 120 solves", stats)
