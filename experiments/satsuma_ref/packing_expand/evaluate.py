"""Validate frozen paired experiments and regenerate the comparison tables."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from run_expand import HERE, ROOT, PLAN, cases, sources, digest, path_for, measure
from check_bip import verify_certificate
from check_mps import verify_mps
from timing import summarize_serial
from native_report import SEARCH, check_model
from report import parse_model, validate_witness, csv_out, read, outcomes
from packing_assignment.audit import PA, grouped, arm_summary, comparison_summary

EXTRA = ("px_norm", "px_tries", "px_moves", "px_repaired", "px_rounds",
         "px_slots", "px_skip", "px_cap")
COMPARISONS = {"blind": ("AX", "AY", "XE", "XR", "XD", "XY", "ER", "ED", "EY",
                         "RY", "DY"), "prior": ("XY",), "screen": ("AX", "AY", "XY")}


def frozen_sources(expected):
    hashes = sources()
    if expected == hashes:
        return hashes
    # The initial trial predated support for costed forbidden cells.
    # Reconstruct only the two affected files, outside the checkout.
    with TemporaryDirectory() as work:
        paths = (Path("ortools/sat/packing_assignment.cc"),
                 (HERE / "check_bip.py").relative_to(ROOT))
        for rel in paths:
            target = Path(work) / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, target)
        subprocess.run(["patch", "-s", "-p1", "-i", str(HERE / "blind.patch")],
                       cwd=work, check=True)
        for rel in paths:
            hashes[str(rel)] = digest(Path(work) / rel)
    return hashes


def validate(out, inputs, suite):
    plan = PLAN["suites"][suite]
    cfg = json.loads((out / suite / "config.json").read_text())
    assert cfg["sources"] == frozen_sources(cfg["sources"]) and cfg["modes"] == PLAN["arms"]
    assert cfg["workers"] == 1 and cfg["seconds"] == 60 and cfg["suite"] == suite
    assert all(cfg[k] == v for k, v in plan.items())
    roster = {e["name"]: e for e in cases(suite)}
    expected = {"blind": 52, "prior": 48, "screen": 198}
    assert len(roster) == expected[suite]
    by_name = defaultdict(list)
    for r in read(out / suite / "results.jsonl"):
        by_name[r["name"]].append(r)
    assert set(by_name) == set(roster)
    history = {}
    if suite != "blind":
        directory = "blind" if suite == "prior" else "screen"
        history = {(r["name"], r["seed"], r["arm"]): r for r in read(
            HERE.parent / "packing_assignment/results" / directory / "results.jsonl")}
    rows, pairs = [], []
    counts = Counter()
    for name, e in roster.items():
        batch = by_name[name]
        check_model(name, batch)
        index = {(r["seed"], r["arm"]): r for r in batch}
        assert len(index) == len(batch) and set(index) == {
            (s, a) for s in plan["seeds"] for a in plan["arms"]}
        path = path_for(suite, e, inputs)
        assert digest(path) == e["sha256"]
        model = parse_model(path) if path.suffix == ".bip" else None
        for (seed, a), r in index.items():
            measure.check_row(r, e["sha256"], 1)
            assert r["suite"] == suite and r["family"] == e["family"]
            assert [r["mode"], r["mask"]] == PLAN["arms"][a]
            assert not (r["native_lex"] or r["adaptive_mode"] or r["scans"] or r["early"])
            assert a in "ERDY" or not r["px_norm"]
            assert a in "RY" or not r["px_tries"]
            assert a in "DY" or (not r["px_skip"] and
                                (not r["px_slots"] or r["px_slots"] <= e["columns"]))
            assert not r["px_repaired"] or (r["px_tries"] and r["pa_early"])
            if history and a in "AX":
                old = history[name, seed, a]
                assert old["proto_sha256"] == r["proto_sha256"]
                counts["historical_pairs"] += 1
                counts["same_search"] += all(r[k] == old[k] for k in SEARCH)
            if not r["pa_kind"]:
                assert not any(r[k] for k in PA + EXTRA) and not r["pa_price"]
            else:
                assert a != "A" and r["pa_bounds"] and r["pa_nodes"] <= 1024
                assert bool(r["pa_sym"]) == bool(r["pa_group"])
                assert 0 <= r["px_rounds"] <= 32 and r["px_tries"] <= 4
                counts["probe"] += 1
            if model:
                assert r["status"] != "INFEASIBLE"
                assert r["bound"] is None or r["bound"] <= e["details"]["ub_value"]
                if r["checked"]:
                    validate_witness(model, r)
                    counts["checked_witness"] += 1
                verify_certificate(e, path, r)
            elif r["pa_kind"]:
                verify_mps(path, r)
            if r["pa_early"]:
                counts["early"] += 1
                assert r["checked"] and not (r["conflicts"] or r["branches"] or r["lp_iterations"])
            rows.append(r)
        for seed in plan["seeds"]:
            for a, b in COMPARISONS[suite]:
                base, test = index[seed, a], index[seed, b]
                p = outcomes(base, test)
                p["fallback"] = int(test["pa_kind"] and not test["pa_early"])
                p.update(group=e.get("group"), variant=e.get("variant"), sense=test["sense"],
                         **{k: test[k] for k in PA + EXTRA})
                pairs.append(p)
    print(suite, len(rows), "runs", dict(counts))
    return rows, pairs, cfg["binaries"]


def summary(key, rows):
    stats = arm_summary(key, rows)
    for k in EXTRA[:-1]:
        stats[k] = sum(r[k] for r in rows)
    return stats


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--inputs", type=Path, default=ROOT / "build")
    parser.add_argument("--serial", action="store_true")
    args = parser.parse_args()
    out = args.out
    rows, pairs, binaries = [], [], []
    for s in PLAN["suites"]:
        rs, ps, hashes = validate(out, args.inputs.resolve(), s)
        rows.extend(rs)
        pairs.extend(ps)
        binaries.append(hashes)
    assert all(b == binaries[0] for b in binaries)
    new = {r["proto_sha256"] for r in rows if r["suite"] == "blind"}
    assert len(new) == 52 and not new & {
        r["proto_sha256"] for r in rows if r["suite"] != "blind"}
    csv_out(out / "arms.csv", grouped(rows, "arm", summary))
    entries = {e["name"]: e for e in cases("blind")}
    for field in ("group", "variant", "source"):
        def label(r):
            title = entries[r["name"]][field]
            return "or_library" if field == "source" and title != "synthetic" else title
        data = [dict(r, family=label(r)) for r in rows if r["suite"] == "blind"]
        csv_out(out / (field + ".csv"), grouped(data, "arm", summary))
    csv_out(out / "pairs.csv", pairs)
    csv_out(out / "metrics.csv", grouped(pairs, "comparison", comparison_summary))
    failed = [p for p in pairs if p["regression"]]
    if failed:
        csv_out(out / "regressions.csv", failed)
    else:
        (out / "regressions.csv").write_text(",".join(pairs[0]) + "\n")
    print("pairs", len(pairs), "regressions",
          dict(Counter((p["suite"], p["comparison"]) for p in failed)))
    if args.serial:
        summarize_serial(out)


if __name__ == "__main__":
    main()
