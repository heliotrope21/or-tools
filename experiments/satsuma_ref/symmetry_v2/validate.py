"""Audit the frozen inputs, isolated switches, and matched search outcomes."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from audit_v2 import audit, check_model, read, save
from native_report import SEARCH
from run_v2 import HERE, cases

# Trace disabled for the serial proof comparison.
DESIGN = {
    "screen": ("ABCDEF", 0.5, [1]),
    "focus": ("ALF", 2, [1, 2, 3]),
    "narrow": ("ABCF", 5, [1, 2, 3]),
    "extra": ("ADEF", 2, [1, 2, 3]),
    "graph": ("ADE", 10, [1, 2, 3]),
    "proof": ("AC", 90, [4, 5, 6]),
    "extended": ("AC", 20, [4, 5, 6]),
}


def same(left, right):
    return all(left[k] == right[k] for k in SEARCH)


def validate(out, build, historical=False):
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    prior_baseline = {r["name"]: r for r in read(
        HERE.parent / "warehouse/results/screen/results.jsonl") if r["arm"] == "A"}
    # The initial diagnostic run predated both new policies. Recheck it
    # against the original two independent modes in the final build.
    pilot = {r["name"]: r for r in read(out / "diagnostic/results.jsonl")}
    assert len(pilot) == 54
    assert set(pilot) == set((HERE / "diagnostic.txt").read_text().splitlines())
    by_name = defaultdict(list)
    controls = []
    activated = []
    frozen = None
    for suite, (arms, dt, seeds) in DESIGN.items():
        d = out / suite
        config = json.loads((d / "config.json").read_text())
        signature = (config["binaries"], config["sources"])
        if frozen is None:
            frozen = signature
        assert signature == frozen
        assert config["arms"] == list(arms) and config["seeds"] == seeds
        assert config["suite"] == suite and config["dt"] == dt
        assert config["trace"] == (suite not in ("proof", "extended"))
        assert config["seconds"] == (120 if suite == "proof" else 60)
        roster = ([e["name"] for e in cases()] if suite == "screen" else
                  (HERE / (suite + ".txt")).read_text().splitlines())
        assert config["models"] == roster
        audit(d, historical=historical, build=build)
        rows = read(d / "results.jsonl")
        idx = {(r["name"], r["seed"], r["arm"]): r for r in rows}
        for r in rows:
            by_name[r["name"]].append(r)
            lex = r["native_lex"] > 0
            fixing = r["stab_fixed"] + r["matrix_fixed"] > 0
            assert not (lex and fixing)
            assert not lex or r["sense"] == "sat"
            if config["trace"]:
                assert lex == any(x.startswith("[LexDiag] reason=commit") for x in r["events"])
                assert fixing == any(x.startswith("[AutoDiag] reason=commit") for x in r["events"])
            if lex or fixing:
                activated.append({k: r[k] for k in ("suite", "name", "arm", "seed", "sense",
                    "native_lex", "stab_fixed", "matrix_fixed", "status", "objective", "bound",
                    "dtime", "wall_s", "solve_s", "branches", "conflicts")})
        if suite == "screen":
            for name in roster:
                a, b, c, d, e, f = (idx[name, 1, arm] for arm in arms)
                old = prior_baseline[name]
                assert old["proto_sha256"] == a["proto_sha256"]
                if name in pilot:
                    trial = pilot[name]
                    assert trial["arm"] == "L" and trial["seed"] == 1
                    assert trial["sha256"] == a["sha256"]
                    assert trial["proto_sha256"] == a["proto_sha256"]
                    assert same(trial, b if b["native_lex"] else d), name
                # The combined pass should match the active isolated pass.
                expected = c if f["native_lex"] else e
                controls.append(dict(name=name, old_baseline=int(same(old, a)),
                                     v2_isolated=int(same(f, expected)),
                                     preserve_lex=int(not b["native_lex"] or same(b, c)),
                                     lex_new=int(bool(c["native_lex"] and not b["native_lex"])),
                                     auto_new=int(bool(e["stab_fixed"] + e["matrix_fixed"] and
                                                       not (d["stab_fixed"] + d["matrix_fixed"])))))
    for name, rows in by_name.items():
        check_model(name, rows)
    save(out / "controls.csv", controls)
    save(out / "active.csv", activated)
    print("Verified", sum(map(len, by_name.values())), "runs on", len(by_name), "inputs")
    print("Control totals", {k: sum(r[k] for r in controls) for k in controls[0] if k != "name"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "results")
    parser.add_argument("--build", type=Path)
    parser.add_argument("--historical", action="store_true",
                        help="Check source hashes across archived suites without requiring a matching checkout")
    args = parser.parse_args()
    validate(args.out, args.build, args.historical)
