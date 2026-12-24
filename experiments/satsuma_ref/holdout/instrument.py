"""Instrument only build-tree copies. Refuse silent changes to the frozen G."""
from pathlib import Path
import hashlib
import json
import sys

here = Path(__file__).resolve().parent
out = Path(sys.argv[1])
cfg = json.loads((here.parent / "results/structural/fallback/config.json").read_text())


def change(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f"Expected one insertion site for {old}")
    return s.replace(old, new)


g = out / "symmetries_with_fallback.cc"
if hashlib.sha256(g.read_bytes()).hexdigest() != cfg["variant"]:
    raise ValueError("Frozen G differs from prior experiment")
# Only the new fallback block is gated, leaving F and G in the same build.
g.write_text(change(g.read_text(), "if (automatic && !plan.dual_axis && plan.rounds.empty()",
                    'if (std::getenv("SAT_HOLDOUT_G") && automatic && '
                    '!plan.dual_axis && plan.rounds.empty()'))

lp = out / "linear_programming_constraint.cc"
marker = "lp_at_level_zero_is_final_ = true;"
lp.write_text(change(lp.read_text(), marker, marker + '''
        if (lp_at_optimal_ && objective_is_defined_ &&
            objective_definition_->objective_var == objective_cp_ &&
            parameters_.num_workers() == 1) {
          shared_response_manager_->LogMessage("SettledLP", absl::StrFormat(
              "%.17g", objective_definition_->ScaleObjective(simplex_.GetObjectiveValue())));
        }'''))

src = '#include "bip.h"\n' + (here.parent / "runner.cc").read_text()
src = change(src, "int Main(int argc, char** argv) {",
             "int Main(int argc, char** argv) {\n  bool strong = false;")
src = change(src, 'if (arg == "--trace")', '''if (arg == "--strong") strong = true;
    else if (arg == "--trace")''')
src = change(src, 'if (file.extension() == ".fzn") {', '''
  if (file.extension() == ".bip") {
    CpModelProto base, strengthened;
    ReadBip(file.string(), &base, &strengthened);
    parsed = Clock::now();
    CHECK_EQ(ValidateInputCpModel(params, base), "");
    CHECK_EQ(ValidateInputCpModel(params, strengthened), "");
    response = Run(strong ? strengthened : base, &model);
    if (checked) {
      // Check both sets of rows regardless of the solve arm.
      CHECK(SolutionIsFeasible(base, response.solution()));
      CHECK(SolutionIsFeasible(strengthened, response.solution()));
      std::cerr << "WITNESS";
      for (int i = 0; i < response.solution_size(); ++i) {
        if (response.solution(i)) std::cerr << " " << i << "=" << response.solution(i);
      }
      std::cerr << "\\n";
    }
  } else if (file.extension() == ".fzn") {''')
(out / "holdout_runner.cc").write_text(src)
