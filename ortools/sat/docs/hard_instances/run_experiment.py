"""Run one hard-instance trial and retain its command, log, and result."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import time


REPO = Path(__file__).resolve().parents[4]


def parse_result(log, timed_out):
    _, marker, summary = log.rpartition("CpSolverResponse summary:")
    native = re.search(r"^(?:%% )?status:\s*([A-Z_]+)", summary, re.M) if marker else None
    wrapper = re.search(r"^Status\s*:\s*MPSOLVER_([A-Z_]+)", log, re.M)
    status = native[1] if native else (wrapper[1] if wrapper else None)
    objective = re.search(r"^(?:%% )?objective:\s*(\S+)", summary, re.M)
    bound = re.search(r"^(?:%% )?best_bound:\s*(\S+)", summary, re.M)
    # The MPS entry point may turn a fixed objective into a feasibility
    # problem. Its outer result still reports the original objective.
    if wrapper and wrapper[1] == status:
        objective = re.search(r"^Objective\s*:\s*(\S+)", log, re.M) or objective
        bound = re.search(r"^BestBound\s*:\s*(\S+)", log, re.M) or bound
    incumbent = objective[1] if objective and objective[1] != "NA" else None
    best_bound = bound[1] if bound and bound[1] != "NA" else None
    return {
        "status": status or ("WATCHDOG_TIMEOUT" if timed_out else "ERROR"),
        "objective": incumbent if status in ("FEASIBLE", "OPTIMAL") else None,
        "bound": best_bound if status in ("FEASIBLE", "OPTIMAL", "UNKNOWN") else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("instance", type=Path, help="MPS, compiled FlatZinc, or text CpModelProto")
    parser.add_argument("output", type=Path, help="New directory for this trial")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--seconds", type=int, default=1800, help="Process wall time limit")
    parser.add_argument("--parameters", default="", help="Additional SAT parameter fields")
    parser.add_argument("--fixed-search", action="store_true", help="Use FlatZinc search annotations")
    parser.add_argument("--save-solution", action="store_true", help="Save an MPS trial's solution CSV")
    parser.add_argument("--mps-hint", type=Path, help="Solution hint in MIPLIB .sol format")
    parser.add_argument("--build", type=Path, default=REPO / "build")
    args = parser.parse_args()
    if not 1 <= args.workers <= 12 or not 1 <= args.seconds <= 1800:
        parser.error("worker and wall time limits must be within [1, 12] and [1, 1800]")
    if args.instance.suffix not in (".mps", ".fzn", ".pbtxt") or not args.instance.is_file():
        parser.error("instance must be an existing .mps, .fzn, or .pbtxt file")
    if args.save_solution and args.instance.suffix != ".mps":
        parser.error("--save-solution requires an MPS instance")
    if args.mps_hint and (args.instance.suffix != ".mps" or not args.mps_hint.is_file()):
        parser.error("--mps-hint requires an existing hint file and an MPS instance")
    if re.search(r"\b(?:num_workers|num_search_workers|max_time_in_seconds)\b", args.parameters):
        parser.error("use --workers and --seconds to set the limits")

    instance = args.instance.resolve()
    build = args.build.resolve()
    # Give the process time to load and write results before the outer deadline.
    solver_seconds = max(1, args.seconds - 5)
    parameters = f"num_workers:{args.workers} log_search_progress:true {args.parameters}".strip()
    response = args.output.resolve() / "response.txt"
    if instance.suffix == ".pbtxt":
        command = [
            str(build / "bin/sat_runner"),
            f"--input={instance}",
            f"--output={response}",
            f"--params=max_time_in_seconds:{solver_seconds} {parameters}",
        ]
    elif instance.suffix == ".fzn":
        command = [
            str(build / "bin/fzn-cp-sat"),
            f"--threads={args.workers}",
            f"--free_search={str(not args.fixed_search).lower()}",
            "--statistics=true",
            "--fz_logging=true",
            f"--params=max_time_in_seconds:{solver_seconds} {parameters}",
            str(instance),
        ]
    else:
        command = [
            str(build / "bin/solve"),
            "--solver=sat",
            f"--num_threads={args.workers}",
            f"--time_limit={solver_seconds}s",
            f"--input={instance}",
            f"--params={parameters}",
        ]
    solution = args.output.resolve() / "solution.csv"
    if args.save_solution:
        command.append(f"--output_csv={solution}")
    if args.mps_hint:
        command.append(f"--sol_hint={args.mps_hint.resolve()}")
    if not Path(command[0]).is_file():
        parser.error(f"solver binary does not exist at {command[0]}")
    args.output.mkdir(parents=True, exist_ok=False)
    log = args.output / (instance.name + ".log")
    (args.output / "command.txt").write_text(shlex.join(command) + "\n", encoding="utf-8")
    env = os.environ.copy()
    env.setdefault("DYLD_LIBRARY_PATH", str(build / "lib"))
    start = time.monotonic()
    with log.open("wb") as sink:
        try:
            process = subprocess.run(
                command, env=env, stdout=sink, stderr=subprocess.STDOUT, timeout=args.seconds
            )
            returncode = process.returncode
        except subprocess.TimeoutExpired:
            returncode = None
    wall_seconds = round(time.monotonic() - start, 3)
    result = {
        "instance": str(instance),
        "workers": args.workers,
        "solver_limit_seconds": solver_seconds,
        "wall_limit_seconds": args.seconds,
        "wall_seconds": wall_seconds,
        "returncode": returncode,
        "log": log.name,
        **parse_result(log.read_text(encoding="utf-8", errors="replace"), returncode is None),
    }
    if args.save_solution and solution.is_file():
        result["solution"] = solution.name
    if instance.suffix == ".pbtxt" and response.is_file():
        result["response"] = response.name
    report = json.dumps(result, indent=2)
    (args.output / "result.json").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
