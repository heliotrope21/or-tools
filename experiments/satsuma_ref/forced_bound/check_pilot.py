"""Compare the exploratory H+ build to the original, frozen comparisons."""
import argparse
import json
from pathlib import Path
import sys

import validate
import pilot
from experiment import HERE, ROOT, digest, input_path, sources
from native_report import check_model
from report import csv_out, outcomes, parse_model, read, summarize, validate_witness


def main():
    if not __debug__:
        sys.exit("Run with assertions enabled")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=HERE / "results")
    p.add_argument("--raw", type=Path, default=ROOT / "build/forced-raw")
    p.add_argument("--models", type=Path, default=ROOT / "build/forced-models")
    p.add_argument("--previous", type=Path, default=ROOT / "build/h-old-inputs")
    args = p.parse_args()
    out = args.out / "pilot"
    cfg = json.loads((out / "config.json").read_text())
    assert cfg["sources"] == sources() and cfg["experiment"] == pilot.hashes()
    assert cfg["seconds"] == 60 and cfg["workers"] == 1
    runs = read(out / "results.jsonl")
    index = {(r["suite"], r["name"], r["seed"]):r for r in runs}
    expected = {(suite, e["name"], s) for suite, (entries, seeds, _) in pilot.plan().items()
                for e in entries for s in seeds}
    assert len(index) == len(runs) and index.keys() == expected
    pairs, metrics = [], []
    for suite, (entries, seeds, dt) in pilot.plan().items():
        assert cfg["suites"][suite] == dict(names=[e["name"] for e in entries], seeds=seeds, dt=dt)
        prior = read(args.out / suite / "results.jsonl")
        base = {(r["name"], r["seed"], r["arm"]):r for r in prior}
        labels = ["A", "H", "B", "GL"] if suite == "fresh" else ["A", "H"]
        for e in entries:
            name = e["name"]
            data = [index[suite, name, s] for s in seeds]
            check_model(name, data + [r for r in prior if r["name"] == name])
            path = input_path("holdout" if suite == "holdout" else "fresh",
                              e, args.models, args.previous)
            assert digest(path) == e["sha256"]
            if suite != "holdout":
                validate.check_new_graph(e, data, args.raw)
            elif any(r["checked"] for r in data):
                model = parse_model(path)
                for r in data:
                    if r["checked"]:
                        validate_witness(model, r)
                del model
            for r in data:
                assert r["arm"] == "H+" and r["mode"] == "Hybrid" and r["mask"] == 8
                validate.check_arm(dict(r, arm="H"), e)
                assert not r["primal"] or r["lb"] == e["columns"]
                assert any(s.startswith("[ColoringCuts]") and
                           s.endswith(" primal=" + str(int(r["primal"]))) for s in r["events"])
                for label in labels:
                    ref = base[name, r["seed"], label]
                    pair = outcomes(ref, r)
                    pair.update(primal=int(r["primal"]), cut_s=r["cut_s"], cut_dt=r["cut_dt"],
                                rss_mib=r["rss_mib"])
                    pairs.append(pair)
        for label in labels:
            key = (suite, "color", "H+-" + label)
            group = [p for p in pairs if p["suite"] == suite and p["comparison"] == key[2]]
            summary = summarize(key, group)
            summary["primal"] = sum(p["primal"] for p in group)
            summary["rss_mib_max"] = max(p["rss_mib"] for p in group)
            summary["cut_s"] = sum(p["cut_s"] for p in group)
            metrics.append(summary)
    csv_out(out / "pairs.csv", pairs)
    csv_out(out / "metrics.csv", metrics)
    print(len(runs), "H+ runs,", len(pairs), "pairs,", sum(r["primal"] for r in runs),
          "accepted hints,", sum(r["checked"] for r in runs), "solutions replayed")


if __name__ == "__main__":
    main()
