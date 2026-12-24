"""Check complete rosters, input identities and cross-budget conclusions."""
import json
from pathlib import Path
import sys

from run import DATA, HERE, MANIFEST, digest, screening_roster
from summarize import IDENTITY, WITNESS, contradictions, load


def require(condition, label):
    if not condition:
        raise ValueError(label)


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results"
    manifest = DATA / "manifest.json"
    require(digest(manifest) == MANIFEST, "Unexpected manifest")
    items = {i["file"]: i for i in json.loads(manifest.read_text())["instances"]}
    require(len(items) == 200, "Unexpected fixed roster")
    for name, item in items.items():
        path = DATA / name
        require(path.stat().st_size == item["bytes"] and
                digest(path) == item["sha256"], name)
    print("Fixed files verified:", len(items), "bytes:", sum(i["bytes"] for i in items.values()))
    models, experiments, binaries = {}, {}, set()
    for suite in ("screen", "serial", "default", "followup", "noip"):
        folder = root / suite
        config = json.loads((folder / "config.json").read_text())
        binaries.add((config["commit"], config["binary"], config["manifest"]))
        require(config["manifest"] == MANIFEST, suite)
        path = folder / "results.jsonl"
        if suite == "screen":
            roster = screening_roster(items)
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            require([r["file"] for r in rows] == roster, suite)
            require(all(r["mode"] == "Ref" and r["seed"] == 1 for r in rows), suite)
        else:
            source = suite if suite in ("followup", "noip") else "subset"
            roster = (HERE / f"{source}.txt").read_text().splitlines()
            rows = [r for group in load(path).values() for r in group.values()]
        require(roster == config["files"], suite)
        for index, r in enumerate(rows):
            name = r["file"]
            require(r["sha256"] == items[name]["sha256"] and
                    r["bytes"] == items[name]["bytes"], name)
            identity = tuple(r[k] for k in IDENTITY)
            require(models.setdefault(name, identity) == identity, name)
            require(r["checked"] == (r["status"] in WITNESS), name)
            require(r["status"] in WITNESS | {"INFEASIBLE", "UNKNOWN"}, name)
            experiments[name, (suite, index)] = {r["mode"]: r}
        print(suite, "runs:", len(rows), "witnesses:", sum(r["checked"] for r in rows))
    require(len(binaries) == 1, "Multiple binaries or versions")
    # Reuse the optimality, infeasibility and bound checks across all suites.
    issues = contradictions(experiments)
    require(not issues, issues)
    print("Distinct CP inputs:", len(models), "runs:", len(experiments),
          "cross-suite contradictions:", len(issues))


if __name__ == "__main__":
    main()
