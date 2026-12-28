"""Replay both slack arms after the normalized-copy correctness fix."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path

from trial import HERE, LARGE_BYTES, PLAN, ROOT, binaries, cases, digest, measure, path_for, sources
from report import read


def recheck(args):
    b = args.build.resolve()
    out = args.out / "normalized"
    out.mkdir(exist_ok=False)
    info = dict(binaries=binaries(b), sources=sources(), jobs=args.jobs)
    (out / "config.json").write_text(json.dumps(info, indent=2) + "\n")
    for suite, plan in PLAN["suites"].items():
        prior = read(args.out / suite / "results.jsonl")
        index = {(r["name"], r["seed"], r["arm"]): r for r in prior}
        arms = [a for a in plan["arms"] if a in ("Q", "S")]

        def run(e):
            path = path_for(suite, e, args.inputs.resolve())
            if digest(path) != e["sha256"]:
                raise ValueError(f"Changed input {path}")
            results = []
            for seed in plan["seeds"]:
                for arm in arms:
                    ref = index[e["name"], seed, arm]
                    r = measure.solve(b, path, e, suite, seed, arm, plan["dt"])
                    if ref["proto_sha256"] != r["proto_sha256"]:
                        raise ValueError("Changed CP model")
                    results.append(r)
            return results

        count = 1 if suite in ("proof", "focus") else args.jobs
        split = suite == "screen" and count > 1
        with (ThreadPoolExecutor(count - int(split)) as pool, ThreadPoolExecutor(1) as large,
              (out / (suite + ".jsonl")).open("x") as stream):
            jobs = [(large if split and e.get("bytes", 0) >= LARGE_BYTES else pool).submit(run, e)
                    for e in cases(suite)]
            for i, job in enumerate(as_completed(jobs), 1):
                for r in job.result():
                    print(json.dumps(r, allow_nan=False), file=stream)
                stream.flush()
                if i % 20 == 0 or i == len(jobs):
                    print(suite, i, len(jobs), flush=True)
    if binaries(b) != info["binaries"] or sources() != info["sources"]:
        raise RuntimeError("Build or sources changed")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--jobs", type=int, default=6)
    recheck(ap.parse_args())
