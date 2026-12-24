"""Exploratory LP enhancement with a separate, integer-certified pricing arm."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import platform
import subprocess
import time

import packing
from bench import HERE, CASES, run, fingerprint
from models import digest, gap_cases


def knapsack(cap, weights, values):
    # Fresh vectors by item, independent of the C++ in-place DP.
    dp = [0] * (cap + 1)
    for w, a in zip(weights, values, strict=True):
        dp = [max(v, dp[c-w] + a) if c >= w else v for c, v in enumerate(dp)]
    return dp[-1]


def price_input(case):
    name, family, _, n, m, _, cost, rows, _, info = case
    if family == "packing":
        return [(info["capacity"], info["weights"], [])]
    return [(rows[n+j][1], [w for _, w in rows[n+j][2]], [-cost[i*m+j] for i in range(n)])
            for j in range(m)]


def certify(case, cert):
    name, family, _, n, m, _, cost, rows, _, info = case
    a, limits, scale = cert["prices"], cert["limits"], cert["scale"]
    assert len(a) == n and scale == 10000 and all(type(v) is int for v in a + limits)
    cuts = []
    if family == "packing":
        cap, w, _ = price_input(case)[0]
        k = knapsack(cap, w, a)
        assert k > 0 and limits == [k] and min(a) >= 0
        lower = (sum(a) + k - 1) // k
        if a != w or k != cap:
            for j in range(m):
                cuts.append(("L", 0, [(m+i*m+j, v) for i, v in enumerate(a) if v] + [(j, -k)]))
        cuts.append(("G", lower, [(j, 1) for j in range(m)]))
    else:
        assert len(limits) == m
        for j, (cap, w, profit) in enumerate(price_input(case)):
            v = [scale * p - t for p, t in zip(profit, a, strict=True)]
            assert limits[j] == knapsack(cap, w, v)
            # Dropping negative values remains valid: any subset still fits.
            terms = [(i*m+j, c) for i, c in enumerate(v) if c > 0]
            if terms:
                cuts.append(("L", limits[j], terms))
        lower = -((sum(a) + sum(limits)) // scale)
        cuts.append(("G", lower, [(i, c) for i, c in enumerate(cost) if c]))
    return lower, cuts


def cases():
    return [c for c in packing.cases() if c[1] == "packing"] + list(gap_cases())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    b = args.build.resolve()
    folder = args.models / "priced"
    folder.mkdir(exist_ok=True)
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(b / "lib")
    experiments = []
    for case in cases():
        name, family, _, n, m, ub, cost, rows, _, info = case
        entry = next(e for e in CASES if e["name"] == name)
        price_path = folder / (name + ".txt")
        with price_path.open("w") as f:
            print(n, m if family == "gap" else 0, file=f)
            for cap, weights, profit in price_input(case):
                print(cap, *weights, *profit, file=f)
        start = time.perf_counter()
        cmd = [b / "bin/holdout_price", price_path]
        cert = json.loads(subprocess.check_output(cmd, env=env, text=True, timeout=60))
        lower, extra = certify(case, cert)
        elapsed = time.perf_counter() - start
        path = folder / entry["file"]
        with path.open("w") as f:
            print(len(ub), len(rows), len(extra), file=f)
            print(*ub, file=f)
            print(*cost, file=f)
            for op, rhs, terms in rows + extra:
                print(op, rhs, len(terms), *(k for t in terms for k in t), file=f)
        experiments.append(dict(entry, sha256=digest(path), cuts=len(extra), cert=cert,
                                price_bound=lower, price_wall_s=elapsed))
        print(name, cert["rounds"], lower, round(elapsed, 4), flush=True)
    metadata = dict(entries=experiments, driver=digest(Path(__file__)), sources=fingerprint(),
                    price_cc=digest(HERE/"price.cc"), price_binary=digest(b/"bin/holdout_price"),
                    runner=digest(b/"bin/holdout_runner"), dt=2, seeds=[1, 2, 3], seconds=60, jobs=3)
    (out / "config.json").write_text(json.dumps(metadata, indent=2) + "\n")

    def solve(e):
        path = folder / e["file"]
        lp = run(b, path, e, "pricing", 0, "LP", 0, 0)
        # Same solver switch as L, but the extra rows are exclusively the
        # independently priced family and its certified global bound.
        runs = [dict(run(b, path, e, "pricing", s, "L", 2, 60), arm="P")
                for s in metadata["seeds"]]
        print(e["name"], lp["base_lp"], lp["strong_lp"], flush=True)
        return [lp] + runs

    with ThreadPoolExecutor(3) as pool, (out / "results.jsonl").open("x") as f:
        for group in pool.map(solve, experiments):
            for r in group:
                print(json.dumps(r, allow_nan=False), file=f, flush=True)


if __name__ == "__main__":
    main()
