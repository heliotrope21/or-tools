// Compare native coloring inequalities with the independent holdout generator.
#include <algorithm>
#include <cstdint>
#include <filesystem>
#include <iostream>
#include <set>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "../holdout/bip.h"
#include "absl/log/check.h"
#include "ortools/sat/coloring_cuts.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/model.h"
#include "ortools/sat/presolve_context.h"
#include "ortools/sat/sat_parameters.pb.h"
#include "ortools/sat/sat_status.h"

namespace operations_research::sat::satsuma_ref {
namespace {

using Terms = std::vector<std::pair<int, int64_t>>;
using Row = std::tuple<Terms, int64_t, int64_t>;

Row Normalize(const ConstraintProto& ct) {
  CHECK(ct.enforcement_literal().empty() && ct.has_linear());
  const auto& row = ct.linear();
  CHECK_EQ(row.domain_size(), 2);
  Terms terms;
  int64_t lo = 0;
  int64_t hi = 0;
  for (int i = 0; i < row.vars_size(); ++i) {
    const int64_t a = row.coeffs(i);
    terms.emplace_back(row.vars(i), a);
    if (a < 0) lo += a;
    if (a > 0) hi += a;
  }
  std::sort(terms.begin(), terms.end());
  for (int i = 1; i < row.vars_size(); ++i) {
    CHECK_NE(terms[i - 1].first, terms[i].first);
  }
  // Over distinct binary variables, each negative term contributes its
  // coefficient to the minimum and each positive term to the maximum.
  return {std::move(terms), std::max(lo, row.domain(0)),
          std::min(hi, row.domain(1))};
}

void Compare(const CpModelProto& reference, const CpModelProto& actual,
             int begin, int end, const std::string& file) {
  std::multiset<Row> remaining;
  for (int i = begin; i < end; ++i) {
    remaining.insert(Normalize(reference.constraints(i)));
  }
  for (int i = begin; i < end; ++i) {
    auto it = remaining.find(Normalize(actual.constraints(i)));
    CHECK(it != remaining.end()) << file << " unmatched native row " << i;
    remaining.erase(it);  // Consume just one occurrence, including duplicates.
  }
  CHECK(remaining.empty()) << file;
}

void Validate(const std::string& file) {
  CpModelProto base, strong, mapping;
  ReadBip(file, &base, &strong);
  CHECK_EQ(ValidateCpModel(strong), "") << file;
  const int original = base.constraints_size();
  const int added = strong.constraints_size() - original;
  CHECK_GT(added, 0) << file;
  Model model;
  auto* params = model.GetOrCreate<SatParameters>();
  params->set_symmetry_level(0);
  params->set_add_coloring_clique_cuts(true);
  params->set_add_coloring_odd_cycle_cuts(true);
  params->set_add_coloring_lower_bound(true);
  PresolveContext context(&model, &base, &mapping);
  CHECK(context.InitializeNewDomains() == kOk) << file;
  context.ReadObjectiveFromProto();
  const ColoringCutStats stats = AddColoringCuts(&context);
  context.WriteVariableDomainsToProto();
  CHECK_EQ(ValidateCpModel(base), "") << file;
  CHECK_EQ(base.variables_size(), strong.variables_size()) << file;
  for (const auto* proto : {&base, &strong}) {
    for (const auto& var : proto->variables()) {
      CHECK(var.domain_size() == 2 && var.domain(0) == 0 && var.domain(1) == 1)
          << file << " expected binary variables";
    }
  }
  CHECK_EQ(base.constraints_size(), strong.constraints_size()) << file;
  CHECK_EQ(stats.clique_rows + stats.odd_rows + (stats.lower_bound > 0), added)
      << file;
  // Keep both multisets separate so a lost original row cannot be hidden
  // by a matching extra row, even if the two sets overlap.
  Compare(strong, base, 0, original, file);
  Compare(strong, base, original, strong.constraints_size(), file);
  const std::string name = std::filesystem::path(file).stem().string();
  CHECK_EQ(name.find_first_of(",\"\r\n"), std::string::npos);
  std::cout << name << ',' << stats.clique_rows << ',' << stats.odd_rows << ','
            << stats.lower_bound << ',' << added << '\n';
}

}  // namespace
}  // namespace operations_research::sat::satsuma_ref

int main(int argc, char** argv) {
  if (argc < 2) {
    std::cerr << "Usage: validate_rows graph.bip [graph.bip ...]\n";
    return 2;
  }
  std::cout << "name,clique_rows,odd_rows,lower_bound,rows_checked\n";
  for (int i = 1; i < argc; ++i) {
    operations_research::sat::satsuma_ref::Validate(argv[i]);
  }
  return 0;
}
