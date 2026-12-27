"""Validate candidate H with original model fingerprints and integer certificates."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

import prepare
import long_graphs
from experiment import (FRESH, HERE, PROTOCOL, ROOT, digest, input_path,
                        measure, schedule, sources)
from native_report import check_model, SEARCH
from report import csv_out, outcomes, parse_model, read, summarize, validate_witness


def check_new_graph(e, rows, raw):
    path = raw / e["raw"]
    assert digest(path) == e["source_sha256"]
    graph, edges, _ = prepare.read_graph(path)
    n, m = e["n"], e["columns"]
    assert len(graph) == n and len(edges) == e["edges"]
    cert = e["certificate"]
    verts = [i - 1 for i in cert["vertices"]]
    assert len(set(verts)) == len(verts) and all(0 <= i < n for i in verts)
    if cert["kind"] == "clique":
        assert all(j in graph[i] for pos, i in enumerate(verts) for j in verts[:pos])
        lb = len(verts)
    else:
        assert cert["kind"] == "odd_cycle" and len(verts) % 2 == 1
        assert all(verts[j - 1] in graph[i] for j, i in enumerate(verts))
        lb = 3
    assert lb == e["lb"] and e["forced"] == (lb == m)
    upper = e["details"]["assignment"]
    assert len(upper) == n and min(upper) >= 0 and max(upper) == m - 1
    assert all(upper[i] != upper[j] for i, j in edges)
    for r in rows:
        assert (r["vars"], r["cts"], r["sense"]) == (e["variables"], e["main_rows"], "min")
        assert r["status"] != "INFEASIBLE"
        assert r["bound"] is None or r["bound"] <= m
        if r["status"] == "OPTIMAL":
            assert r["bound"] == r["objective"]
        if not r["checked"]:
            continue
        indices = set()
        for term in r["witness"].split():
            i, x = map(int, term.split("="))
            assert i not in indices and 0 <= i < (n+1)*m and x == 1
            indices.add(i)
        active = indices.intersection(range(m))
        assert lb <= len(active) == r["objective"] <= m
        used = [-1] * n
        for v in indices - active:
            row, color = divmod(v, m)
            assert used[row - 1] == -1 and color in active
            used[row - 1] = color
        assert -1 not in used and all(used[i] != used[j] for i, j in edges)


def check_arm(r, e):
    measure.check_row(r, e["sha256"], 1)
    assert (r["mode"], r["mask"]) == measure.MODES[r["arm"]]
    assert r["file"] == e["file"] and r["family"] == e["family"]
    if e["file"].endswith(".bip"):
        assert (r["witness"] is not None) == r["checked"]
    if r["arm"] != "GL":
        assert not r["fallback"] and not r["stab_fixed"] and not r["matrix_fixed"]
        assert not r["clique"] and not r["odd"]
    if r["arm"] == "A":
        assert not r["recognized"] and not r["lb"]
    if r["family"] == "color" and r["arm"] != "A":
        assert r["recognized"]
        bound = e["details"]["lb_value"]
        if r["arm"] == "H" and bound < e["columns"]:
            bound = 0
        assert r["lb"] == bound, (e["name"], r["arm"], r["lb"], bound)
    if not r["recognized"]:
        assert r["cut_s"] == r["cut_dt"] == r["lb"] == 0
    if r["arm"] == "H" and r["lb"] > 0:
        assert r["lb"] == e["columns"]


def groups(key, pairs):
    m = summarize(key, pairs)
    for metric in ("cut_s", "cut_dt", "builtin_s", "builtin_dt"):
        m[metric] = sum(p[metric] for p in pairs)
    m["rss_mib_max"] = max(p["rss_mib"] for p in pairs)
    m["h_fired"] = sum(p["h_fired"] for p in pairs)
    m["same_result"] = sum(p["same_result"] for p in pairs)
    m["same_search_except_time"] = sum(p["same_search_except_time"] for p in pairs)
    return m


def check(args):
    assert len(FRESH) == 22
    all_models = defaultdict(list)
    all_rows, pairs, signatures = [], [], set()
    by_group = defaultdict(list)
    older = {r["name"]: r for suite in ("screen", "holdout")
             for r in read(HERE.parent / "native_cuts/results" / suite / "results.jsonl")
             if r["arm"] == "A" and r["seed"] == 1}
    assert len(older) == 244
    assert not set(older).intersection(e["name"] for e in FRESH)
    old_hashes = {r["proto_sha256"] for r in older.values()}
    old_inputs = {r["sha256"] for r in older.values()}
    for suite in [*PROTOCOL["suites"], "long_graphs"]:
        folder = args.out / suite
        cfg = json.loads((folder / "config.json").read_text())
        if suite == "long_graphs":
            cases, plan = FRESH, long_graphs.PLAN
            assert cfg["driver"] == digest(HERE / "long_graphs.py")
        else:
            cases, plan = schedule(suite)
        fresh = suite in ("fresh", "long_graphs")
        entries = {e["name"]: e for e in cases}
        assert cfg["suite"] == suite and cfg["sources"] == sources()
        assert all(cfg[k] == v for k, v in plan.items())
        assert cfg["workers"] == 1 and cfg["seconds"] == 60
        assert cfg["modes"] == {a: list(measure.MODES[a]) for a in plan["arms"]}
        signatures.add((cfg["commit"], tuple(sorted(cfg["binaries"].items()))))
        rows = read(folder / "results.jsonl")
        index = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        assert len(rows) == len(index) and set(index) == {
            (n, s, a) for n in entries for s in plan["seeds"] for a in plan["arms"]}
        for (n, s, a), r in sorted(index.items()):
            e = entries[n]
            check_arm(r, e)
            assert r["suite"] == suite
            if fresh:
                assert r["proto_sha256"] not in old_hashes and r["sha256"] not in old_inputs
            else:
                assert r["proto_sha256"] == older[n]["proto_sha256"]
            all_models[n].append(r)
            all_rows.append(r)
            if a == "A":
                continue
            for label in (["A", "B", "GL"] if suite == "fresh" and a == "H" else ["A"]):
                ref = index[n, s, label]
                h = index[n, s, "H"]
                p = outcomes(ref, r)
                p.update(h_fired=int(bool(h["lb"])), same_result=int(all(
                    ref[k] == r[k] for k in ("status", "objective", "bound"))),
                    same_search_except_time=int(all(ref[k] == r[k] for k in SEARCH if k != "dtime")))
                for k in ("cut_s", "cut_dt", "builtin_s", "builtin_dt", "rss_mib"):
                    p[k] = r[k]
                pairs.append(p)
                strata = ["all", e["family"]]
                if e["family"] == "color":
                    strata.append("forced" if e["details"]["lb_value"] == e["columns"] else "slack")
                for group in strata:
                    by_group[suite, group, p["comparison"]].append(p)
        for name, e in entries.items():
            path = input_path("fresh" if fresh else suite, e, args.models, args.previous)
            assert digest(path) == e["sha256"]
            data = [r for r in rows if r["name"] == name]
            if fresh:
                check_new_graph(e, data, args.raw)
            elif path.suffix == ".bip" and any(r["checked"] for r in data):
                model = parse_model(path)
                for r in data:
                    if r["checked"]:
                        validate_witness(model, r)
                del model
        print(suite, len(cases), "models", len(rows), "runs",
              sum(r["checked"] for r in rows), "solutions", flush=True)
    assert len(signatures) == 1 and len(all_models) == 266
    for name, data in all_models.items():
        check_model(name, data)
    assert len({all_models[e["name"]][0]["proto_sha256"] for e in FRESH}) == 22
    csv_out(args.out / "runs.csv", [{k:v for k,v in r.items() if k not in ("events", "witness")}
                                    for r in all_rows])
    csv_out(args.out / "pairs.csv", pairs)
    csv_out(args.out / "metrics.csv", [groups(k, by_group[k]) for k in sorted(by_group)])
    failures = [p for p in pairs if p["regression"]]
    if failures:
        csv_out(args.out / "regressions.csv", failures)
    print(len(all_rows), "runs", len(pairs), "pairs", sum(r["checked"] for r in all_rows),
          "checked solutions, no inconsistent bounds or proofs.")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with Python assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--models", type=Path, default=ROOT / "build/forced-models")
    parser.add_argument("--previous", type=Path, default=ROOT / "build/h-old-inputs")
    parser.add_argument("--raw", type=Path, default=ROOT / "build/forced-raw")
    check(parser.parse_args())
