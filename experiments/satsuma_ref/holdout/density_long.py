"""Follow up all G activations in the DSJC125 series without changing G."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from bench import run, fingerprint, digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    folder = args.out
    config = json.loads((folder / "config.json").read_text())
    if (fingerprint() != config["sources"] or
            digest(args.build / "bin/holdout_runner") != config["runner"]):
        raise ValueError("Changed sources or runner")
    active = set()
    for r in map(json.loads, (folder / "results.jsonl").read_text().splitlines()):
        if r["fallback"]:
            active.add((r["name"], r["strong"]))

    def solve(job):
        e, seed = job
        path = args.models / e["file"]
        assert digest(path) == e["sha256"]
        arms = []
        if (e["name"], False) in active:
            arms.extend(["F", "G"])
        if (e["name"], True) in active:
            arms.extend(["FL", "GL"])
        if not arms:
            return []
        k = (seed - 1) % len(arms)
        rows = []
        for label in arms[k:] + arms[:k]:
            row = run(args.build, path, e, "density_long", seed, label, 10, 120)
            print(e["name"], seed, label, row["status"], row["objective"], row["bound"], flush=True)
            rows.append(row)
        return rows

    with ThreadPoolExecutor(3) as pool, (folder / "long.jsonl").open("x") as f:
        for batch in pool.map(solve, [(e, s) for e in config["entries"] for s in config["seeds"]]):
            for row in batch:
                print(json.dumps(row, allow_nan=False), file=f, flush=True)


if __name__ == "__main__":
    main()
