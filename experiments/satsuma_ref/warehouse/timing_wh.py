"""Single-process replay. Keep budget-limited local runs separate from proofs."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from run_warehouse import HERE, ROOT, PLAN, sources, binaries, cases, path_for, measure, digest
from adaptive_report import sgm
from native_report import SEARCH, check_model
from report import csv_out, read


def compare(ref, r):
    check_model(ref["name"], [ref, r])
    keys = (*SEARCH, "name", "arm", "seed", "sha256", "witness",
            *(k for k in ref if k.startswith("wh_") and k != "wh_time"))
    for k in keys:
        assert r[k] == ref[k], (ref["name"], ref["arm"], k, ref[k], r[k])


def selected(out, suite):
    idx = {(r["name"], r["seed"], r["arm"]): r
           for r in read(out / suite / "results.jsonl")}
    plan = PLAN["suites"][suite]
    assert len(idx) == len(cases(suite)) * len(plan["arms"]) * len(plan["seeds"])
    for i, e in enumerate(cases(suite)):
        for j, seed in enumerate(plan["seeds"]):
            batch = {a: idx[e["name"], seed, a] for a in "YZS"}
            arms = "YZS"
            if suite != "local":
                if any(batch[a]["status"] != "OPTIMAL" for a in "ZS"):
                    continue
                if batch["Y"]["status"] != "OPTIMAL":
                    arms = "ZS"
            shift = (i + j) % len(arms)
            for a in arms[shift:] + arms[:shift]:
                yield e, batch[a]


def replay(out, b, inputs, suite):
    cfg = json.loads((out / suite / "config.json").read_text())
    assert cfg["binaries"] == binaries(b) and cfg["sources"] == sources()
    with (out / suite / "serial.jsonl").open("x") as stream:
        for e, ref in selected(out, suite):
            path = path_for(suite, e, inputs)
            assert digest(path) == e["sha256"]
            r = measure.solve(b, path, e, "serial", ref["seed"], ref["arm"], cfg["dt"])
            compare(ref, r)
            print(json.dumps(r, allow_nan=False), file=stream, flush=True)
    assert cfg["binaries"] == binaries(b) and cfg["sources"] == sources()


def summary(out, suite):
    batches = defaultdict(dict)
    groups = defaultdict(list)
    entries = list(selected(out, suite))
    replayed = read(out / suite / "serial.jsonl")
    for (e, ref), r in zip(entries, replayed, strict=True):
        assert r["suite"] == "serial"
        measure.check_row(r, e["sha256"], 1)
        compare(ref, r)
        batches[e["name"], r["seed"]][r["arm"]] = r
    indexed = {e["name"]: e for e in cases(suite)}
    for (name, seed), batch in batches.items():
        e = indexed[name]
        for a in ("Y", "Z"):
            if a not in batch:
                continue
            for label in ["all", e.get("group", name), e["family"]]:
                groups[label, "S-" + a].append((batch[a], batch["S"]))
    stats = []
    for (label, pair), rows in sorted(groups.items()):
        metric = dict(suite=suite, group=label, comparison=pair, pairs=len(rows),
                      models=len({a["name"] for a, b in rows}))
        for k in ("solve_s", "wall_s", "dtime", "wh_time", "wh_dt"):
            base, test = (sgm(p[i][k] for p in rows) for i in (0, 1))
            metric.update({k + "_ref": base, k + "_test": test,
                           k + "_ratio": base / test if base and test else None})
        stats.append(metric)
    csv_out(out / suite / "serial.csv", stats)
    print(suite, len(replayed), "serial runs with identical counters and witnesses", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("suite", choices=("local", "blind", "pairs"))
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if not args.check:
        replay(args.out, args.build.resolve(), args.inputs.resolve(), args.suite)
    summary(args.out, args.suite)
