"""Independent integral oracles and witness checks for the two small suites.

Run once before auditing the results. No solver library, search output or
incumbent participates in the computation of the two optimum values.
"""
from collections import Counter
import json
from math import prod
from pathlib import Path
import sys

# Several earlier suites prepend their own prepare.py to the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from warehouse.check_small import calculate, check_choice, exact_relaxation
from warehouse.prepare import HERE, ROOT, digest, encode

CACHE = ROOT / "build/wh-oracle.json"


def entries():
    for filename, count in (("manifest.json", 48), ("sym_manifest.json", 16)):
        rows = json.loads((HERE / filename).read_text())
        if len(rows) != count:
            raise ValueError(f"Wrong input count in {filename}")
        for e in rows:
            raw, size, constraints = encode(e["family"], e["variant"], e["details"])
            if (digest(raw) != e["sha256"] or size != e["variables"] or
                    constraints != e["main_rows"]):
                raise ValueError(f"Model changed for {e['name']}")
            yield e


def side_optimum(e):
    """Solve x0 != x1 as a union of disjoint restricted-cost problems."""
    d = e["details"]
    costs = d["costs"]
    # Every forbidden edge increases even the unconstrained row-minimum
    # bound above the value of a known feasible solution of the union.
    penalty = d["ub_value"] + 1 - sum(map(min, costs))
    best = d["ub_value"] + 1
    for j in range(e["columns"]):
        rows = [row.copy() for row in costs]
        rows[1][j] += penalty
        for k in range(e["columns"]):
            if k != j:
                rows[0][k] += penalty
        restricted = dict(e, details=dict(d, costs=rows))
        best = min(best, exact_relaxation(restricted))
    return best


def compute(e):
    d = e["details"]
    upper = check_choice(e, d["assignment"], d["ub_value"])
    lower = calculate(e)["bound"]
    relaxed = exact_relaxation(e)
    optimum = side_optimum(e) if e["variant"] == "side" else relaxed
    if not lower <= relaxed <= optimum <= upper:
        raise ValueError(f"Inconsistent bounds for {e['name']}")
    return dict(sha256=e["sha256"], relaxed=relaxed, optimum=optimum)


def load_oracle(path=CACHE):
    cache = json.loads(path.read_text())
    expected = {e["name"]: e["sha256"] for e in entries()}
    if len(expected) != 64 or {k: v["sha256"] for k, v in cache.items()} != expected:
        raise ValueError("Wrong or stale warehouse cache")
    return cache


def _witness(e, r):
    """Read the actual FlatZinc values, including fees for unused open sites."""
    n, m, d = e["n"], e["columns"], e["details"]
    values = [0] * r["vars"]
    for token in r["witness"].split():
        k, value = map(int, token.split("="))
        if not 0 <= k < len(values) or not value or values[k]:
            raise ValueError(f"Invalid sparse witness token {token}")
        values[k] = value

    # prepare.encode declares x, counts, element targets, optional open bits
    # and z in this order. GCC is translated first, with a full encoding
    # per decision variable in increasing domain order.
    choice = [v - 1 for v in values[:n]]
    if any(j < 0 or j >= m for j in choice):
        raise ValueError("Out-of-domain assignment")
    loads = [choice.count(j) for j in range(m)]
    costs = [row[j] for row, j in zip(d["costs"], choice)]
    opened = values[2 * n + m:e["variables"] - 1]
    if any(bit not in (0, 1) or (load and not bit)
           for bit, load in zip(opened, loads)):
        raise ValueError("Invalid opening decision")
    # check_choice tests capacities, the side row, and the cost assuming
    # only used facilities are open. Additional fees are feasible too.
    extra = sum(fee * bit for fee, bit, load in zip(d["opening"], opened, loads)
                if not load)
    check_choice(e, choice, r["objective"] - extra)
    expected = values[:n] + loads + costs + opened + [r["objective"]]
    expected += [int(j == k) for j in choice for k in range(m)]
    if values != expected:
        raise ValueError("Wrong counts, costs, objective or GCC encoding")
    return choice


def _probe(e, r, target):
    bounds = bool(r["mask"] & 32768)
    solve = bool(r["mask"] & 65536)
    symmetry = solve and bool(r["mask"] & 131072) and r["symmetry_level"] > 0
    if not (bounds or solve):
        if any(v for k, v in r.items() if k.startswith("wh_")):
            raise ValueError("Unexpected warehouse activation")
        return

    fees = e["family"] == "warehouse"
    cert = calculate(e)
    if not bounds:
        cert.update(cover=cert["basic"], dual=cert["basic"], bound=cert["basic"])
    d = e["details"]
    sizes = Counter(zip(d["capacity"], d["opening"], zip(*d["costs"])))
    groups = sum(size > 1 for size in sizes.values()) if symmetry else 0
    states = prod(size + 1 for size in sizes.values())
    masks = 2**e["columns"] - states if symmetry and fees and states <= 16384 else 0
    cert.update(bounds=bounds, solve=solve, fees=fees, groups=groups, masks=masks)
    cert.update(rows=0, rounds=0, common=0, price=0)
    for field, value in cert.items():
        if r["wh_" + field] != value:
            raise ValueError(f"Unexpected wh_{field}, expected {value}")
    if (r["wh_slots"] < 0 or (not symmetry and r["wh_slots"]) or
            r["wh_tried"] < 0 or (not solve and r["wh_tried"]) or
            r["wh_time"] < 0 or r["wh_dt"] < 0):
        raise ValueError("Inconsistent warehouse counters")
    if r["wh_complete"]:
        if not r["wh_tried"] or r["wh_exact"] != target["relaxed"]:
            raise ValueError("Invalid relaxation optimum")
        # A valid optimum of the relaxation can violate the omitted side row.
        check_choice(dict(e, variant="base"), r["wh_choice"], r["wh_exact"])
    elif r["wh_choice"] or r["wh_exact"] or r["wh_early"]:
        raise ValueError("Uncertified relaxation result")
    if bounds:
        floor = r["wh_exact"] if r["wh_complete"] else cert["bound"]
        if r["bound"] is None or r["bound"] < floor:
            raise ValueError("Unpublished warehouse lower bound")


def verify_blind(e, r, oracle):
    """Verify one measure.solve row and return the corresponding oracle entry."""
    target = oracle[e["name"]]
    if (r["name"] != e["name"] or target["sha256"] != e["sha256"] or
            r["sha256"] != e["sha256"] or r["sense"] != "min"):
        raise ValueError("Mismatched model or objective sense")
    optimum = target["optimum"]
    status = r["status"]
    solved = status in ("OPTIMAL", "FEASIBLE")
    if (status not in ("UNKNOWN", "FEASIBLE", "OPTIMAL") or
            r["checked"] != solved or (r["objective"] is not None) != solved or
            (r["witness"] is not None) != solved or
            (solved and r["objective"] < optimum) or
            (r["bound"] is not None and r["bound"] > optimum) or
            (status == "OPTIMAL" and (r["objective"] != optimum or r["bound"] != optimum))):
        raise ValueError(f"Inconsistent status or objective for {e['name']}")
    _probe(e, r, target)
    choice = _witness(e, r) if solved else None
    if r["wh_early"] and (status != "OPTIMAL" or r["wh_choice"] != choice or
                          r["conflicts"] or r["branches"] or r["lp_iterations"]):
        raise ValueError("Invalid early proof")
    return target


if __name__ == "__main__":
    cache = {}
    for e in entries():
        cache[e["name"]] = compute(e)
        print(len(cache), e["name"], flush=True)
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, indent=2, sort_keys=True) + "\n")
    load_oracle()
    print("Verified", len(cache), "models")
