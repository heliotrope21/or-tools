"""Exercise acceptance and rejection of experimental complete hints."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile


def triangle(path, colors, reject, isolated):
    n = 3 + int(isolated)
    m = colors
    rows = []

    def x(i, j):
        return (i + 1) * m + j

    for i in range(n):
        rows.append(("E", 1, [(x(i, j), 1) for j in range(m)]))
    for i, k in [(0, 1), (0, 2), (1, 2)]:
        for j in range(m):
            rows.append(("L", 0, [(x(i, j), 1), (x(k, j), 1), (j, -1)]))
    if reject:
        # The first candidate chooses 0,1,2. Forbid that pair of choices
        # without changing the activation graph. Other colorings survive.
        rows.append(("L", 1, [(x(0, 0), 1), (x(1, 1), 1)]))
    with path.open("w") as f:
        print((n + 1) * m, len(rows), 0, file=f)
        print(*([1] * ((n + 1) * m)), file=f)
        print(*([1] * m + [0] * (n * m)), file=f)
        for op, rhs, terms in rows:
            print(op, rhs, len(terms), *(v for t in terms for v in t), file=f)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, required=True)
    args = p.parse_args()
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(args.build.resolve() / "lib")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "trial.bip"
        for m, reject, isolated, expected in [(3, False, False, 1), (3, True, False, 0),
                                              (3, False, True, 1), (4, False, False, 0),
                                              (2, False, False, 0)]:
            triangle(path, m, reject, isolated)
            cmd = [args.build / "bin/holdout_runner", path, "Hybrid", "1", "1",
                   "2", "60", "--trace", "--color=8"]
            job = subprocess.run(cmd, env=env, capture_output=True, text=True, check=True)
            result = json.loads(job.stdout)
            status = "INFEASIBLE" if m == 2 else "OPTIMAL"
            valid = result["status"] == status and (m == 2 or result["objective"] == 3)
            if not valid or f" primal={expected}\n" not in job.stderr:
                raise ValueError(job.stderr[-2000:])
            print(m, "forbidden pair" if reject else "ordinary", "isolated", isolated,
                  "hint", expected, status)


if __name__ == "__main__":
    main()
