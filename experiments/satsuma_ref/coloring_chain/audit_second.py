"""Audit the revised build, including the second untouched graph cohort."""
import argparse
from collections import defaultdict
from itertools import product
import json
from pathlib import Path

from run_chain import HERE, PLAN, ROOT, cases, digest, path_for, sources
from second import CHECK, REV, controls, hashes
from audit_chain import check_graph, check_row, comparisons, summarize
from trace_bound import annotate
from time_chain import FIELDS, summarize_serial
from native_report import check_model
from report import csv_out, outcomes, read


def keyed(rows):
    data = {(r["name"], r["seed"], r["arm"]): r for r in rows}
    assert len(data) == len(rows)
    return data


def audit(out, inputs, timings=True):
    rev = out / "revised"
    signatures, past, new_protos = set(), set(), set()
    rows = defaultdict(list)
    for name in ("blind", "check", "controls"):
        cfg = json.loads((rev / name / "config.json").read_text())
        signatures.add(tuple(sorted(cfg["binaries"].items())))
        assert cfg["sources"] == (sources() if name == "blind" else hashes())
        assert cfg["workers"] == 1 and cfg["seconds"] == 60
        if name == "blind":
            assert all(cfg[k] == v for k, v in PLAN["suites"]["blind"].items())
        else:
            assert cfg["protocol"] == REV
        for row in read(rev / name / "results.jsonl"):
            assert (row["suite"] == name if name != "controls" else
                    row["suite"] not in ("blind", "check"))
            rows[row["suite"]].append(row)
    assert len(signatures) == 1
    expected = {(s, e["name"], seed, a) for s, e, arms in controls(out)
                for seed, a in product(REV["seeds"], arms)}
    expected.update((s, e["name"], seed, a) for s, entries in
                    [("blind", cases("blind")), ("check", CHECK)]
                    for e in entries for seed, a in product(REV["seeds"], REV["arms"]))
    actual = [(s, r["name"], r["seed"], r["arm"]) for s, batch in rows.items() for r in batch]
    assert len(actual) == len(expected) and set(actual) == expected
    assert len(CHECK) == 32 and len({e["graph"] for e in CHECK}) == 16
    pairs, decisions, updates = [], [], []
    replaced = set()
    for suite in [*PLAN["suites"], "check"]:
        if suite == "check":
            entries, index = {e["name"]: e for e in CHECK}, {}
        else:
            entries = {e["name"]: e for e in cases(suite)}
            old = read(out / suite / "results.jsonl")
            annotate(out / suite, old)
            past.update(r["proto_sha256"] for r in old)
            index = keyed(old)
        changes = keyed(rows[suite])
        for key, r in changes.items():
            e = entries[r["name"]]
            check_row(e, r)
            assert r["scans"] <= 1
            if suite == "check":
                assert r["proto_sha256"] not in past
                new_protos.add(r["proto_sha256"])
            else:
                before = index[key]
                check_model(e["name"], [before, r])
                # Same graph evidence and work up to the LP insertion point.
                fields = ("ktries", "kwinner", "kswaps", "kdt", "initial", "lower",
                          "bound_nodes", "bdt", "found", "early", "scans")
                assert all(before[k] == r[k] for k in fields), (suite, key)
                if r["initial"] and r["lower"] > r["initial"] and not r["found"] and (
                        r["lower"] < e["columns"]):
                    assert before["lb"] == r["lower"] and r["lb"] == 0
                    updates.append(outcomes(before, r) | {"certified": r["lower"]})
                    replaced.add((suite, *key))
                else:
                    assert all(before[k] == r[k] for k in FIELDS), (suite, key)
            index[key] = r
        for name, e in entries.items():
            batch = [r for (n, seed, arm), r in index.items() if name == n]
            check_model(name, batch)
            if not any(n == name for n, _, _ in changes):
                continue
            path = (inputs / "chain-check-inputs" / e["file"] if suite == "check" else
                    path_for(suite, e, inputs))
            assert digest(path) == e["sha256"]
            decisions.append(check_graph(suite, e, path, batch, guarded=True))
        pairs.extend(comparisons(suite, entries, index))
        print(suite, len(changes), "fresh runs,", len(index)-len(changes), "retained", flush=True)
    assert len(new_protos) == 32
    csv_out(rev / "bound_changes.csv", updates)
    summarize(rev, pairs, decisions)
    print(len(expected), "new runs,", sum(r["checked"] for rs in rows.values() for r in rs),
          "solutions,", len(replaced), "deferred bounds,", len(past), "previous protos,",
          len(new_protos), "new protos")
    if timings:
        for suite in ("blind", "check"):
            summarize_serial(rev, suite)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    args = ap.parse_args()
    audit(args.out, args.inputs)
