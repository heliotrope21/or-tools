"""Cross-check the structural ablation, library replay and combined screen."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from audit_v2 import audit, diagnostics, read, save
from native_report import check_model
from replay_stabilizer import COMPARE, audit_replay
from run_v2 import HERE, binaries, cases


def config(path):
    return json.loads((path / "config.json").read_text())


def validate(out, build, base):
    reference = HERE / "results/screen"
    original = read(reference / "results.jsonl")
    expected = {r["name"] for r in original if r["arm"] == "E"
                and (r["stab_fixed"] or r["matrix_fixed"])}
    expected.update(("mps/cod105.mps", "team-assignment-data3_5_31"))
    focus = (HERE / "structural.txt").read_text().splitlines()
    if set(focus) != expected or len(focus) != 9:
        raise ValueError("Wrong structural shortlist")

    # Rebuilt copies of the reference may have different build IDs. When
    # auditing the published directory, require the archived build itself.
    replay = out / "replay"
    audit_replay(replay)
    libs = config(replay)["binaries"]
    changed = {k for k in libs["old"] if libs["old"][k] != libs["new"].get(k)}
    cores = {k for k in changed if k.startswith("libortools_core.")}
    if (len(cores) != 1 or libs["old"].keys() != libs["new"].keys()
            or changed - cores - {"holdout_runner"}):
        raise ValueError("Expected distinct core libraries and identical runner sources")
    if out.resolve() == reference.parent:
        if libs["old"] != config(reference)["binaries"] or changed != cores:
            raise ValueError("Wrong published baseline or non-identical runner executables")
    if base and libs["old"] != binaries(base):
        raise ValueError("Wrong baseline build")
    groups = defaultdict(list)
    for row in original + read(replay / "results.jsonl"):
        groups[row["name"]].append(row)
    design = {"structural": ("ASRJDE", [1, 2, 3], 2, focus),
              "orbit_screen": ("AF", [1], 0.5, [e["name"] for e in cases()])}
    old = {(r["name"], r["arm"]): r for r in original}
    paired = []
    for suite, (arms, seeds, dt, models) in design.items():
        d = out / suite
        cfg = config(d)
        if (cfg["suite"] != suite or cfg["models"] != models or cfg["arms"] != list(arms)
                or cfg["seeds"] != seeds or cfg["dt"] != dt or cfg["seconds"] != 60
                or not cfg["trace"] or cfg["binaries"] != libs["new"]):
            raise ValueError(f"Unexpected protocol in {suite}")
        audit(d, build=build)
        for row in read(d / "results.jsonl"):
            name, arm = row["name"], row["arm"]
            groups[name].append(row)
            diag = diagnostics(row)
            if diag["auto_commit"] and "auto_steps" not in diag:
                raise ValueError("Missing stabilizer diagnostics")
            if suite == "orbit_screen":
                a = old[name, arm]
                diff = [k for k in COMPARE if row[k] != a[k]]
                paired.append(dict(name=name, arm=arm, changes=",".join(diff),
                                   lex=row["native_lex"], fixed=row["stab_fixed"] + row["matrix_fixed"],
                                   steps=diag.get("auto_steps"), limited=diag.get("auto_limited_count")))
    for name, batch in groups.items():
        check_model(name, batch)
    save(out / "orbit_screen/versions.csv", paired)
    if any(p["changes"] for p in paired):
        raise ValueError("Different search outcomes, see versions.csv")
    print("Verified", len(paired), "screen comparisons against the previous implementation")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path)
    ap.add_argument("--base", type=Path)
    args = ap.parse_args()
    validate(args.out, args.build, args.base)
