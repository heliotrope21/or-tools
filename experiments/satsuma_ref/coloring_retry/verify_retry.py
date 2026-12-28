"""Validate paired outcomes and replay every complete coloring attempt offline."""
import argparse
from collections import defaultdict
from itertools import combinations, product
import json
from pathlib import Path
from statistics import median

from run_retry import BLIND, HERE, PLAN, ROOT, cases, digest, path_for, sources
from replay_retry import replay_retry
from retime import summarize_serial
from slack_primal.verify import check_color, check_row, get_edges, metrics
from native_report import SEARCH, check_model
from report import csv_out, outcomes, parse_model, read, validate_witness

LEVELS = {"D": 1, "R": 2, "M": 3}


def maximum_clique(n, edges):
    """Offline exhaustive diagnostic for the new graphs only."""
    adj = [set() for _ in range(n)]
    for a, b in edges:
        adj[a].add(b)
        adj[b].add(a)
    best = []

    def expand(clique, pool):
        nonlocal best
        if len(clique) > len(best):
            best = clique
        while len(clique) + len(pool) > len(best):
            v = pool.pop()
            expand(clique + [v], pool.intersection(adj[v]))

    expand([], set(range(n)))
    assert all((min(u, v), max(u, v)) in edges for u, v in combinations(best, 2))
    return tuple(sorted(best))


def check_attempts(suite, e, path, batch):
    # The H++ verifier checks the input certificate, all base rows, the
    # greedy attempt and all witnesses except successful new retries.
    # With no successful retry, D/R/M have Q's greedy eligibility.
    initial = [dict(r, arm="Q") if r["arm"] in LEVELS else r
               for r in batch if not r["winner"]]
    decision = check_color(suite, e, initial, path)
    for arm, level in LEVELS.items():
        runs = [r for r in batch if r["arm"] == arm]
        if not runs:
            continue
        expected = replay_retry(e, path, level)
        assert expected["reason"] == decision["decision"]
        assert expected["k"] == decision["certificate"]
        for row in runs:
            for key in ("early", "tries", "winner", "repairs"):
                assert row[key] == expected[key], (e["name"], arm, key, row[key], expected[key])
            if not row["winner"]:
                continue
            # Check both x and y against the independently reconstructed
            # witness. CP-SAT also validated the full original model.
            m, xs = e["columns"], expected["chosen"]
            ones = set(xs) | {(i+1)*m + c for i, c in enumerate(xs)}
            assert sorted(row["witness"].split()) == sorted(f"{i}=1" for i in ones)
            assert row["objective"] == expected["k"] and row["sense"] == "min"
        for key in ("early", "tries", "repairs", "winner"):
            decision[arm + "_" + key] = int(expected[key])
    # Post hoc diagnosis only, never pass this clique back to CP-SAT.
    if suite == "blind" and not decision["M_early"]:
        clique = maximum_clique(e["n"], get_edges(e, path))
        assert decision["certificate"] <= len(clique)
        lower = max([len(clique)] + [r["bound"] for r in batch if r["bound"] is not None])
        upper = min([e["details"]["ub_value"]] +
                    [r["objective"] for r in batch if r["objective"] is not None])
        assert lower <= upper
        decision.update(max_clique=len(clique), max_vertices=" ".join(str(i+1) for i in clique),
                        best_lower=lower, best_upper=upper,
                        diagnosis=("clique_gap" if lower > len(clique) else
                                   "seed_too_small" if decision["certificate"] < len(clique) else
                                   "attainable" if upper == len(clique) else "unresolved"))
    return decision


def comparisons(suite, entries, index):
    for (name, seed, arm), r in sorted(index.items()):
        e = entries[name]
        for base in {"A": "", "Q": "A", "D": "AQ", "R": "AQD",
                     "M": "AQR" if suite == "blind" else "AQ"}[arm]:
            ref = index[name, seed, base]
            p = outcomes(ref, r)
            p.update(graph=e.get("graph", name), group=e.get("group", e["family"]),
                     variant=e.get("variant", ""), early=int(r["early"]),
                     same_counters=int(all(ref[k] == r[k] for k in SEARCH if k != "dtime")))
            for label, row in (("base", ref), ("test", r)):
                for k in ("primal_s", "primal_dt", "cut_s", "cut_dt", "rss_mib",
                          "branches", "scans", "tries", "repairs", "winner", "retry_s", "retry_dt"):
                    p[label + "_" + k] = row[k]
            yield p


def summarize(out, pairs, decisions):
    groups = defaultdict(list)
    for p in pairs:
        strata = {"all", p["group"]}
        if p["variant"]:
            strata.add(p["variant"])
        if p["comparison"] == "M-Q":
            strata.add("rescued" if p["test_winner"] else
                       "failed" if p["test_tries"] else "no_retry")
        for s in strata:
            groups[p["suite"], s, p["comparison"]].append(p)
    result = []
    for key, data in sorted(groups.items()):
        summary = metrics(key, data)
        for label in ("base", "test"):
            for field in ("scans", "tries", "repairs", "retry_s", "retry_dt"):
                col = label + "_" + field
                summary[col] = sum(p[col] for p in data)
            attempts = [p for p in data if p[label + "_tries"]]
            summary[label + "_retried"] = len(attempts)
            summary[label + "_rescued"] = sum(bool(p[label + "_winner"]) for p in attempts)
            summary[label + "_median_retry_s"] = (
                median(p[label + "_retry_s"] for p in attempts) if attempts else None)
        result.append(summary)
    csv_out(out / "metrics.csv", result)
    csv_out(out / "decisions.csv", decisions)
    csv_out(out / "pairs.csv", pairs)
    bad = [p for p in pairs if p["regression"]]
    if bad:
        csv_out(out / "regressions.csv", bad)
    else:
        (out / "regressions.csv").write_text(",".join(pairs[0]) + "\n")
    print(len(pairs), "pair comparisons,", len(bad), "regressions,", sum(
        p["comparison"] in ("M-A", "M-Q") for p in bad), "from M vs A or Q")


def archive_check(archive, suite, index):
    # Confirm the parameter's zero default preserves the normalized H++ runs.
    folder = "blind" if suite == "slack" else suite
    for arm in ("A", "Q"):
        path = (archive / folder / "results.jsonl" if arm == "A" else
                archive / "normalized" / (folder + ".jsonl"))
        old = {(r["name"], r["seed"]): r for r in read(path) if r["arm"] == arm}
        for (name, seed, a), row in index.items():
            if a != arm:
                continue
            ref = old[name, seed]
            keys = (*SEARCH, "proto_sha256", "witness", "early", "scans", "lb")
            diff = [k for k in keys if row[k] != ref[k]]
            if diff:
                yield dict(suite=suite, name=name, arm=arm, seed=seed, fields=" ".join(diff))


def validate(out, inputs):
    assert len(BLIND) == 86 and len({e["n"] for e in BLIND}) == len({e["graph"] for e in BLIND}) == 40
    archive = HERE.parent / "slack_primal/results"
    old = {r["name"]: r for s in ("blind", "prior", "fresh", "holdout", "screen")
           for r in read(archive / s / "results.jsonl") if r["seed"] == 1 and r["arm"] == "A"}
    assert len(old) == 485
    past = {r["proto_sha256"] for r in old.values()}
    assert not {e["sha256"] for e in BLIND} & {r["sha256"] for r in old.values()}
    hashes, signatures, protos = sources(), set(), set()
    data = defaultdict(list)
    pairs, decisions, changes = [], [], []
    for suite, plan in PLAN["suites"].items():
        entries = {e["name"]: e for e in cases(suite)}
        folder = out / suite
        cfg = json.loads((folder / "config.json").read_text())
        assert cfg["suite"] == suite and cfg["sources"] == hashes
        assert cfg["seconds"] == 60 and cfg["workers"] == 1 and cfg["modes"] == PLAN["arms"]
        assert all(cfg[k] == v for k, v in plan.items())
        signatures.add((cfg["commit"], tuple(sorted(cfg["binaries"].items()))))
        rows = read(folder / "results.jsonl")
        index = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        assert len(index) == len(rows) and set(index) == set(product(entries, plan["seeds"], plan["arms"]))
        if suite != "blind":
            changes.extend(archive_check(archive, suite, index))
        for name, e in entries.items():
            path = path_for(suite, e, inputs)
            assert digest(path) == e["sha256"]
            batch = [index[name, seed, a] for seed in plan["seeds"] for a in plan["arms"]]
            for r in batch:
                check_row(e, r)
                assert r["suite"] == suite and r["scans"] <= 1
                assert 0 <= r["repairs"] <= 4 * r["tries"] <= 16
                assert 0 <= r["retry_dt"] <= r["primal_dt"] + 1e-10
                if not r["tries"]:
                    assert r["retry_s"] == r["retry_dt"] == r["winner"] == 0
                else:
                    assert r["arm"] in LEVELS and e["family"] == "color" and r["scans"] == 1
                data[name].append(r)
            fingerprint = batch[0]["proto_sha256"]
            if suite == "blind":
                assert name not in old and fingerprint not in past
                protos.add(fingerprint)
            else:
                assert fingerprint == old[name]["proto_sha256"]
            if e["family"] == "color":
                decisions.append(check_attempts(suite, e, path, batch))
            elif path.suffix == ".bip" and any(r["checked"] for r in batch):
                model = parse_model(path)
                for r in batch:
                    if r["checked"]:
                        validate_witness(model, r)
                del model
        pairs.extend(comparisons(suite, entries, index))
        print(suite, len(index), "runs,", sum(r["checked"] for r in rows), "solutions,",
              sum(r["winner"] > 0 for r in rows if r["arm"] == "M"), "rescued by M", flush=True)
    assert len(signatures) == 1 and len(protos) == len(BLIND) and len(data) == 571
    for name, batch in data.items():
        check_model(name, batch)
    if changes:
        csv_out(out / "archive_differences.csv", changes)
    print(len(changes), "A or Q records changed relative to the H++ archive")
    print(len(data), "distinct models,", sum(map(len, data.values())), "runs,",
          sum(r["checked"] for batch in data.values() for r in batch), "verified solutions")
    summarize(out, pairs, decisions)
    summarize_serial(out)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    args = ap.parse_args()
    validate(args.out, args.inputs.resolve())
