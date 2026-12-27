"""Verify the frozen public data and rebuild only the two BIP cohorts."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

import prepare
import models
import density

HERE = Path(__file__).resolve().parent
HOLDOUT = HERE.parent / "holdout"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", required=True, type=Path)
    parser.add_argument("--models", required=True, type=Path)
    parser.add_argument("--download", action="store_true",
                        help="Download missing public COLOR graphs from CMU")
    parser.add_argument("--previous", type=Path,
                        help="Also reconstruct the earlier 46 controls in a separate directory")
    args = parser.parse_args()
    entries = json.loads((HERE / "manifest.json").read_text())
    if [e["name"] for e in entries] != list(prepare.GRAPHS):
        raise ValueError("Wrong public graph cohort")
    if args.download:
        args.raw.mkdir(parents=True, exist_ok=True)
    for e in entries:
        filename = e["name"] + ".col"
        path = args.raw / filename
        if args.download and not path.exists():
            with urlopen(models.COLOR + filename, timeout=60) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != e["source_sha256"]:
                raise ValueError(f"Public file changed: {filename}")
            with path.open("xb") as f:
                f.write(data)
        if models.digest(path) != e["source_sha256"]:
            raise ValueError(f"Wrong raw file: {filename}")
    if prepare.create(args.raw, args.models) != entries:
        raise ValueError("Fresh model or certificates changed")
    print("Verified 22 public graphs, certificates and BIP models")
    if args.previous is None:
        return
    prior = json.loads((HOLDOUT / "manifest.json").read_text())
    extra = json.loads((HOLDOUT / "results/density/config.json").read_text())
    if models.create(args.previous) != prior or density.prepare(args.previous) != extra["entries"]:
        raise ValueError("Previous control cohort changed")
    print("Verified 46 earlier controls")


if __name__ == "__main__":
    main()
