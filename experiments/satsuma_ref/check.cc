#include "reference.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <set>
#include <string>
#include <vector>

#include "absl/log/check.h"
#include "ortools/base/protobuf_util.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_utils.h"

namespace operations_research::sat::satsuma_ref {
namespace {

CpModelProto Tiny(int n, const std::string& rows, int upper = 1) {
  auto m = google::protobuf::util::ParseTextOrDie<CpModelProto>(rows);
  for (int i = 0; i < n; ++i) {
    auto* v = m.add_variables();
    v->add_domain(0);
    v->add_domain(upper);
  }
  return m;
}

// Enumerate even the new auxiliaries, then compare projected assignments.
// Empty cost set means infeasible. Any satisfaction model has cost zero.
using Assignment = std::vector<int64_t>;
struct Image {
  std::set<Assignment> points;
  std::set<int64_t> costs;
};

Image Enumerate(const CpModelProto& m, const CpModelProto& original) {
  CHECK_EQ(ValidateCpModel(m), "");
  CHECK_GE(m.variables_size(), original.variables_size());
  Assignment x(m.variables_size());
  Image result;
  auto visit = [&](auto& self, int i) -> void {
    if (i == m.variables_size()) {
      if (!SolutionIsFeasible(m, x)) return;
      Assignment projected(x.begin(), x.begin() + original.variables_size());
      CHECK(SolutionIsFeasible(original, projected));
      const auto cost = ComputeInnerObjective(original.objective(), projected);
      CHECK_EQ(cost, ComputeInnerObjective(m.objective(), x));
      result.points.insert(projected);
      result.costs.insert(cost);
      return;
    }
    const auto& v = m.variables(i);
    for (int j = 0; j < v.domain_size(); j += 2) {
      for (x[i] = v.domain(j); x[i] <= v.domain(j + 1); ++x[i]) {
        self(self, i + 1);
      }
    }
  };
  visit(visit, 0);
  return result;
}

void Compare(const CpModelProto& original, bool expect_fix = false,
             bool expect_lex = false) {
  const auto before = Enumerate(original, original);
  for (int mode : {1, 2, 3}) {
    auto m = original;
    const Stats stats = Apply(m, SatParameters(), mode & 1, mode & 2);
    const auto after = Enumerate(m, original);
    CHECK(before.costs == after.costs) << mode << " " << original.DebugString();
    if (mode == 1 && expect_fix) CHECK_GT(stats.fixes, 0);
    if (mode == 2 && expect_lex) CHECK_GT(stats.lex, 0);
    if ((mode == 1 && expect_fix) || (mode == 2 && expect_lex)) {
      CHECK_LT(after.points.size(), before.points.size());
    }
  }
}

void CheckSkipped(CpModelProto m, const SatParameters& params = {}) {
  CHECK_EQ(ValidateCpModel(m), "");
  const auto before = m.SerializeAsString();
  Apply(m, params, true, true);
  CHECK(m.SerializeAsString() == before) << m.DebugString();
}

void CheckReference() {
  const std::string one = "constraints { exactly_one { literals:[0,1] } } ";
  Compare(Tiny(2, one), /*expect_fix=*/true, /*expect_lex=*/true);
  Compare(Tiny(2, "constraints { linear { vars:[0,1] coeffs:[1,1] "
                  "domain:[2,2] } }", 2),
          /*expect_fix=*/false, /*expect_lex=*/true);
  // Two coupled pairs. Fixing both first entries true destroys feasibility.
  Compare(Tiny(4, one + R"pb(
    constraints { exactly_one { literals:[2,3] } }
    constraints { exactly_one { literals:[0,2] } }
    constraints { exactly_one { literals:[1,3] } }
  )pb"));
  // Reified clauses cannot justify unconditional fixing. (0,0,1) costs 0.
  Compare(Tiny(3, R"pb(
    constraints { enforcement_literal:-3 bool_or { literals:[0,1] } }
    constraints { bool_or { literals:[-1,-2] } }
    objective { vars:[0,1] coeffs:[1,1] }
  )pb"));
  // Only x=0, y=1 minimizes the first two objectives or satisfies the last
  // two models. Dropping multiplicity or the unsupported row loses this point.
  Compare(Tiny(2, one + "objective { vars:[0,1] coeffs:[2,1] }"));
  Compare(Tiny(2, one + "objective { vars:[0,0,1] coeffs:[1,1,1] }"));
  // MPS imports can have distinct binary64 costs that round to the same
  // printed decimal at low precision. The swap must be rejected.
  CheckSkipped(Tiny(2, one + R"pb(
    floating_point_objective { vars:[0,1] coeffs:[1.0,1.0000000000000002] }
  )pb"));
  CheckSkipped(Tiny(3, one + R"pb(
    constraints { enforcement_literal:0 interval {
      start { offset:0 } size { offset:1 } end { vars:2 coeffs:1 }
    } }
    constraints { no_overlap { intervals:1 } }
  )pb"));
  Compare(Tiny(2, one + R"pb(
    constraints { linear { vars:[0,0,1] coeffs:[1,1,1] domain:[1,1] } }
  )pb"));
  Compare(Tiny(2, one + R"pb(
    constraints { all_diff { exprs { vars:0 coeffs:1 } exprs { offset:1 } } }
  )pb"));
  // Infeasible independently of the representative chosen.
  Compare(Tiny(2, one + R"pb(
    constraints { linear { vars:[0,1] coeffs:[1,-1] domain:[0,0] } }
  )pb"));
  CheckSkipped(Tiny(2, one + "assumptions:1"));
  CheckSkipped(Tiny(2, one + "solution_hint { vars:1 values:1 }"));
  SatParameters enumerate, keep;
  enumerate.set_enumerate_all_solutions(true);
  keep.set_keep_all_feasible_solutions_in_presolve(true);
  CheckSkipped(Tiny(2, one), enumerate);
  CheckSkipped(Tiny(2, one), keep);
}

// Four identical blocks with distinct integer and Boolean coordinates.
// Coefficients distinguish the coordinates inside each block.
CpModelProto Blocks(int count) {
  CpModelProto m;
  for (int i = 0; i < count; ++i) {
    auto* row = m.add_constraints()->mutable_linear();
    for (int j = 0; j < 6; ++j) {
      row->add_vars(m.variables_size());
      row->add_coeffs(j + 1);
      auto* v = m.add_variables();
      v->add_domain(0);
      v->add_domain(j < 3 ? 2 : 1);
    }
    row->add_domain(0);
    row->add_domain(9);
  }
  return m;
}

void CheckAdaptive() {
  auto bypass = [](const CpModelProto& m, std::string reason,
                   const SatParameters& params = {}) {
    CHECK_EQ(ValidateCpModel(m), "");
    CpModelProto out;
    out.set_name("unchanged");
    const auto before = out.SerializeAsString();
    const Stats stats = Adaptive(m, params, out);
    CHECK_EQ(stats.reason, reason);
    CHECK_EQ(stats.lex, 0);
    CHECK_EQ(before, out.SerializeAsString());
  };
  bypass(Tiny(8, ""), "not_mixed");
  bypass(Tiny(8, "", 2), "not_mixed");
  bypass(Blocks(3), "weak_blocks");
  auto opt = Blocks(4);
  opt.mutable_objective()->add_vars(0);
  opt.mutable_objective()->add_coeffs(1);
  bypass(opt, "optimization");
  opt.clear_objective();
  opt.mutable_floating_point_objective()->add_vars(0);
  opt.mutable_floating_point_objective()->add_coeffs(-0.1);
  bypass(opt, "optimization");
  const auto original = Blocks(4);
  SatParameters enumerate;
  enumerate.set_enumerate_all_solutions(true);
  bypass(original, "guard", enumerate);
  auto assumed = original;
  assumed.add_assumptions(3);
  bypass(assumed, "guard");
  CpModelProto out;
  const Stats stats = Adaptive(original, SatParameters(), out);
  CHECK_EQ(stats.reason, "applied");
  CHECK_EQ(stats.lex, 3);
  CHECK_EQ(stats.aux, 6);
  CHECK_EQ(stats.fixes, 0);
  CHECK_EQ(ValidateCpModel(out), "");
  // Include strict wins, ties, first differences at each key position, and
  // prefixes with a losing suffix. Check all auxiliary extensions.
  using Key = std::array<int, 3>;
  const Key values[] = {{1, 0, 0}, {0, 2, 1}, {0, 2, 0}, {0, 0, 1}};
  for (int code = 0; code < 256; ++code) {
    Assignment x(out.variables_size(), 0);
    std::array<Key, 4> keys;
    for (int i = 0; i < 4; ++i) {
      keys[i] = values[(code >> (2 * i)) & 3];
      std::copy(keys[i].begin(), keys[i].end(), x.begin() + 6 * i);
    }
    bool accepted = false;
    for (int mask = 0; mask < (1 << stats.aux); ++mask) {
      for (int j = 0; j < stats.aux; ++j) {
        x[original.variables_size() + j] = (mask >> j) & 1;
      }
      accepted |= SolutionIsFeasible(out, x);
    }
    CHECK_EQ(accepted, std::is_sorted(keys.rbegin(), keys.rend()));
  }
}

}  // namespace
}  // namespace operations_research::sat::satsuma_ref

int main() {
  operations_research::sat::satsuma_ref::CheckReference();
  operations_research::sat::satsuma_ref::CheckAdaptive();
  std::cout << "Satsuma-Ref semantic checks passed\n";
}
