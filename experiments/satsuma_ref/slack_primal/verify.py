"""Check both runs, replay clique certificates and compare on model/seed pairs."""
import argparse
from collections import defaultdict
from itertools import combinations, product
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from trial import BLIND, HERE, PLAN, ROOT, cases, digest, measure, path_for, sources
from native_report import SEARCH, check_model
from report import csv_out, outcomes, parse_model, read, validate_witness

sys.path.insert(0, str(HERE.parent / "native_primal"))
from audit import metrics


def frozen_sources():
    # Reconstruct just the two pre-fix files outside the working tree.
    hashes = sources()
    with tempfile.TemporaryDirectory() as tmp:
        files = ["ortools/sat/coloring_cuts.cc", "ortools/sat/coloring_cuts_test.cc"]
        for name in files:
            path = Path(tmp) / name
            path.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / name, path)
        subprocess.run(["patch", "-s", "-p1", "-i", str(HERE / "frozen.patch")],
                       cwd=tmp, check=True)
        for name in files:
            hashes[name] = digest(Path(tmp) / name)
    return hashes


def get_edges(e, path):
    """Recheck every witness row in all colors. Only base BIP rows go to CP."""
    n, m = e["n"], e["columns"]
    edges, isolated = set(), set(range(n))
    with path.open() as f:
        size, count, cuts = map(int, next(f).split())
        assert size == m * (n + 1) and count == e["main_rows"]
        assert list(map(int, next(f).split())) == [1] * size
        assert list(map(int, next(f).split())) == [1] * m + [0] * (n * m)
        for i in range(n):
            terms = " ".join(f"{(i+1)*m+j} 1" for j in range(m))
            assert next(f).strip() == f"E 1 {m} {terms}"
        for _ in range(e["details"]["edges"]):
            first = next(f)
            terms = first.split()
            i, k = int(terms[3]) // m - 1, int(terms[5]) // m - 1
            assert 0 <= i < k < n and (i, k) not in edges
            for j in range(m):
                line = next(f) if j else first
                assert line.strip() == f"L 0 3 {(i+1)*m+j} 1 {(k+1)*m+j} 1 {j} -1"
            edges.add((i, k))
            isolated.difference_update((i, k))
        for i in sorted(isolated):
            for j in range(m):
                assert next(f).strip() == f"L 0 2 {(i+1)*m+j} 1 {j} -1"
        side = e.get("variant") == "side"
        if side:
            assert next(f).strip() == f"L 0 1 {m} 1"
        assert count == n + m * (len(edges) + len(isolated)) + side
        assert sum(1 for _ in f) == cuts
    return edges


def replay(n, m, edges, side):
    # Independent implementation. Grow every clique without pruning, then take
    # the first largest one. A common edge is sufficient for a 2-color proof.
    adj = [set() for _ in range(n)]
    for i, j in edges:
        adj[i].add(j)
        adj[j].add(i)
    seed = list(min(edges))
    for i in range(n):
        pool, clique = adj[i].copy(), [i]
        while pool:
            v = max(pool, key=lambda u: (len(pool & adj[u]), len(adj[u]), -u))
            pool.intersection_update(adj[v])
            clique.append(v)
        if len(clique) > len(seed):
            seed = sorted(clique)
        if len(seed) >= m:
            break
    k = len(seed)
    assert k <= m and all(pair in edges for pair in combinations(seed, 2))
    chosen = dict(zip(seed, range(k)))
    remaining = set(range(n)) - chosen.keys()
    while remaining:
        v = max(remaining, key=lambda u: (len(adj[u] & chosen.keys()), len(adj[u]), -u))
        available = set(range(k)) - {chosen[u] for u in adj[v] if u in chosen}
        if not available:
            return seed, "no_color", None
        chosen[v] = min(available)
        remaining.remove(v)
    if side and chosen[0] == 0:
        return seed, "side_rejected", None
    return seed, "verified", tuple(chosen[i] for i in range(n))


def check_color(suite, e, batch, path):
    n, m = e["n"], e["columns"]
    side = e.get("variant") == "side"
    edges = get_edges(e, path)
    seed, reason, chosen = replay(n, m, edges, side)
    k = len(seed)
    lb, ub = e["details"]["lb_value"], e["details"]["ub_value"]
    cert = e.get("certificate", {})
    if cert.get("kind") == "clique":
        vertices = sorted(i-1 for i in cert["vertices"])
        assert len(vertices) == lb and all(p in edges for p in combinations(vertices, 2))
    witness = tuple(e["details"]["assignment"])
    assert len(witness) == n and min(witness) >= 0 and max(witness) + 1 == ub <= m
    seen = {witness}
    for r in batch:
        assert (r["vars"], r["cts"], r["sense"]) == (e["variables"], e["main_rows"], "min")
        assert r["status"] != "INFEASIBLE" and (r["bound"] is None or r["bound"] <= ub)
        eligible = r["arm"] in ("Q", "S") or (r["arm"] == "P" and k == m)
        assert r["early"] == (eligible and chosen is not None), (e["name"], r["arm"], reason)
        if not r["checked"]:
            continue
        active, colors = set(), [-1] * n
        for token in r["witness"].split():
            j, value = map(int, token.split("="))
            assert 0 <= j < (n+1)*m and value == 1
            i, c = divmod(j, m)
            if i == 0:
                assert c not in active
                active.add(c)
            else:
                assert colors[i-1] < 0
                colors[i-1] = c
        assert set(colors) <= active and max(k, lb) <= len(active) == r["objective"] <= m
        if r["status"] == "OPTIMAL":
            assert r["objective"] == r["bound"] <= ub
        if r["early"]:
            assert tuple(colors) == chosen and active == set(range(k))
        seen.add(tuple(colors))
    for colors in seen:
        assert all(colors[i] != colors[j] for i, j in edges)
        assert not side or colors[0] != 0
    return dict(suite=suite, name=e["name"], graph=e.get("graph", e["name"]),
                group=e.get("group", "color"), variant=e.get("variant", ""),
                n=n, columns=m, certificate=k, spare=m-k, decision=reason,
                vertices=" ".join(str(i+1) for i in seed))


def check_row(e, r):
    measure.check_row(r, e["sha256"], 1)
    assert (r["mode"], r["mask"]) == measure.MODES[r["arm"]]
    assert (r["file"], r["family"]) == (e["file"], e["family"])
    assert not any(r[k] for k in ("fallback", "stab_fixed", "matrix_fixed", "clique", "odd"))
    if r["file"].endswith(".bip"):
        assert (r["witness"] is not None) == r["checked"]
    if r["arm"] in ("Q", "S"):
        assert r["scans"] <= 1
    if r["arm"] == "A":
        assert r["scans"] == r["primal_s"] == r["primal_dt"] == 0 and not r["early"]
    if r["arm"] in ("A", "S") or r["early"]:
        assert not r["recognized"] and not r["lb"]
    if r["early"]:
        assert r["scans"] == 1 and r["primal_dt"] > 0 and r["status"] == "OPTIMAL"
        assert r["bound"] == r["objective"] and r["first_solution_s"] is not None
        assert r["branches"] == r["conflicts"] == r["lp_iterations"] == 0


def make_pairs(suite, entries, index):
    for (name, seed, arm), r in sorted(index.items()):
        if arm == "A":
            continue
        e = entries[name]
        bases = ["A"]
        if arm == "Q":
            bases.append("P")
            if (name, seed, "S") in index:
                bases.append("S")
        for base in bases:
            ref = index[name, seed, base]
            p = outcomes(ref, r)
            p.update(graph=e.get("graph", name), group=e.get("group", e["family"]),
                     variant=e.get("variant", ""), early=int(r["early"]),
                     same_counters=int(all(ref[k] == r[k] for k in SEARCH if k != "dtime")))
            for label, row in (("base", ref), ("test", r)):
                for k in ("primal_s", "primal_dt", "cut_s", "cut_dt", "rss_mib", "branches", "scans"):
                    p[label + "_" + k] = row[k]
            yield p


def summarize_pairs(pairs, out):
    groups = defaultdict(list)
    for p in pairs:
        strata = ["all", p["group"]]
        if p["variant"]:
            strata += [p["variant"], p["group"] + "/" + p["variant"]]
        for name in strata:
            groups[p["suite"], name, p["comparison"]].append(p)
    result = []
    for key, data in sorted(groups.items()):
        summary = metrics(key, data)
        for label in ("base", "test"):
            summary[label + "_scans"] = sum(p[label + "_scans"] for p in data)
        result.append(summary)
    csv_out(out / "metrics.csv", result)
    csv_out(out / "pairs.csv", pairs)
    regression = [p for p in pairs if p["regression"]]
    if regression:
        csv_out(out / "regressions.csv", regression)
    else:
        (out / "regressions.csv").write_text(",".join(pairs[0]) + "\n")
    print(out.name, len(pairs), "pairs,", len(regression), "regressions across all comparisons",
          sum(p["regression"] for p in pairs if p["comparison"] in ("Q-A", "Q-P")), "Q vs A or P")


def verify(out, inputs, initial_only):
    assert len(BLIND) == 103 and len({e["graph"] for e in BLIND}) == 32
    assert len({(e["n"], e["edges"]) for e in BLIND}) == 32
    old = {r["name"]: r for s in ("blind", "fresh", "holdout", "screen")
           for r in read(HERE.parent / "native_primal/results" / s / "results.jsonl")
           if r["seed"] == 1 and r["arm"] == "A"}
    assert len(old) == 382
    past = {r["proto_sha256"] for r in old.values()}
    assert not {e["sha256"] for e in BLIND} & {r["sha256"] for r in old.values()}
    hashes, signatures, protos = frozen_sources(), set(), set()
    data = defaultdict(list)
    pairs, final_pairs, decisions, changes = [], [], [], []
    normalized = out / "normalized"
    if not initial_only:
        assert json.loads((normalized / "config.json").read_text())["sources"] == sources()
    total, checked, reruns = 0, 0, 0
    for suite, plan in PLAN["suites"].items():
        folder = out / suite
        entries = {e["name"]: e for e in cases(suite)}
        cfg = json.loads((folder / "config.json").read_text())
        assert cfg["suite"] == suite and cfg["sources"] == hashes
        assert all(cfg[k] == v for k, v in plan.items()) and cfg["modes"] == PLAN["arms"]
        assert cfg["seconds"] == 60 and cfg["workers"] == 1
        signatures.add((cfg["commit"], tuple(sorted(cfg["binaries"].items()))))
        rows = read(folder / "results.jsonl")
        index = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        assert len(index) == len(rows) and set(index) == set(product(entries, plan["seeds"], plan["arms"]))
        total += len(rows)
        checked += sum(r["checked"] for r in rows)
        pairs.extend(make_pairs(suite, entries, index))
        if not initial_only:
            rerun = read(normalized / (suite + ".jsonl"))
            reruns += len(rerun)
            expected = {key for key in index if key[2] in ("Q", "S")}
            assert len(expected) == len(rerun)
            updated = index.copy()
            for r in rerun:
                key = r["name"], r["seed"], r["arm"]
                expected.remove(key)
                ref = index[key]
                updated[key] = r
                differences = [k for k in (*SEARCH, "witness", "early", "scans", "lb", "recognized")
                               if ref[k] != r[k]]
                if differences:
                    changes.append(dict(suite=suite, name=r["name"], seed=r["seed"], arm=r["arm"],
                                        changed=" ".join(differences), dt_delta=r["dtime"]-ref["dtime"]))
            final_pairs.extend(make_pairs(suite, entries, updated))
            rows.extend(rerun)
        for name, e in entries.items():
            path = path_for(suite, e, inputs)
            assert digest(path) == e["sha256"]
            batch = [r for r in rows if r["name"] == name]
            for row in batch:
                assert row["suite"] == suite
                check_row(e, row)
                data[name].append(row)
            fingerprint = batch[0]["proto_sha256"]
            if suite == "blind":
                assert name not in old and fingerprint not in past
                protos.add(fingerprint)
            else:
                assert fingerprint == old[name]["proto_sha256"]
            if e["family"] == "color":
                decisions.append(check_color(suite, e, batch, path))
            elif path.suffix == ".bip" and any(r["checked"] for r in batch):
                model = parse_model(path)
                for r in batch:
                    if r["checked"]:
                        validate_witness(model, r)
                del model
        print(suite, len(index), "runs,", sum(r["checked"] for r in index.values()), "solutions,",
              sum(r["early"] for r in index.values() if r["arm"] == "Q"), "early in Q", flush=True)
    assert len(signatures) == 1 and len(protos) == len(BLIND)
    for name, batch in data.items():
        check_model(name, batch)
    print(len(data), "distinct models,", total, "frozen runs,", checked, "solutions verified")
    csv_out(out / "decisions.csv", decisions)
    summarize_pairs(pairs, out)
    if not initial_only:
        csv_out(normalized / "changes.csv", changes)
        summarize_pairs(final_pairs, normalized)
        print(reruns, "normalized runs,", len(changes), "changed records,",
              sum(r["changed"] != "dtime" for r in changes), "changes other than deterministic time")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--initial-only", action="store_true")
    args = ap.parse_args()
    verify(args.out, args.inputs.resolve(), args.initial_only)
