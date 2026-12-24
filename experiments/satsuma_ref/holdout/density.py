"""Post-screen stress test. Keep the entire public DSJC125 density series."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import json

import models
from models import HERE, RAW, COLOR, digest
from bench import run, fingerprint


def decode(path, dest):
    # DIMACS binary. These files count both orientations in the header.
    length, body = path.read_bytes().split(b"\n", 1)
    size = int(length)
    header, bits = body[:size].decode("ascii"), body[size:]
    n, records = map(int, next(s for s in header.splitlines() if s.startswith("p ")).split()[2:])
    edges = []
    offset = 0
    for i in range(n):
        width = i // 8 + 1
        for j in range(width * 8):
            if bits[offset + j // 8] & (128 >> (j % 8)):
                assert j < i
                edges.append((j + 1, i + 1))
        offset += width
    assert n == 125 and len(bits) == offset and len(edges) * 2 == records
    dest.write_text(f"p edge {n} {len(edges)}\n" + "".join(f"e {i} {j}\n" for i, j in edges))


def prepare(folder):
    entries = []
    for density in (1, 5, 9):
        name = f"DSJC125.{density}"
        raw = RAW / (name + ".col.b")
        decode(raw, folder / (name + ".col"))
        models.RAW = folder
        try:
            _, family, _, n, m, ub, cost, rows, extra, details = models.graph(name)
        finally:
            models.RAW = RAW
        path = folder / (name + ".bip")
        with path.open("w") as f:
            print(len(ub), len(rows), len(extra), file=f)
            print(*ub, file=f)
            print(*cost, file=f)
            for op, rhs, terms in rows + extra:
                print(op, rhs, len(terms), *(k for term in terms for k in term), file=f)
        # Exact LP optima: sum any edge or the global lower bound, then
        # verify the matching fractional solution x=1/m and y=bound/m.
        for value, all_cuts in [(2, False), (details["lb_value"], True)]:
            multiples = [value] * m + [1] * (n*m)
            assert value <= m
            for op, rhs, terms in rows + (extra if all_cuts else []):
                lhs = sum(multiples[i] * c for i, c in terms)
                assert dict(E=lhs == m*rhs, L=lhs <= m*rhs, G=lhs >= m*rhs)[op]
        entries.append(dict(name=name, family=family, n=n, columns=m, variables=len(ub),
                            main_rows=len(rows), cuts=len(extra), file=path.name, sha256=digest(path),
                            raw=raw.name, source=COLOR + raw.name, source_sha256=digest(raw), details=details))
    return entries


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--models", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    entries = prepare(args.models)
    arms = ["A", "F", "G", "FL", "GL"]
    meta = dict(entries=entries, sources=fingerprint(), driver=digest(Path(__file__)),
                runner=digest(args.build / "bin/holdout_runner"), arms=arms, dt=2, seeds=[1, 2, 3],
                workers=1, seconds=60, jobs=2)
    (args.out / "config.json").write_text(json.dumps(meta, indent=2) + "\n")

    def experiment(index):
        entry = entries[index]
        for s in meta["seeds"]:
            shift = (index + s - 1) % len(arms)
            for arm in arms[shift:] + arms[:shift]:
                r = run(args.build, args.models / entry["file"], entry, "density", s, arm, 2, 60)
                print(entry["name"], s, arm, r["fallback"], r["status"], r["bound"], flush=True)
                yield r

    def collect(i):
        return list(experiment(i))

    with ThreadPoolExecutor(2) as pool, (args.out / "results.jsonl").open("x") as f:
        for batch in pool.map(collect, range(3)):
            for r in batch:
                print(json.dumps(r, allow_nan=False), file=f, flush=True)


if __name__ == "__main__":
    main()
