"""Graph ablation: keep only the projected global certificate."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path

from bench import HERE, CASES, run, fingerprint, digest


def prepare(folder, entry):
    path = folder / entry["file"]
    assert digest(path) == entry["sha256"]
    lines = path.read_text().splitlines()
    n, main, extra = map(int, lines[0].split())
    assert len(lines) == 3 + main + extra
    global_cut = lines[-1].split()
    assert global_cut[:3] == ["G", str(entry["details"]["lb_value"]), str(entry["columns"])]
    assert list(map(int, global_cut[3::2])) == list(range(entry["columns"]))
    assert set(global_cut[4::2]) == {"1"}
    path = folder / "global" / entry["file"]
    lines[0] = f"{n} {main} 1"
    path.write_text("\n".join(lines[:3+main] + [lines[-1]]) + "\n")
    return dict(entry, sha256=digest(path), cuts=1)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    p.add_argument("--models", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    out = args.out
    (args.models / "global").mkdir(exist_ok=True)
    out.mkdir(exist_ok=False)
    density = json.loads((out.parent / "density/config.json").read_text())
    entries = [prepare(args.models, e) for e in CASES + density["entries"] if e["family"] == "color"]
    assert len(entries) == 16
    cfg = dict(entries=entries, driver=digest(Path(__file__)), sources=fingerprint(),
               runner=digest(args.build / "bin/holdout_runner"), dt=2, seconds=60,
               seeds=[1, 2, 3], arms=["FB", "GB"], workers=1, jobs=4)
    assert cfg["runner"] == density["runner"]
    (out / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def trial(index, entry):
        rows = []
        for s in cfg["seeds"]:
            for arm in (["FL", "GL"] if (index+s) % 2 else ["GL", "FL"]):
                row = run(args.build, args.models / "global" / entry["file"], entry, "global", s, arm, 2, 60)
                rows.append(dict(row, arm=arm[0]+"B"))
        return rows

    with ThreadPoolExecutor(4) as pool, (out / "results.jsonl").open("x") as f:
        jobs = [pool.submit(trial, i, e) for i, e in enumerate(entries)]
        for job in as_completed(jobs):
            batch = job.result()
            for row in batch:
                print(json.dumps(row, allow_nan=False), file=f, flush=True)
            print(batch[0]["name"], sum(r["fallback"] for r in batch), flush=True)


if __name__ == "__main__":
    main()
