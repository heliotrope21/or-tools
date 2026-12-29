"""Check costed bans separately from the initial blind results."""
import argparse
from collections import defaultdict, Counter
import json
from pathlib import Path

from revision import HERE, ROOT, PLAN, cases, path_for, sources, digest
from run_expand import binaries, measure
from evaluate import PA, EXTRA, summary, grouped, comparison_summary, frozen_sources
from native_report import SEARCH, check_model
from report import csv_out, read, outcomes, parse_model, validate_witness
from check_bip import verify_certificate
from check_mps import verify_mps
from timing import FIELDS
from adaptive_report import sgm


def paired(out, inputs):
    folder = out / "revised"
    hashes = sources()
    bins, rows, pairs, changes = [], [], [], []
    known, new = set(), set()
    index = {}
    for s, cfg in PLAN["suites"].items():
        info = json.loads((folder / s / "config.json").read_text())
        assert info["sources"] == hashes and info["modes"] == PLAN["arms"]
        assert all(info[k] == cfg[k] for k in cfg)
        assert info["suite"] == s and info["workers"] == 1 and info["seconds"] == 60
        bins.append(info["binaries"])
        part = read(folder / s / "results.jsonl")
        ix = {(r["name"], r["seed"], r["arm"]): r for r in part}
        assert len(ix) == len(part) and set(ix) == {
            (e["name"], t, a) for e in cases(s) for t in cfg["seeds"] for a in cfg["arms"]}
        if s != "side":
            past = json.loads((out / s / "config.json").read_text())
            assert past["sources"] == frozen_sources(past["sources"])
            assert past["seeds"] == cfg["seeds"] and past["dt"] == cfg["dt"]
            for r in read(out / s / "results.jsonl"):
                if r["arm"] in "AXY":
                    label = "V1" if r["arm"] == "Y" else r["arm"]
                    ix[r["name"], r["seed"], label] = dict(r, arm=label)
        counts = Counter()
        for e in cases(s):
            name = e["name"]
            path = path_for(s, e, inputs)
            assert digest(path) == e["sha256"]
            model = parse_model(path) if path.suffix == ".bip" else None
            batch = [r for k, r in ix.items() if k[0] == name]
            check_model(name, batch)
            for t in cfg["seeds"]:
                for a in cfg["arms"]:
                    r = ix[name, t, a]
                    assert r["suite"] == s and [r["mode"], r["mask"]] == PLAN["arms"][a]
                    measure.check_row(r, e["sha256"], 1)
                    assert not (r["adaptive_mode"] or r["native_lex"] or r["early"])
                    (new if s == "side" else known).add(r["proto_sha256"])
                    if r["pa_kind"]:
                        counts["certificates"] += 1
                        assert a in "YE" and bool(r["pa_sym"]) == bool(r["pa_group"])
                        if not model:
                            verify_mps(path, r)
                    else:
                        assert not any(r[k] for k in PA + EXTRA) and not r["pa_price"]
                    if model:
                        verify_certificate(e, path, r)
                        assert r["status"] != "INFEASIBLE"
                        assert r["bound"] is None or r["bound"] <= e["details"]["ub_value"]
                        if r["checked"]:
                            validate_witness(model, r)
                            counts["witnesses"] += 1
                    if r["pa_early"]:
                        counts["early"] += 1
                        assert r["checked"] and not (r["lp_iterations"] or r["conflicts"] or r["branches"])
                    rows.append(r)
                for a in (("X", "A", "E") if s == "side" else
                          ("X", "V1") if s == "prior" else ("X", "A", "V1")):
                    test, ref = ix[name, t, "Y"], ix[name, t, a]
                    p = outcomes(ref, test)
                    p.update(group=e.get("group"), variant=e.get("variant"),
                             fallback=int(test["pa_kind"] and not test["pa_early"]),
                             **{k: test[k] for k in PA + EXTRA})
                    if a == "V1" and not p["identical_search"]:
                        changes.append(p)
                    pairs.append(p)
                for a in "XY":
                    index[s, name, t, a] = ix[name, t, a]
        print(s, len(part), "runs", dict(counts))
    assert len(new) == 24 and not (new & known)
    assert all(x == bins[0] for x in bins)
    csv_out(folder / "arms.csv", grouped(rows, "arm", summary))
    csv_out(folder / "pairs.csv", pairs)
    csv_out(folder / "metrics.csv", grouped(pairs, "comparison", comparison_summary))
    csv_out(folder / "changed.csv", changes)
    print("pairs", len(pairs), "regressions",
          dict(Counter((p["suite"], p["comparison"]) for p in pairs if p["regression"])))
    print("search changes against first revision", dict(Counter(
        (p["suite"], p["family"], p["variant"]) for p in changes)))
    return index, bins[0]


def serial(out, inputs, index, build, expected):
    path = out / "revised/serial.jsonl"
    if build:
        assert binaries(build) == expected
    matched = []
    for s in ("blind", "side"):
        for i, e in enumerate(cases(s)):
            for seed in PLAN["suites"][s]["seeds"]:
                key = (s, e["name"], seed)
                if all(index[*key, a]["status"] == "OPTIMAL" for a in "XY"):
                    for a in ("XY" if (i + seed) % 2 else "YX"):
                        matched.append((key + (a,), e))
    if build:
        with path.open("x") as stream:
            for (s, name, seed, a), e in matched:
                r = measure.solve(build, path_for(s, e, inputs), e, s, seed, a, 2)
                print(json.dumps(r, allow_nan=False), file=stream, flush=True)
        assert binaries(build) == expected
    replayed = read(path)
    assert len(matched) == len(replayed)
    groups = defaultdict(list)
    for (key, e), r in zip(matched, replayed):
        ref = index[key]
        assert key == (r["suite"], r["name"], r["seed"], r["arm"])
        assert all(ref[k] == r[k] for k in FIELDS), key
        check_model(e["name"], [ref, r])
        candidate = index[*key[:3], "Y"]
        for label in ("all", e["family"], "early" if candidate["pa_early"] else "fallback"):
            groups[key[0], label, key[3]].append(r)
    stats = []
    for (s, label, a), data in sorted(groups.items()):
        stats.append(dict(suite=s, group=label, arm=a, n=len(data),
                          models=len({r["name"] for r in data}),
                          **{k: sgm(r[k] for r in data) for k in
                             ("first_solution_s", "solve_s", "wall_s", "dtime")}))
    csv_out(out / "revised/serial.csv", stats)
    print(len(matched), "serial runs with identical search, witnesses and certificates")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--replay-build", type=Path)
    args = ap.parse_args()
    ix, sig = paired(args.out, args.inputs.resolve())
    build = args.replay_build.resolve() if args.replay_build else None
    if build or (args.out / "revised/serial.jsonl").exists():
        serial(args.out, args.inputs.resolve(), ix, build, sig)
