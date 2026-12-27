"""Post-screen diagnostic: all 22 fresh graphs at 10 dt with seed 1."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path

from experiment import FRESH, digest, measure, sources

PLAN = dict(seeds=[1], dt=10, arms=["A", "H"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--models", type=Path, required=True)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    args = p.parse_args()
    cfg = json.loads((args.out / "fresh/config.json").read_text())
    if cfg["sources"] != sources():
        raise ValueError("Solver sources have changed")
    for f, sha in cfg["binaries"].items():
        folder = "lib" if f.startswith("lib") else "bin" if f == "holdout_runner" else ""
        if digest(args.build / folder / f) != sha:
            raise ValueError(f"Runner changed: {f}")
    out = args.out / "long_graphs"
    out.mkdir()
    cfg.update(PLAN, modes={k: measure.MODES[k] for k in PLAN["arms"]},
               suite="long_graphs", jobs=args.jobs, driver=digest(Path(__file__)))
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def run(i, e):
        path = args.models / e["file"]
        if digest(path) != e["sha256"]:
            raise ValueError(path)
        order = PLAN["arms"] if i % 2 == 0 else PLAN["arms"][::-1]
        return [measure.solve(args.build.resolve(), path, e, "long_graphs", 1, a, 10)
                for a in order]

    with (ThreadPoolExecutor(args.jobs) as pool,
          (out / "results.jsonl").open("x") as f):
        futures = [pool.submit(run, i, e) for i, e in enumerate(FRESH)]
        for i, task in enumerate(as_completed(futures), 1):
            results = task.result()
            for r in results:
                print(json.dumps(r, allow_nan=False), file=f, flush=True)
            print(i, results[0]["name"], [(r["arm"],r["status"]) for r in results], flush=True)


if __name__ == "__main__":
    main()
