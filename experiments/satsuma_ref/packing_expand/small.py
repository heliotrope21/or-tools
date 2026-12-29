"""Differential check against full enumeration on shuffled tiny instances."""
import argparse
from collections import Counter
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from run_expand import ROOT, digest, measure
from small_check import instance
from native_report import check_model
from report import parse_model, validate_witness


def encode(path, family, variant):
    # Build from the shuffled tiny models with known exhaustive optima.
    ub, cost, rows, nrows = parse_model(path)
    if variant == "order":
        bins = [i for i, c in enumerate(cost) if c]
        for i, j in zip(bins, bins[1:]):
            rows.append(("G", 0, [(i, 1), (j, -1)]))
    with path.open("w") as stream:
        converted = []
        for tag, rhs, terms in rows:
            if variant == "reverse":
                tag = "E" if tag == "E" else "G"
                terms = [(i, -c) for i, c in terms]
                rhs = -rhs
            elif variant == "slack" and tag == "L" and len(terms) > 2:
                tag = "E"
                upper = rhs - sum(c * ub[i] for i, c in terms if c < 0)
                terms.insert(1, (len(ub), 1))
                ub.append(upper)
                cost.append(0)
            converted.append((tag, rhs, terms))
        print(len(ub), len(converted), 0, file=stream)
        print(*ub, file=stream)
        print(*cost, file=stream)
        for tag, rhs, terms in converted:
            print(tag, rhs, len(terms), *(x for t in terms for x in t), file=stream)


def check(build):
    rng = Random(845621)
    stats = Counter()
    with TemporaryDirectory() as tmp:
        for family in ("packing", "load", "gap", "twins", "matching"):
            for k in range(16):
                variant = ("base", "reverse", "slack", "order" if family == "packing" else "reverse")[k % 4]
                path = Path(tmp) / f"{family}-{k}.bip"
                value, unit = instance(rng, family, k, path)
                encode(path, family, variant)
                entry = dict(name=path.stem, family=family, file=path.name, sha256=digest(path))
                rows = [measure.solve(build, path, entry, "tiny", 1, a, 2) for a in "AXY"]
                check_model(path.name, rows)
                stats["infeasible" if value is None else "optimal"] += 1
                for r in rows:
                    assert r["status"] == ("OPTIMAL" if value is not None else "INFEASIBLE")
                    assert r["objective"] == r["bound"] == value
                    if r["checked"]:
                        validate_witness(parse_model(path), r)
                        if r["pa_kind"]:
                            assert unit * r["pa_bound"] <= value
                    if r["pa_early"]:
                        assert unit * r["pa_bound"] == value
                        stats["early_" + r["arm"]] += 1
                    if r["pa_kind"] and r["arm"] == "Y":
                        stats[variant] += 1
    print("80 enumerated models, 240 solves", dict(stats))


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    check(parser.parse_args().build.resolve())
