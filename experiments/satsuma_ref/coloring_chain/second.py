"""Second unseen set and targeted rechecks after deferring partial bounds."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path

from run_chain import HERE, ROOT, PLAN, binaries, cases, digest, measure, path_for, sources
from report import read

REV = json.loads((HERE / "revision.json").read_text())
CHECK = json.loads((HERE / "check_manifest.json").read_text())
if digest(HERE / "check_manifest.json") != REV["manifest_sha256"] or REV["arms"] != PLAN["arms"]:
    raise ValueError("Unexpected second protocol")


def hashes():
    return sources() | {str(p.relative_to(ROOT)): digest(p) for p in
                        [HERE / f for f in ("second.py", "revision.json", "check_manifest.json",
                                            "prepare_check.py", "frozen.patch")]}


def controls(out):
    # Select probes by the presolve trace, never by their measured outcome.
    for suite in ("slack", "retry", "fresh", "holdout", "prior"):
        old = read(out / suite / "results.jsonl")
        for entry in cases(suite):
            arms = sorted({r["arm"] for r in old if r["name"] == entry["name"] and r["initial"]})
            if arms:
                yield suite, entry, arms


def run(kind, out, build, inputs, jobs):
    dest = out / "revised" / kind
    dest.mkdir(parents=True, exist_ok=False)
    entries = ([("check", e, list(REV["arms"])) for e in CHECK] if kind == "check" else
               list(controls(out)))
    info = dict(protocol=REV, sources=hashes(), binaries=binaries(build), workers=1, jobs=jobs,
                seconds=60, roster=[(s, e["name"], a) for s, e, a in entries])
    (dest / "config.json").write_text(json.dumps(info, indent=2) + "\n")

    def execute(i, suite, e, arms):
        path = (inputs / "chain-check-inputs" / e["file"] if suite == "check" else
                path_for(suite, e, inputs))
        if digest(path) != e["sha256"]:
            raise ValueError(path)
        rows = []
        for j, seed in enumerate(REV["seeds"]):
            shift = (i + j) % len(arms)
            for a in arms[shift:] + arms[:shift]:
                rows.append(measure.solve(build, path, e, suite, seed, a, REV["dt"]))
        return rows

    with ThreadPoolExecutor(jobs) as pool, (dest / "results.jsonl").open("x") as stream:
        tasks = [pool.submit(execute, i, *job) for i, job in enumerate(entries)]
        for n, task in enumerate(as_completed(tasks), 1):
            rows = task.result()
            for row in rows:
                print(json.dumps(row, allow_nan=False), file=stream)
            stream.flush()
            print(kind, n, len(tasks), rows[0]["name"], flush=True)
    if info["sources"] != hashes() or info["binaries"] != binaries(build):
        raise RuntimeError("Changed source or binary")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("kind", choices=["check", "controls"])
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--jobs", type=int, default=1)
    args = ap.parse_args()
    run(args.kind, args.out, args.build.resolve(), args.inputs.resolve(), args.jobs)
