"""Independent validation of M, Kempe exchanges, and exact graph exclusions."""
import argparse
from collections import defaultdict
from itertools import product
import json
from pathlib import Path
import shutil
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from run_chain import BLIND, HERE, PLAN, ROOT, cases, digest, path_for, sources
from replay_chain import get_edges, replay_chain
from verify_bound import check_bound, self_test
from time_chain import summarize_serial
from trace_bound import annotate
from verify_retry import check_attempts
from slack_primal.verify import check_row, metrics
from native_report import SEARCH, check_model
from report import csv_out, outcomes, parse_model, read, validate_witness

EXTRA = ("ktries", "kswaps", "kwinner", "ktime", "kdt",
         "initial", "lower", "bound_nodes", "found", "btime", "bdt")


def witness(e, row, edges):
    """Decode x and y and check all original rows, including isolated ones."""
    n, m = e["n"], e["columns"]
    xs, active = [-1] * n, set()
    for token in row["witness"].split():
        j, value = map(int, token.split("="))
        assert 0 <= j < (n + 1) * m and value == 1
        i, c = divmod(j, m)
        if i:
            assert xs[i-1] == -1
            xs[i-1] = c
        else:
            assert c not in active
            active.add(c)
    assert set(xs) <= active and len(active) == row["objective"]
    assert all(xs[a] != xs[b] for a, b in edges)
    assert e.get("variant") != "side" or xs[0] != 0
    return tuple(xs)


def check_graph(suite, e, path, batch, *, guarded=False):
    # Replay the original four starts on the matched control, without running
    # the previous round's post-hoc maximum clique diagnostic.
    base = [r for r in batch if r["arm"] in "AM"]
    decision = check_attempts("control", e, path, base)
    decision["suite"] = suite
    seed = [int(i)-1 for i in decision["vertices"].split()]
    first = next(r for r in batch if r["arm"] == "M")
    edges = get_edges(e, path)
    retry = None if first["early"] else replay_chain(e, path)
    proven, records = set(), {}
    for r in batch:
        arm = r["arm"]
        if arm in "AM":
            assert not any(r[k] for k in EXTRA)
            continue
        assert r["status"] != "INFEASIBLE" and r["sense"] == "min"
        assert r["bound"] is None or r["bound"] <= e["details"]["ub_value"]
        assert all(r[k] == first[k] for k in ("tries", "winner", "repairs", "retry_dt"))
        colors = witness(e, r, edges) if r["checked"] else None
        if r["checked"]:
            assert r["objective"] >= max(len(seed), e["details"]["lb_value"])
        if arm in "KX" and retry:
            for key, ref in (("kwinner", "winner"), ("ktries", "tries"), ("kswaps", "swaps")):
                assert r[key] == retry[ref], (e["name"], key, r[key], retry[ref])
            if retry["winner"]:
                assert colors == retry["chosen"]
        else:
            assert not any(r[k] for k in EXTRA[:5])
        if arm in "BX" and not first["early"] and not r["kwinner"]:
            assert r["initial"] == len(seed) <= r["lower"] <= e["details"]["ub_value"]
            assert 1 <= r["bound_nodes"] <= 512
            if r["lower"] > len(seed) and r["lower"] not in proven:
                excluded = check_bound(e, path, seed, r["lower"])
                assert excluded == list(range(len(seed), r["lower"]))
                proven.add(r["lower"])
            if r["early"]:
                assert r["found"] and r["objective"] == r["lower"]
            elif r["lower"] > len(seed):
                deferred = guarded and not r["found"] and r["lower"] < e["columns"]
                if deferred:
                    assert r["lb"] == 0
                    assert r["bound"] is not None and r["bound"] >= r["lower"]
                else:
                    assert r["lb"] >= r["lower"]
        else:
            assert not any(r[k] for k in EXTRA[5:])
        if first["early"]:
            assert r["early"] and first["witness"] == r["witness"]
        if r["kwinner"]:
            assert r["early"] and r["objective"] == len(seed)
        if r["early"]:
            assert first["early"] or r["kwinner"] or r["found"]
        record = {k: r[k] for k in ("early", "ktries", "kswaps", "kwinner",
                                     "initial", "lower", "bound_nodes", "found")}
        assert records.setdefault(arm, record) == record
        decision.update({arm + "_" + k: int(v) for k, v in record.items()})
    decision["excluded"] = " ".join(map(str, range(len(seed), max(proven, default=len(seed)))))
    return decision


def comparisons(suite, entries, index):
    for (name, seed, arm), r in sorted(index.items()):
        e = entries[name]
        for base in {"A": "", "M": "A", "K": "AM", "B": "AM", "X": "AMKB"}[arm]:
            if (name, seed, base) not in index:
                continue
            ref = index[name, seed, base]
            p = outcomes(ref, r)
            p.update(graph=e.get("graph", name), group=e.get("group", e["family"]),
                     variant=e.get("variant", ""), early=int(r["early"]),
                     same_counters=int(all(ref[k] == r[k] for k in SEARCH if k != "dtime")))
            for label, row in (("base", ref), ("test", r)):
                for k in ("primal_s", "primal_dt", "cut_s", "cut_dt", "rss_mib",
                          "branches", "scans", "early", *EXTRA):
                    p[label + "_" + k] = row[k]
            yield p


def summarize(out, pairs, decisions):
    groups = defaultdict(list)
    for p in pairs:
        strata = {"all", p["group"]}
        if p["variant"]:
            strata.add(p["variant"])
        if p["comparison"] == "X-M":
            strata.add("no_attempt" if not p["test_ktries"] else
                       "rescued" if p["early"] else "fallback")
        for s in strata:
            groups[p["suite"], s, p["comparison"]].append(p)
    result = []
    for key, data in sorted(groups.items()):
        m = metrics(key, data)
        for tag in ("base_", "test_"):
            for k in ("early", "scans", "ktries", "kswaps", "ktime", "kdt", "bound_nodes",
                      "found", "btime", "bdt"):
                m[tag+k] = sum(p[tag+k] for p in data)
            m[tag+"kempe_won"] = sum(bool(p[tag+"kwinner"]) for p in data)
            m[tag+"raised"] = sum(p[tag+"lower"] > p[tag+"initial"] for p in data)
            for t, event in (("ktime", "ktries"), ("btime", "bound_nodes")):
                times = [p[tag+t] for p in data if p[tag+event]]
                m[tag+t+"_median"] = median(times) if times else None
        result.append(m)
    csv_out(out / "metrics.csv", result)
    csv_out(out / "decisions.csv", decisions)
    csv_out(out / "pairs.csv", pairs)
    bad = [p for p in pairs if p["regression"]]
    if bad:
        csv_out(out / "regressions.csv", bad)
    else:
        (out / "regressions.csv").write_text(",".join(pairs[0]) + "\n")
    print(len(pairs), "pair comparisons,", len(bad), "regressions,", sum(
        p["comparison"] == "X-M" for p in bad), "from X vs M")


def archive_check(archive, suite, index):
    folder = "blind" if suite == "retry" else suite
    for ref in read(archive / folder / "results.jsonl"):
        if ref["arm"] != "M":
            continue
        name, seed = ref["name"], ref["seed"]
        row = index[name, seed, "M"]
        keys = (*SEARCH, "proto_sha256", "witness", "early", "scans", "lb", "winner", "repairs")
        diff = [k for k in keys if row[k] != ref[k]]
        if diff:
            yield dict(suite=suite, name=name, seed=seed, fields=" ".join(diff))


def first_sources():
    hashes = sources()
    patch = HERE / "frozen.patch"
    if not patch.is_file():
        return hashes
    files = [line[len("--- a/"):] for line in patch.read_text().splitlines()
             if line.startswith("--- a/")]
    with TemporaryDirectory() as tmp:
        for f in files:
            dest = Path(tmp) / f
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(ROOT / f, dest)
        subprocess.run(["patch", "-s", "-p1", "-i", str(patch)], cwd=tmp, check=True)
        return hashes | {f: digest(Path(tmp) / f) for f in files}


def validate(out, inputs):
    self_test()
    assert len(BLIND) == 79 and len({e["graph"] for e in BLIND}) == 36
    archive = HERE.parent / "coloring_retry/results"
    old = {r["name"]: r for s in ("blind", "slack", "prior", "fresh", "holdout", "screen")
           for r in read(archive / s / "results.jsonl") if r["seed"] == 1 and r["arm"] == "A"}
    assert len(old) == 571
    past = {r["proto_sha256"] for r in old.values()}
    assert not {e["sha256"] for e in BLIND} & {r["sha256"] for r in old.values()}
    hashes, signatures, protos = first_sources(), set(), set()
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
        annotate(folder, rows)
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
                    assert r["arm"] in "MKBX" and e["family"] == "color" and r["scans"] == 1
                if e["family"] != "color":
                    assert not r["early"] and not any(r[k] for k in EXTRA)
                data[name].append(r)
            fingerprint = batch[0]["proto_sha256"]
            if suite == "blind":
                assert name not in old and fingerprint not in past
                protos.add(fingerprint)
            else:
                assert fingerprint == old[name]["proto_sha256"]
            if e["family"] == "color":
                decisions.append(check_graph(suite, e, path, batch))
            elif path.suffix == ".bip" and any(r["checked"] for r in batch):
                model = parse_model(path)
                for r in batch:
                    if r["checked"]:
                        validate_witness(model, r)
                del model
        pairs.extend(comparisons(suite, entries, index))
        print(suite, len(index), "runs,", sum(r["checked"] for r in rows), "solutions,",
              sum(r["early"] for r in rows if r["arm"] == "X"), "early in X", flush=True)
    assert len(signatures) == 1 and len(protos) == len(BLIND) and len(data) == 650
    for name, batch in data.items():
        check_model(name, batch)
    if changes:
        csv_out(out / "archive_differences.csv", changes)
    print(len(changes), "M records changed relative to the H+++ archive")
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
