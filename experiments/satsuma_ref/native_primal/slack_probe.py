"""Offline question only: can a clique one smaller than the palette close the gap?

Read original BIP rows. Do not use either the reference coloring or the tight
companion's results to choose the clique or the candidate. No CP-SAT timing or
success is credited for this post-hoc check.
"""
import argparse
from itertools import combinations
from pathlib import Path

from audit import blind_witnesses, replay_order
from run_trial import BLIND, HERE, ROOT, digest, path_for
from report import csv_out


def candidate(path):
    with path.open() as f:
        size, _, cuts = map(int, next(f).split())
        assert cuts == 0 and list(map(int, next(f).split())) == [1] * size
        obj = list(map(int, next(f).split()))
        m = sum(obj)
        n = size // m - 1
        assert obj == [1] * m + [0] * (n * m)
        for i in range(n):
            assert next(f).startswith(f"E 1 {m} ")
        edges = set()
        for line in f:
            a = line.split()
            if a[2] == "2":  # Activation for an isolated row.
                continue
            assert a[:3] == ["L", "0", "3"]
            u, v = int(a[3]) // m - 1, int(a[5]) // m - 1
            assert 0 <= u < v < n and (u, v) not in edges
            for j in range(m):
                row = next(f) if j else line
                assert row.strip() == f"L 0 3 {(u+1)*m+j} 1 {(v+1)*m+j} 1 {j} -1"
            edges.add((u, v))
    k = m - 1
    reason, seed, chosen = replay_order(n, k, edges, False)
    if not chosen:
        return reason, seed, None
    # At most y[j] members of the same clique can use j. Therefore every
    # solution has sum(y) >= k, independently of which column is left off.
    assert len(seed) == k and all(edge in edges for edge in combinations(seed, 2))
    assert set(chosen.values()) == set(range(k))
    indices = list(range(k)) + [(i + 1) * m + chosen[i] for i in range(n)]
    return reason, seed, dict(arm="offline", checked=True, early=False, sense="min",
                              status="OFFLINE", objective=k, bound=k, vars=size,
                              witness=" ".join(f"{j}=1" for j in indices))


def probe(out, inputs):
    result = []
    for e in BLIND:
        if e["variant"] != "plus1":
            continue
        path = path_for("blind", e, inputs)
        assert digest(path) == e["sha256"]
        reason, seed, row = candidate(path)
        if row is not None:
            row["cts"] = e["main_rows"]
            blind_witnesses(e, [row], path)
        result.append(dict(name=e["name"], group=e["group"], columns=e["columns"],
                           reason=reason, objective=row and row["objective"],
                           clique=" ".join(str(i + 1) for i in seed),
                           witness=row and row["witness"]))
    assert len(result) == 51
    csv_out(out / "offline.csv", result)
    print(len(result), "spare-column inputs,", sum(bool(r["witness"]) for r in result),
          "independently certified offline")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    args = ap.parse_args()
    probe(args.out, args.inputs.resolve())
