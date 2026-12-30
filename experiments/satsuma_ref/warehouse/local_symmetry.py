"""Screen native symmetry on local inputs, independent of Warehouse flags."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re

from run_warehouse import HERE, ROOT, cases, measure, path_for, digest, sources, binaries
from native_report import check_model
from report import csv_out, read, outcomes, summarize

MODES = {"A": "Baseline", "H": "Hybrid", "T": "Stabilizer", "R": "RowColumn"}
FIELDS = {"H": "native_lex", "T": "stab_fixed", "R": "matrix_fixed"}
SEED = 2
DT = 0.5


def profile(out):
    defaults = {r["name"]: r for r in read(out / "screen/results.jsonl") if r["arm"] == "A"}
    roster = cases("screen")
    assert len(defaults) == len(roster) == 198
    data, selected = [], []
    for e in roster:
        r = defaults[e["name"]]
        assert r["seed"] == 1 and r["mode"] == "Baseline" and not r["mask"]
        shapes = set(re.findall(r"Found orbitope of size (\d+ x \d+)", " ".join(r["events"])))
        guard = r["name"] == "mps/cod105.mps"
        hit = bool(shapes and r["branches"] and r["status"] in ("UNKNOWN", "FEASIBLE"))
        if hit or guard:
            selected.append(e)
        data.append(dict(name=r["name"], family=r["family"], sense=r["sense"],
                         status=r["status"], branches=r["branches"], conflicts=r["conflicts"],
                         generators=r["builtin_gens"], orbitopes=" | ".join(sorted(shapes)),
                         selected=int(hit), guard=int(guard)))
    csv_out(out / "symmetry_profile.csv", data)
    print(len(data), "screened,", sum(bool(d["orbitopes"]) for d in data),
          "orbitope signals,", len(selected), "selected incl guard")
    return selected


def run(out, b, inputs, jobs, selected):
    measure.MODES.update({a: (m, 0) for a, m in MODES.items()})
    folder = out / "focus"
    folder.mkdir(exist_ok=False)
    cfg = dict(seed=SEED, dt=DT, workers=1, jobs=jobs, modes=MODES, binaries=binaries(b),
               sources=sources(), script=digest(Path(__file__)),
               models=[e["name"] for e in selected])
    (folder / "config.json").write_text(json.dumps(cfg, indent=2) + "\n")

    def one(pair):
        i, e = pair
        path = path_for("screen", e, inputs)
        assert digest(path) == e["sha256"]
        arms = list(MODES)
        shift = i % len(arms)
        return [measure.solve(b, path, e, "focus", SEED, a, DT)
                for a in arms[shift:] + arms[:shift]]

    with (ThreadPoolExecutor(jobs) as pool, (folder / "results.jsonl").open("x") as stream):
        for rows in pool.map(one, enumerate(selected)):
            for r in rows:
                print(json.dumps(r, allow_nan=False), file=stream)
            stream.flush()
            print(rows[0]["name"], flush=True)
    assert cfg["binaries"] == binaries(b) and cfg["sources"] == sources()


def audit(out, selected):
    folder = out / "focus"
    cfg = json.loads((folder / "config.json").read_text())
    assert cfg["script"] == digest(Path(__file__)) and cfg["sources"] == sources()
    assert cfg["models"] == [e["name"] for e in selected] and cfg["modes"] == MODES
    screen = json.loads((out / "screen/config.json").read_text())
    assert cfg["binaries"] == screen["binaries"] and cfg["dt"] == DT and cfg["seed"] == SEED
    ref = {r["name"]: r for r in read(out / "screen/results.jsonl") if r["arm"] == "A"}
    rows = read(folder / "results.jsonl")
    index = {(r["name"], r["arm"]): r for r in rows}
    assert len(index) == len(rows) == len(selected) * len(MODES)
    pairs = []
    for e in selected:
        n = e["name"]
        batch = [index[n, a] for a in MODES]
        check_model(n, batch + [ref[n]])
        for r in batch:
            measure.check_row(r, e["sha256"], 1)
            assert r["mode"] == MODES[r["arm"]] and r["seed"] == SEED
            assert not (r["mask"] or r["wh_n"] or r["pa_kind"])
        for a, field in FIELDS.items():
            r = index[n, a]
            p = outcomes(index[n, "A"], r)
            p.update(mode=MODES[a], active=int(r[field] > 0), count=r[field],
                     sense=r["sense"], guard=int(n == "mps/cod105.mps"),
                     base_branches=index[n, "A"]["branches"], test_branches=r["branches"])
            pairs.append(p)
    csv_out(folder / "pairs.csv", pairs)
    stats = []
    for mode in FIELDS:
        group = [p for p in pairs if p["comparison"] == mode + "-A"]
        for label, subset in (("all", group), ("active", [p for p in group if p["active"]])):
            if not subset:
                continue
            m = summarize(("focus", label, mode + "-A"), subset)
            m["active_models"] = sum(p["active"] for p in subset)
            stats.append(m)
            print(mode, label, len(subset), "better", m["improvement"], "worse", m["regression"])
    csv_out(folder / "metrics.csv", stats)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--build", type=Path, default=ROOT / "build/forced-h")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    cohort = profile(args.out)
    if not args.check:
        run(args.out, args.build.resolve(), args.inputs.resolve(), args.jobs, cohort)
    audit(args.out, cohort)
