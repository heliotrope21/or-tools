"""Run the original no-ip speedup case to proof in serial processes."""
import argparse
import json
from pathlib import Path
import sys

from measure import DATA, HERE, NOIP, digest, plan, solve, sources

ARMS = ["A", "G", "GL"]
SEEDS = [1, 2, 3]
DT = 40


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="Same results root as screen")
    args = parser.parse_args()
    build = args.build.resolve()
    cfg = json.loads((args.out / "screen/config.json").read_text())
    if cfg["sources"] != sources() or any(
            digest(build / ("bin" if f == "holdout_runner" else "lib" if f.startswith("lib") else "") / f) != sha
            for f, sha in cfg["binaries"].items()):
        sys.exit("Build differs from screen")
    e = next(r for r in plan("focus")[0] if r["name"] == NOIP[0])
    path = DATA / e["file"]
    if digest(path) != e["sha256"]:
        sys.exit("Input changed")
    folder = args.out / "proof"
    folder.mkdir()
    cfg.update(suite="proof", jobs=1, seeds=SEEDS, dt=DT, arms={e["name"]: ARMS},
               driver=digest(HERE / "proof.py"))
    (folder / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")
    with (folder / "results.jsonl").open("x") as stream:
        for i, seed in enumerate(SEEDS):
            for arm in ARMS[i:] + ARMS[:i]:
                r = solve(build, path, e, "proof", seed, arm, DT)
                print(json.dumps(r, allow_nan=False), file=stream, flush=True)
                print(seed, arm, r["status"], r["wall_s"], r["dtime"], flush=True)


if __name__ == "__main__":
    main()
