"""Supplement for costed forbidden cells. Re-run Y on all previously tested inputs."""
import json
from pathlib import Path

import run_expand as original
from run_expand import HERE, ROOT, digest

SIDE_SHA = "bf50ee8a0e28e003cccce2eaf150ce78e07a52da36f784468802bcdf9be39022"
assert digest(HERE / "side_manifest.json") == SIDE_SHA
SIDE = json.loads((HERE / "side_manifest.json").read_text())
PLAN = dict(original.PLAN, suites={
    **{k: dict(v, arms=["Y"]) for k, v in original.PLAN["suites"].items()},
    "side": dict(arms=list("AXEY"), dt=2, seeds=[1, 2, 3])})
pristine = original.sources
roster = original.cases
input_path = original.path_for


def sources():
    return pristine() | {str(p.relative_to(ROOT)): digest(p) for p in (
        Path(__file__).resolve(), HERE / "side_manifest.json", HERE / "side_inputs.py")}


def cases(s):
    return SIDE if s == "side" else roster(s)


def path_for(s, e, base):
    if s == "side":
        return base / "pack2-side" / e["file"]
    return input_path(s, e, base)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    original.PLAN = PLAN
    original.cases = cases
    original.path_for = path_for
    original.sources = sources
    original.main()
