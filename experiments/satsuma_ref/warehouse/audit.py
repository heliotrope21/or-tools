"""Check every run against its input, the pricing certificate or a flow oracle."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from check_fixed import pricing, check_pricing
from verify_blind import load_oracle, verify_blind
from run_warehouse import HERE, ROOT, PLAN, cases, sources, digest, path_for, measure
from adaptive_report import sgm
from native_report import check_model
from report import csv_out, read, outcomes, summarize

METRICS = ("wh_groups", "wh_masks", "wh_slots", "wh_rows", "wh_rounds",
           "wh_complete", "wh_early", "wh_time", "wh_dt", "wh_tried")
PAIRS = {"local": ("YZ", "YS", "ZS"), "screen": ("AY", "AZ", "AS", "YZ", "YS", "ZS"),
         "blind": ("AY", "AS", "YW", "YG", "YZ", "YS", "GZ", "WZ", "ZS"),
         "pairs": ("YZ", "YS", "ZS")}


def grouped(rows, column):
    groups = defaultdict(list)
    for r in rows:
        for family in ("all", r["family"]):
            groups[r["suite"], family, r[column]].append(r)
    return sorted(groups.items())


def summary(key, rows):
    suite, family, arm = key
    out = dict(suite=suite, family=family, arm=arm, runs=len(rows),
               models=len({r["name"] for r in rows}),
               hits=len({r["name"] for r in rows if r["wh_n"]}),
               grouped=len({r["name"] for r in rows if 0 < r["wh_rows"] < r["wh_n"]}),
               peak_mib=max(r["rss_mib"] for r in rows))
    for status in ("OPTIMAL", "INFEASIBLE", "FEASIBLE", "UNKNOWN"):
        out[status] = sum(r["status"] == status for r in rows)
    for k in (*METRICS, "conflicts", "branches", "lp_iterations"):
        out[k] = sum(r[k] for r in rows)
    for k in ("dtime", "wall_s", "solve_s", "parse_s", "convert_s"):
        out[k + "_sgm"] = sgm(r[k] for r in rows)
    return out


def audit(out, inputs):
    oracle = load_oracle()
    configs, seen, all_runs, comparisons, local, cases_csv = [], {}, [], [], [], []
    cached = {}
    for suite, plan in PLAN["suites"].items():
        cfg = json.loads((out / suite / "config.json").read_text())
        assert cfg["suite"] == suite and cfg["workers"] == 1 and cfg["seconds"] == 60
        assert cfg["sources"] == sources() and cfg["modes"] == PLAN["arms"]
        assert all(cfg[k] == v for k, v in plan.items())
        configs.append(cfg["binaries"])
        roster = {e["name"]: e for e in cases(suite)}
        assert len(roster) == {"screen": 198, "local": 5, "pairs": 16, "blind": 48}[suite]
        rows = defaultdict(list)
        for r in read(out / suite / "results.jsonl"):
            rows[r["name"]].append(r)
        assert set(roster) == set(rows)
        for name, e in roster.items():
            batch = rows[name]
            path = path_for(suite, e, inputs)
            assert digest(path) == e["sha256"]
            idx = {(r["seed"], r["arm"]): r for r in batch}
            assert len(idx) == len(batch) and set(idx) == {
                (s, a) for s in plan["seeds"] for a in plan["arms"]}
            check_model(name, batch)
            proto = batch[0]["proto_sha256"]
            if suite in ("blind", "pairs"):
                assert proto not in seen
            seen[proto] = name
            fixed = name.startswith("fzn/warehouse--")
            if fixed and name not in cached:
                cached[name] = pricing(path)
            for (seed, arm), r in idx.items():
                measure.check_row(r, e["sha256"], 1)
                assert r["suite"] == suite and e["family"] == r["family"]
                assert [r["mode"], r["mask"]] == PLAN["arms"][arm]
                if arm != "S":
                    assert not (r["wh_masks"] or r["wh_groups"] or r["wh_slots"])
                if suite in ("blind", "pairs"):
                    verify_blind(e, r, oracle)
                elif r["wh_n"]:
                    assert fixed and arm in "ZS" and r["wh_bounds"] and r["wh_solve"]
                    assert not (r["wh_complete"] or r["wh_early"] or r["wh_tried"])
                    check_pricing(cached[name], r)
                else:
                    assert not any(v for k, v in r.items() if k.startswith("wh_"))
                all_runs.append(r)
            r = idx[plan["seeds"][0], plan["arms"][0]]
            cases_csv.append(dict(suite=suite, name=name, family=r["family"],
                                  sha256=r["sha256"], group=e.get("group"), variant=e.get("variant"),
                                  variables=r["vars"], constraints=r["cts"], proto_sha256=proto,
                                  reference=r["arm"], parse_s=r["parse_s"], convert_s=r["convert_s"],
                                  status=r["status"], objective=r["objective"], bound=r["bound"],
                                  optimum=oracle.get(name, {}).get("optimum")))
            for seed in plan["seeds"]:
                if fixed:
                    z, s = idx[seed, "Z"], idx[seed, "S"]
                    data = cached[name]
                    if suite == "local":
                        assert z["wh_rows"] == data["n"] and s["wh_rows"] == data["rows"]
                        assert s["wh_common"] == z["wh_price"]
                    local.append(dict(suite=suite, name=name, **{k: v for k, v in data.items()
                                                                if k != "history"},
                                      y=idx[seed, "Y"]["bound"], z=z["bound"], s=s["bound"],
                                      common=s["wh_common"], z_rounds=z["wh_rounds"],
                                      s_rounds=s["wh_rounds"], z_time=z["wh_time"], s_time=s["wh_time"],
                                      z_dt=z["wh_dt"], s_dt=s["wh_dt"]))
                for a, b in PAIRS[suite]:
                    base, test = idx[seed, a], idx[seed, b]
                    p = outcomes(base, test)
                    p.update(group=e.get("group"), variant=e.get("variant"), sense=test["sense"],
                             **{k: test[k] for k in METRICS})
                    comparisons.append(p)
        print(suite, sum(map(len, rows.values())), "checked")
    assert all(x == configs[0] for x in configs)
    stats = []
    for key, ps in grouped(comparisons, "comparison"):
        stat = summarize(key, ps)
        stat.pop("active_models")
        stats.append(stat)
    csv_out(out / "cases.csv", cases_csv)
    csv_out(out / "local.csv", local)
    csv_out(out / "arms.csv", [summary(k, v) for k, v in grouped(all_runs, "arm")])
    csv_out(out / "metrics.csv", stats)
    csv_out(out / "comparisons.csv", comparisons)
    controlled = [dict(p, family=p["group"]) for p in comparisons if p["group"]]
    csv_out(out / "groups.csv", [summarize(k, v) for k, v in grouped(controlled, "comparison")
                                 if k[1] != "all"])
    regressions = [p for p in comparisons if p["regression"]]
    if regressions:
        csv_out(out / "regressions.csv", regressions)
    else:
        (out / "regressions.csv").write_text(",".join(comparisons[0]) + "\n")
    print(len(regressions), "regressions in", len(comparisons), "comparisons")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=HERE / "results")
    ap.add_argument("--inputs", type=Path, default=ROOT / "build")
    args = ap.parse_args()
    audit(args.out, args.inputs.resolve())
