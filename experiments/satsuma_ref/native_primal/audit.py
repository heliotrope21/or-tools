"""Replay returned solutions against input rows and check all matched runs."""
import argparse
from collections import defaultdict
import itertools
import json
from pathlib import Path
from statistics import median
import sys

from run_trial import BLIND, HERE, PLAN, ROOT, digest, entries, measure, path_for, sources
from native_report import check_model, SEARCH
from report import csv_out, outcomes, parse_model, read, summarize, validate_witness

# The preceding cohort's standalone validator imports its own prepare.py.
sys.path.insert(0, str(HERE.parent / "forced_bound"))
from validate import check_new_graph


def replay_order(n, m, edges, side):
    """Independently reproduce the seed and coloring using unordered sets."""
    adj = [set() for _ in range(n)]
    for u, v in edges:
        adj[u].add(v)
        adj[v].add(u)
    for root in range(n):
        clique = [root]
        pool = adj[root].copy()
        while pool and len(pool) + len(clique) >= m:
            v = max(pool, key=lambda i: (len(adj[i] & pool), len(adj[i]), -i))
            clique.append(v)
            pool.intersection_update(adj[v])
        if len(clique) >= m:
            break
    else:
        return "no_seed", [], {}
    assert len(clique) == m
    clique.sort()
    chosen = dict(zip(clique, range(m)))
    remaining = set(range(n)) - chosen.keys()
    while remaining:
        v = max(remaining, key=lambda i: (len(adj[i] & chosen.keys()), len(adj[i]), -i))
        used = {chosen[u] for u in adj[v] if u in chosen}
        available = set(range(m)) - used
        if not available:
            return "no_color", clique, {}
        chosen[v] = min(available)
        remaining.remove(v)
    if side and chosen[0] == 0:
        return "side_rejected", clique, {}
    return "verified", clique, chosen


def blind_witnesses(e, rows, path):
    """Check the certificates and sparse solutions without building a second CP model."""
    n, m = e["n"], e["columns"]
    lb, ub = e["lb"], e["details"]["ub_value"]
    colors = e["details"]["assignment"]
    assert e["variables"] == (n + 1) * m and len(colors) == n
    assert 0 <= min(colors) and max(colors) + 1 == ub <= m
    vectors, early = {tuple(colors)}, set()
    for r in rows:
        assert (r["vars"], r["cts"], r["sense"]) == (e["variables"], e["main_rows"], "min")
        assert r["status"] != "INFEASIBLE" and (r["bound"] is None or r["bound"] <= ub)
        if not r["checked"]:
            continue
        active, selected = set(), [-1] * n
        for token in r["witness"].split():
            j, value = map(int, token.split("="))
            assert value == 1 and 0 <= j < (n + 1) * m
            i, c = divmod(j, m)
            if i == 0:
                assert c not in active
                active.add(c)
            else:
                assert selected[i - 1] == -1
                selected[i - 1] = c
        assert set(selected) <= active and lb <= len(active) == r["objective"] <= m
        if r["status"] == "OPTIMAL":
            assert r["objective"] == r["bound"] <= ub
        vectors.add(tuple(selected))
        if r["early"]:
            early.add(tuple(selected))

    # Verify each actual input row, including the column index of each edge.
    # When x is one its activation was checked above. Thus each edge row
    # reduces to a conflict of the two selected colors.
    edges, isolated = set(), set(range(n))
    with path.open() as f:
        assert list(map(int, next(f).split())) == [e["variables"], e["main_rows"], 0]
        assert list(map(int, next(f).split())) == [1] * e["variables"]
        assert list(map(int, next(f).split())) == [1] * m + [0] * (n * m)
        for i in range(n):
            terms = " ".join(f"{(i + 1)*m + j} 1" for j in range(m))
            assert next(f).strip() == f"E 1 {m} {terms}"
        for _ in range(e["edges"]):
            first = next(f)
            terms = first.split()
            i, k = int(terms[3]) // m - 1, int(terms[5]) // m - 1
            assert 0 <= i < k < n and (i, k) not in edges
            for j in range(m):
                line = next(f) if j else first
                assert line.strip() == f"L 0 3 {(i+1)*m+j} 1 {(k+1)*m+j} 1 {j} -1"
            edges.add((i, k))
            isolated.difference_update((i, k))
            assert all(v[i] != v[k] for v in vectors)
        for i in sorted(isolated):
            for j in range(m):
                assert next(f).strip() == f"L 0 2 {(i+1)*m+j} 1 {j} -1"
        if e["variant"] == "side":
            assert next(f).strip() == f"L 0 1 {m} 1"
            assert all(v[0] != 0 for v in vectors)
        assert not f.read()
    clique = sorted(i - 1 for i in e["certificate"]["vertices"])
    assert len(set(clique)) == len(clique) == lb
    assert all(edge in edges for edge in itertools.combinations(clique, 2))
    reason, seed, chosen = replay_order(n, m, edges, e["variant"] == "side")
    assert all(r["early"] == bool(chosen) for r in rows if r["arm"] in ("P", "U"))
    if chosen:
        assert early == {tuple(chosen[i] for i in range(n))}
    return dict(name=e["name"], graph=e["graph"], group=e["group"], variant=e["variant"],
                n=n, columns=m, lb=lb, ub=ub, reason=reason,
                seed_vertices=" ".join(str(i + 1) for i in seed))


def check_run(r, e):
    measure.check_row(r, e["sha256"], 1)
    assert (r["mode"], r["mask"]) == measure.MODES[r["arm"]]
    assert (r["file"], r["family"]) == (e["file"], e["family"])
    assert not (r["fallback"] or r["stab_fixed"] or r["matrix_fixed"] or r["clique"] or r["odd"])
    if r["file"].endswith(".bip"):
        assert (r["witness"] is not None) == r["checked"]
    if r["arm"] in ("A", "H"):
        assert not r["early"] and r["primal_dt"] == r["primal_s"] == 0
    if r["arm"] in ("A", "U") or r["early"]:
        assert not r["recognized"] and not r["lb"]
    if r["early"]:
        assert r["primal_dt"] > 0 and r["status"] == "OPTIMAL" and r["checked"]
        assert r["bound"] == r["objective"] and r["first_solution_s"] is not None
        assert r["branches"] == r["conflicts"] == r["lp_iterations"] == 0
        if e["family"] == "color":
            assert r["objective"] == e["columns"]


def compare(suite, cases, index):
    for (name, seed, arm), row in sorted(index.items()):
        if arm == "A":
            continue
        e = cases[name]
        bases = ["A"]
        if arm == "P":
            bases.append("H")
            if (name, seed, "U") in index:
                bases.append("U")
        for baseline in bases:
            ref = index[name, seed, baseline]
            p = outcomes(ref, row)
            p.update(group=e.get("group", e["family"]), variant=e.get("variant", ""),
                     graph=e.get("graph", name), early=int(row["early"]),
                     same_counters=int(all(row[k] == ref[k] for k in SEARCH if k != "dtime")))
            for tag, r in (("base", ref), ("test", row)):
                for k in ("primal_s", "primal_dt", "cut_s", "cut_dt", "rss_mib", "branches"):
                    p[tag + "_" + k] = r[k]
            yield p


def metrics(key, pairs):
    m = summarize(key, pairs)
    m["graphs_or_inputs"] = len({r["graph"] for r in pairs})
    m["early"] = sum(r["early"] for r in pairs)
    m["same_counters"] = sum(r["same_counters"] for r in pairs)
    for tag in ("base", "test"):
        m[tag + "_peak_mib"] = max(r[tag + "_rss_mib"] for r in pairs)
        m[tag + "_branches"] = sum(r[tag + "_branches"] for r in pairs)
        for k in ("primal_s", "primal_dt", "cut_s", "cut_dt"):
            m[tag + "_" + k] = sum(r[tag + "_" + k] for r in pairs)
        xs = [r[tag + "_first_solution_s"] for r in pairs if r[tag + "_first_solution_s"] is not None]
        m[tag + "_first_median_s"] = median(xs) if xs else None
    return m


def audit(out, inputs):
    assert len(BLIND) == 116 and len({e["graph"] for e in BLIND}) == 53
    signatures, protos, data, pairs, groups = set(), {}, defaultdict(list), [], defaultdict(list)
    decisions = []
    archived = HERE.parent / "forced_bound/results"
    old = {r["name"]: r for suite in ("fresh", "screen", "holdout")
           for r in read(archived / suite / "results.jsonl") if r["arm"] == "A" and r["seed"] == 1}
    assert len(old) == 266
    old_inputs = {r["sha256"] for r in old.values()}
    old_protos = {r["proto_sha256"] for r in old.values()}
    assert not old_inputs.intersection(e["sha256"] for e in BLIND)
    for suite, plan in PLAN["suites"].items():
        dest = out / suite
        cfg = json.loads((dest / "config.json").read_text())
        assert cfg["suite"] == suite and cfg["sources"] == sources()
        assert cfg["seconds"] == 60 and cfg["workers"] == 1
        assert all(cfg[k] == v for k, v in plan.items())
        assert cfg["modes"] == {k: PLAN["arms"][k] for k in plan["arms"]}
        signatures.add((cfg["commit"], tuple(sorted(cfg["binaries"].items()))))
        cases = {e["name"]: e for e in entries(suite)}
        rows = read(dest / "results.jsonl")
        index = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        assert len(rows) == len(index) and set(index) == set(
            itertools.product(cases, plan["seeds"], plan["arms"]))
        for name, e in cases.items():
            path = path_for(suite, e, inputs)
            assert digest(path) == e["sha256"]
            batch = [r for r in rows if r["name"] == name]
            for r in batch:
                assert r["suite"] == suite
                check_run(r, e)
                data[name].append(r)
            if suite == "blind":
                assert name not in old and batch[0]["proto_sha256"] not in old_protos
                protos[name] = batch[0]["proto_sha256"]
                decisions.append(blind_witnesses(e, batch, path))
            else:
                assert old[name]["proto_sha256"] == batch[0]["proto_sha256"]
                if suite == "fresh":
                    check_new_graph(e, batch, inputs / "forced-raw")
                elif path.suffix == ".bip" and any(r["checked"] for r in batch):
                    model = parse_model(path)
                    for r in batch:
                        if r["checked"]:
                            validate_witness(model, r)
                    del model
        for p in compare(suite, cases, index):
            pairs.append(p)
            strata = ["all", p["group"]]
            if p["variant"]:
                strata.extend([p["variant"], p["group"] + "/" + p["variant"]])
            for group in strata:
                groups[suite, group, p["comparison"]].append(p)
        print(suite, len(rows), "runs", sum(r["checked"] for r in rows), "solutions",
              sum(r["early"] for r in rows), "early", flush=True)
    assert len(signatures) == 1 and len(set(protos.values())) == len(BLIND)
    for name, rows in data.items():
        check_model(name, rows)
    # Historical pilot, same inputs and limits but different binary and run date.
    pilot = []
    for ref in read(archived / "pilot/results.jsonl"):
        if ref["suite"] != "fresh":
            continue
        row, = [r for r in data[ref["name"]] if r["arm"] == "P" and r["seed"] == ref["seed"]]
        check_model(ref["name"], [ref, row])
        pilot.append(outcomes(ref, row) | dict(early=row["early"], hint=ref["primal"]))
    assert len(pilot) == 66
    csv_out(out / "historical.csv", pilot)
    csv_out(out / "decisions.csv", decisions)
    csv_out(out / "pairs.csv", pairs)
    csv_out(out / "metrics.csv", [metrics(k, v) for k, v in sorted(groups.items())])
    csv_out(out / "regressions.csv", [r for r in pairs if r["regression"]])
    print("Matched hashes, original model witnesses, objective and bound checks passed.")
    print(len(data), "distinct models,", len(pairs), "pairs,", sum(p["regression"] for p in pairs),
          "regression pairs across all comparisons.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--inputs", type=Path, default=ROOT / "build")
    args = parser.parse_args()
    audit(args.out, args.inputs)
