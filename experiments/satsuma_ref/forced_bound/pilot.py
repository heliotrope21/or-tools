"""Follow-up only: try a checked primal hint in the isolated H+ build."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import platform
import re

from experiment import HERE, FRESH, PROTOCOL, digest, input_path, measure, schedule, sources

SOURCE_FILES = ("instrument.py", "primal.h", "primal.cmake", "pilot.py")
measure.MODES["H+"] = measure.MODES["H"]


def plan():
    old = [e for e in schedule("holdout")[0] if e["family"] == "color"]
    return {"fresh": (FRESH, [1, 2, 3], 2), "holdout": (old, [1, 2, 3], 2),
            "long_graphs": (FRESH, [1], 10)}


def hashes():
    return {f: digest(HERE / f) for f in SOURCE_FILES}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--models", type=Path, required=True)
    p.add_argument("--previous", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=3)
    args = p.parse_args()
    build = args.build.resolve()
    out = args.out / "pilot"
    out.mkdir(exist_ok=False, parents=True)
    ext = "dylib" if platform.system() == "Darwin" else "so"
    files = (build / "bin/holdout_runner", build / f"lib/libortools_core.{ext}",
             build / "coloring_primal.cc")
    config = dict(sources=sources(), experiment=hashes(), jobs=args.jobs,
                  workers=PROTOCOL["workers"], seconds=PROTOCOL["seconds"],
                  binaries={f.name: digest(f) for f in files},
                  suites={k: dict(names=[e["name"] for e in es], seeds=seeds, dt=dt)
                          for k, (es, seeds, dt) in plan().items()})
    (out / "config.json").write_text(json.dumps(config, indent=2) + "\n")

    def test(suite, e, seeds, dt):
        path = input_path("fresh" if suite == "long_graphs" else suite, e,
                          args.models, args.previous)
        if digest(path) != e["sha256"]:
            raise ValueError(path)
        batch = []
        for seed in seeds:
            r = measure.solve(build, path, e, suite, seed, "H+", dt)
            event = next(s for s in r["events"] if s.startswith("[ColoringCuts]"))
            flag = re.search(r" primal=([01])$", event)
            if not flag:
                raise ValueError("Expected the isolated H+ library")
            r["primal"] = flag[1] == "1"
            batch.append(r)
        return batch

    with (ThreadPoolExecutor(args.jobs) as pool, (out / "results.jsonl").open("x") as f):
        jobs = [pool.submit(test, suite, e, seeds, dt)
                for suite, (entries, seeds, dt) in plan().items() for e in entries]
        for i, job in enumerate(as_completed(jobs), 1):
            rows = job.result()
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=f)
            f.flush()
            print(i, rows[0]["suite"], rows[0]["name"], rows[0]["primal"],
                  [r["status"] for r in rows], flush=True)


if __name__ == "__main__":
    main()
