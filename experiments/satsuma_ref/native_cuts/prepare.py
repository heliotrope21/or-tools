"""Reconstruct independent BIP inputs and check the new rows coefficient by coefficient."""
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess

from measure import CASES, DENSITY, digest
import density
import models


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    folder = args.models
    if folder.exists() and any(folder.iterdir()):
        parser.error("Use an empty directory for the reconstructed BIP files")
    entries = models.create(folder)
    extra = density.prepare(folder)
    if entries != CASES or extra != json.loads(DENSITY.read_text())["entries"]:
        raise ValueError("Independent cases or input hashes changed")
    paths = []
    for e in entries + extra:
        if e["family"] == "color":
            path = folder / e["file"]
            if digest(path) != e["sha256"]:
                raise ValueError(path)
            paths.append(path)
    env = os.environ.copy()
    if platform.system() == "Darwin":
        env["DYLD_LIBRARY_PATH"] = str(args.build.resolve() / "lib")
    result = subprocess.check_output([args.build / "bin/validate_rows", *paths], env=env)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "rows.csv").write_bytes(result)


if __name__ == "__main__":
    main()
