"""Separate constructed stress checks for exhaustion and interrupted verification."""
import argparse
from itertools import combinations
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory

from run_retry import HERE, ROOT, digest, measure
from native_report import check_model
from replay_retry import replay_retry
from report import parse_model, validate_witness


def graph(path, copies):
    # Each attached triangle forces a one-vertex repair with the first order.
    write_base = runpy.run_path(str(HERE.parent / "forced_bound/prepare.py"))["write_base"]
    edges = list(combinations(range(3), 2))
    n = 3 + 3 * copies
    for j in range(3, n, 3):
        edges += list(combinations(range(j, j + 3), 2))
        edges += [(1, j + 1), (1, j + 2), (2, j)]
    adj = [set() for _ in range(n)]
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    size, rows = write_base(path, adj, sorted(edges), 5)
    return dict(name=path.stem, family="color", file=path.name, sha256=digest(path),
                n=n, columns=5, variables=size, main_rows=rows, details={"edges": len(edges)})


def test(b, folder):
    for copies in (1, 4, 5, 20):
        path = folder / f"repair-{copies}.bip"
        e = graph(path, copies)
        rows = {}
        for arm in "AQDRM":
            r = measure.solve(b, path, e, "edge", 1, arm, 2)
            rows[arm] = r
            if arm != "A":
                expected = replay_retry(e, path, "QDRM".index(arm))
                for key in ("early", "tries", "repairs", "winner"):
                    assert r[key] == expected[key]
            if r["checked"]:
                validate_witness(parse_model(path), r)
            assert r["status"] == "OPTIMAL" and r["bound"] == r["objective"] == 3
        check_model(e["name"], list(rows.values()))
        assert rows["R"]["repairs"] == min(copies, 4)
        assert rows["R"]["early"] == (copies <= 4)
        assert rows["M"]["winner"] == (1 if copies <= 4 else 2)
        # Derive thresholds from the successful, zero-search run so we can
        # interrupt between the original attempt and the first retry check.
        before = rows["M"]["dtime"] - rows["M"]["primal_dt"]
        for label, dt in [("before", rows["Q"]["primal_dt"] / 2),
                          ("during", rows["Q"]["primal_dt"] + rows["R"]["retry_dt"] / 2)]:
            dt += before
            r = measure.solve(b, path, e, "edge", 1, "M", dt)
            assert not r["checked"] and r["status"] == "UNKNOWN"
            assert not r["early"] and not r["winner"] and r["tries"] == int(label == "during")
            print(f"{copies} triangles, {label} retry, dt={dt:.9g}, actual={r['dtime']:.9g}, "
                  f"tries={r['tries']}, repairs={r['repairs']}, no submission")
            check_model(e["name"], [rows["A"], r])


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    with TemporaryDirectory() as tmp:
        test(ap.parse_args().build.resolve(), Path(tmp))
