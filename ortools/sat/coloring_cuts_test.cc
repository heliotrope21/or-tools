// Copyright 2010-2025 Google LLC
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

#include "ortools/sat/coloring_cuts.h"

#include <cstdint>
#include <limits>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include "gtest/gtest.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_solver.h"
#include "ortools/sat/model.h"
#include "ortools/sat/presolve_context.h"
#include "ortools/sat/sat_parameters.pb.h"
#include "ortools/sat/sat_status.h"

namespace operations_research {
namespace sat {
namespace {

constexpr int kClique = 1;
constexpr int kOdd = 2;
constexpr int kBound = 4;
constexpr int kForced = 8;
constexpr int kAll = kClique | kOdd | kBound | kForced;
constexpr int kColors = 3;

// Row zero of the logical model is the activation vector y. Other
// rows represent the choices of individual vertices.
struct Coloring {
  explicit Coloring(int size, bool linear = false, bool permute = false,
                    int colors = kColors)
      : n(size), m(colors), permuted(permute) {
    for (int i = 0; i < (n + 1) * m; ++i) {
      auto* v = proto.add_variables();
      v->add_domain(0);
      v->add_domain(1);
    }
    for (int j = 0; j < m; ++j) {
      proto.mutable_objective()->add_vars(Y(j));
      proto.mutable_objective()->add_coeffs(1);
    }
    for (int i = 0; i < n; ++i) {
      auto* row = proto.add_constraints();
      for (int j = 0; j < m; ++j) {
        const int x = X(i, permuted ? (i + j) % m : j);
        if (linear) {
          row->mutable_linear()->add_vars(x);
          row->mutable_linear()->add_coeffs(1);
        } else {
          row->mutable_exactly_one()->add_literals(x);
        }
      }
      if (linear) {
        row->mutable_linear()->add_domain(1);
        row->mutable_linear()->add_domain(1);
      }
    }
  }

  int Index(int row, int j) const {
    return permuted ? j * (n + 1) + (row + 1) % (n + 1) : row * m + j;
  }
  int Y(int j) const { return Index(0, j); }
  int X(int i, int j) const { return Index(i + 1, j); }

  void Edge(int i, int k, int j) {
    auto* row = proto.add_constraints()->mutable_linear();
    for (int v : {X(i, j), X(k, j), Y(j)}) {
      row->add_vars(v);
      row->add_coeffs(v == Y(j) ? -1 : 1);
    }
    row->add_domain(std::numeric_limits<int64_t>::min());
    row->add_domain(0);
  }

  void Cycle(int start, int length) {
    for (int i = 0; i < length; ++i) {
      for (int j = 0; j < m; ++j) {
        Edge(start + i, start + (i + 1) % length, j);
      }
    }
  }

  int n;
  int m;
  bool permuted;
  CpModelProto proto;
};

void SetFlags(int flags, SatParameters* params) {
  if (flags >= 0) {
    params->set_add_coloring_clique_cuts((flags & kClique) != 0);
    params->set_add_coloring_odd_cycle_cuts((flags & kOdd) != 0);
    params->set_add_coloring_lower_bound((flags & kBound) != 0);
    params->set_add_coloring_forced_bound((flags & kForced) != 0);
  }
}

void ApplyCuts(int flags, CpModelProto* proto, ColoringCutStats* stats) {
  ASSERT_EQ(ValidateCpModel(*proto), "");
  Model model;
  SetFlags(flags, model.GetOrCreate<SatParameters>());
  CpModelProto mapping;
  PresolveContext context(&model, proto, &mapping);
  ASSERT_EQ(context.InitializeNewDomains(), kOk);
  context.ReadObjectiveFromProto();
  *stats = AddColoringCuts(&context);
  context.WriteVariableDomainsToProto();
  ASSERT_EQ(ValidateCpModel(*proto), "");
}

// The fractional coloring x[i,0] = x[i,1] = 1/2, y[0] = y[1] = 1
// satisfies every edge inequality. Each of the three kinds of cuts can
// exclude it on a triangle or five-cycle, even if enabled on its own.
bool ExcludesHalfColoring(const Coloring& graph, const CpModelProto& result) {
  std::vector<double> x(result.variables_size(), 0.0);
  for (int j = 0; j < 2; ++j) {
    x[graph.Y(j)] = 1.0;
    for (int i = 0; i < graph.n; ++i) x[graph.X(i, j)] = 0.5;
  }
  for (int i = graph.proto.constraints_size(); i < result.constraints_size();
       ++i) {
    const auto& ct = result.constraints(i);
    if (!ct.has_linear() || !ct.enforcement_literal().empty()) continue;
    const auto& row = ct.linear();
    double lhs = 0;
    for (int t = 0; t < row.vars_size(); ++t) {
      lhs += row.coeffs(t) * x[row.vars(t)];
    }
    if (lhs < row.domain(0) || lhs > row.domain(row.domain_size() - 1)) {
      return true;
    }
  }
  return false;
}

TEST(ColoringCutsTest, OffByDefault) {
  for (int n : {3, 5}) {
    Coloring graph(n);
    graph.Cycle(0, n);
    CpModelProto result = graph.proto;
    ColoringCutStats stats{};
    ASSERT_NO_FATAL_FAILURE(ApplyCuts(-1, &result, &stats));
    EXPECT_EQ(stats.clique_rows, 0);
    EXPECT_EQ(stats.odd_rows, 0);
    EXPECT_EQ(stats.lower_bound, 0);
    EXPECT_EQ(result.constraints_size(), graph.proto.constraints_size());
  }
}

TEST(ColoringCutsTest, IndependentSwitchesStrengthenRelaxation) {
  for (int n : {3, 5}) {
    SCOPED_TRACE(n);
    Coloring graph(n, /*linear=*/n == 5);
    graph.Cycle(0, n);
    for (int flags = 0; flags <= kAll; ++flags) {
      SCOPED_TRACE(flags);
      CpModelProto result = graph.proto;
      ColoringCutStats stats{};
      ASSERT_NO_FATAL_FAILURE(ApplyCuts(flags, &result, &stats));
      const bool clique = n == 3 && (flags & kClique);
      const bool odd = n == 5 && (flags & kOdd);
      const bool bound = flags & (kBound | kForced);
      EXPECT_EQ(stats.clique_rows > 0, clique);
      EXPECT_EQ(stats.odd_rows > 0, odd);
      EXPECT_EQ(stats.lower_bound, bound ? 3 : 0);
      EXPECT_EQ(ExcludesHalfColoring(graph, result), clique || odd || bound);
    }
  }
}

TEST(ColoringCutsTest, ForcedBoundOnlyWhenAllColumnsAreNecessary) {
  // Complete graphs K2, K3, K4, and the triangle-free odd cycle C5.
  for (const int n : {2, 3, 4, 5}) {
    for (const int m : {2, 3, 4}) {
      SCOPED_TRACE(n);
      SCOPED_TRACE(m);
      Coloring graph(n, /*linear=*/true, /*permute=*/true, m);
      if (n == 5) {
        graph.Cycle(0, n);
      } else {
        for (int i = 0; i < n; ++i) {
          for (int v = 0; v < i; ++v) {
            for (int j = 0; j < m; ++j) graph.Edge(i, v, j);
          }
        }
      }
      const int before = graph.proto.constraints_size();
      const int required = n == 5 ? 3 : n;
      ColoringCutStats stats{};
      ASSERT_NO_FATAL_FAILURE(ApplyCuts(kForced, &graph.proto, &stats));
      EXPECT_EQ(stats.clique_rows, 0);
      EXPECT_EQ(stats.odd_rows, 0);
      EXPECT_EQ(stats.lower_bound, required >= m ? required : 0);
      ASSERT_EQ(graph.proto.constraints_size(), before + (required >= m));
      if (required < m) continue;
      // Never clip a contradictory certificate to the number of colors.
      const auto& row = graph.proto.constraints(before).linear();
      ASSERT_EQ(row.domain_size(), 2);
      EXPECT_EQ(row.domain(0), required);
      EXPECT_EQ(row.domain(1), required);
      ASSERT_EQ(row.vars_size(), m);
      for (int j = 0; j < m; ++j) {
        EXPECT_EQ(row.vars(j), graph.Y(j));
        EXPECT_EQ(row.coeffs(j), 1);
      }
    }
  }
}

TEST(ColoringCutsTest, TwoColorsRequireEdgeEvidenceInBothColumns) {
  Coloring graph(2, /*linear=*/false, /*permute=*/false, /*colors=*/2);
  graph.Edge(0, 1, 0);
  for (int flags : {kForced, kBound | kForced}) {
    CpModelProto result = graph.proto;
    ColoringCutStats stats{};
    ASSERT_NO_FATAL_FAILURE(ApplyCuts(flags, &result, &stats));
    EXPECT_EQ(stats.lower_bound, 0);
    EXPECT_EQ(result.constraints_size(), graph.proto.constraints_size());
  }
  graph.Edge(0, 1, 1);
  ColoringCutStats stats{};
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kBound | kForced, &graph.proto, &stats));
  EXPECT_EQ(stats.lower_bound, 2);
}

TEST(ColoringCutsTest, PreferCliquesAndSkipEvenCycles) {
  Coloring graph(8);
  graph.Cycle(0, 3);
  graph.Cycle(3, 5);
  ColoringCutStats stats{};
  CpModelProto odd_only = graph.proto;
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kOdd, &odd_only, &stats));
  EXPECT_EQ(stats.clique_rows, 0);
  EXPECT_EQ(stats.odd_rows, graph.m);
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kAll, &graph.proto, &stats));
  EXPECT_GT(stats.clique_rows, 0);
  EXPECT_EQ(stats.odd_rows, 0);
  EXPECT_EQ(stats.lower_bound, 3);

  Coloring square(4);
  square.Cycle(0, 4);
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kAll, &square.proto, &stats));
  EXPECT_EQ(stats.clique_rows, 0);
  EXPECT_EQ(stats.odd_rows, 0);
  EXPECT_LE(stats.lower_bound, 2);
}

TEST(ColoringCutsTest, AtMostOneWithNegatedActivation) {
  Coloring graph(3, /*linear=*/false, /*permute=*/true);
  for (int i = 0; i < graph.n; ++i) {
    for (int j = 0; j < graph.m; ++j) {
      auto* amo = graph.proto.add_constraints()->mutable_at_most_one();
      amo->add_literals(graph.X(i, j));
      amo->add_literals(-graph.Y(j) - 1);
      amo->add_literals(graph.X((i + 1) % graph.n, j));
    }
  }
  ColoringCutStats stats{};
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kAll, &graph.proto, &stats));
  EXPECT_EQ(stats.clique_rows, graph.m);
  EXPECT_EQ(stats.lower_bound, 3);
}

TEST(ColoringCutsTest, InconsistentColumnIncidence) {
  Coloring graph(3);
  graph.Cycle(0, 3);
  // Two distinct choices of row 0 refer to y[1]. Row 0's first choice
  // also refers to y[0], so the column mapping is ambiguous.
  auto* amo = graph.proto.add_constraints()->mutable_at_most_one();
  amo->add_literals(graph.X(0, 0));
  amo->add_literals(graph.X(1, 1));
  amo->add_literals(-graph.Y(1) - 1);
  ColoringCutStats stats{};
  const int before = graph.proto.constraints_size();
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kAll, &graph.proto, &stats));
  EXPECT_EQ(graph.proto.constraints_size(), before);
}

TEST(ColoringCutsTest, ReorderedInputPreservesEveryColoring) {
  for (int n : {3, 5}) {
    // Four colors also test activations that are feasible but suboptimal.
    Coloring graph(n, /*linear=*/n == 3, /*permute=*/true, /*colors=*/4);
    graph.Cycle(0, n);
    const int num_rows = graph.proto.constraints_size();
    for (int i = 0; i < num_rows / 2; ++i) {
      graph.proto.mutable_constraints()->SwapElements(i, num_rows - i - 1);
    }
    CpModelProto result = graph.proto;
    ColoringCutStats stats{};
    ASSERT_NO_FATAL_FAILURE(ApplyCuts(kAll, &result, &stats));
    EXPECT_GT(n == 3 ? stats.clique_rows : stats.odd_rows, 0);
    EXPECT_EQ(stats.lower_bound, 3);
    ASSERT_EQ(result.variables_size(), graph.proto.variables_size());
    int assignments = 1;
    for (int i = 0; i < n; ++i) assignments *= graph.m;
    int feasible = 0;
    for (int code = 0; code < assignments; ++code) {
      std::vector<int64_t> x(result.variables_size(), 0);
      int digits = code;
      for (int i = 0; i < n; ++i) {
        x[graph.X(i, digits % graph.m)] = 1;
        digits /= graph.m;
      }
      for (int mask = 0; mask < (1 << graph.m); ++mask) {
        for (int j = 0; j < graph.m; ++j) x[graph.Y(j)] = (mask >> j) & 1;
        const bool before = SolutionIsFeasible(graph.proto, x);
        EXPECT_EQ(SolutionIsFeasible(result, x), before);
        feasible += before;
      }
    }
    // A proper three-color assignment allows either value of the unused y.
    EXPECT_EQ(feasible, n == 3 ? 48 : 360);
  }
}

// These counterexamples can be colored with two activations. Individual
// colors may still support valid local cuts. No cut can remove a witness.
void CheckRelaxedTriangle(const Coloring& graph) {
  CpModelProto result = graph.proto;
  ColoringCutStats stats{};
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kAll, &result, &stats));
  EXPECT_LE(stats.lower_bound, 2);
  ASSERT_EQ(result.variables_size(), graph.proto.variables_size());
  bool uses_two = false;
  std::vector<int64_t> x(result.variables_size());
  for (int mask = 0; mask < (1 << result.variables_size()); ++mask) {
    for (int i = 0; i < result.variables_size(); ++i) x[i] = (mask >> i) & 1;
    if (!SolutionIsFeasible(graph.proto, x)) continue;
    uses_two |= x[graph.Y(0)] + x[graph.Y(1)] + x[graph.Y(2)] == 2;
    ASSERT_TRUE(SolutionIsFeasible(result, x)) << mask;
  }
  EXPECT_TRUE(uses_two);
}

TEST(ColoringCutsTest, IncompleteOrNonbindingEdges) {
  for (int variant = 0; variant < 4; ++variant) {
    SCOPED_TRACE(variant);
    Coloring graph(3);
    graph.Cycle(0, 3);
    // The first edge is (0,1) in color zero. Both endpoints can now
    // use this color if vertex two takes color one.
    auto* edge = graph.proto.mutable_constraints(3);
    switch (variant) {
      case 0:
        graph.proto.mutable_constraints()->DeleteSubrange(3, 1);
        break;
      case 1:
        edge->add_enforcement_literal(graph.Y(2));
        break;
      case 2:
        edge->mutable_linear()->set_coeffs(0, -1);
        break;
      case 3:
        edge->mutable_linear()->set_coeffs(2, -2);
        break;
    }
    ASSERT_NO_FATAL_FAILURE(CheckRelaxedTriangle(graph));
  }
}

TEST(ColoringCutsTest, OptionalOrMixedPolarityAssignment) {
  for (int variant = 0; variant < 3; ++variant) {
    SCOPED_TRACE(variant);
    Coloring graph(3, /*linear=*/variant != 2);
    graph.Cycle(0, 3);
    auto* row = graph.proto.mutable_constraints(0);
    switch (variant) {
      case 0:
        row->mutable_linear()->set_domain(0, 0);
        break;
      case 1:
        row->add_enforcement_literal(graph.Y(2));
        break;
      case 2:
        row->mutable_exactly_one()->set_literals(0, -graph.X(0, 0) - 1);
        break;
    }
    ASSERT_NO_FATAL_FAILURE(CheckRelaxedTriangle(graph));
  }
}

TEST(ColoringCutsTest, DifferentCliquesAcrossColorsCannotBePooled) {
  Coloring graph(6);
  for (int j = 0; j < kColors; ++j) {
    const int start = j == 1 ? 3 : 0;
    for (int i = 0; i < 3; ++i) {
      graph.Edge(start + i, start + (i + 1) % 3, j);
    }
  }
  std::vector<int64_t> x(graph.proto.variables_size(), 0);
  x[graph.Y(0)] = x[graph.Y(1)] = 1;
  for (int i = 0; i < 6; ++i) x[graph.X(i, i < 3 ? 1 : 0)] = 1;
  ASSERT_TRUE(SolutionIsFeasible(graph.proto, x));
  ColoringCutStats stats{};
  ASSERT_NO_FATAL_FAILURE(ApplyCuts(kAll, &graph.proto, &stats));
  EXPECT_LE(stats.lower_bound, 2);
  EXPECT_TRUE(SolutionIsFeasible(graph.proto, x));
}

SatParameters SolverParameters(int flags) {
  SatParameters params;
  SetFlags(flags, &params);
  params.set_num_workers(1);
  params.set_symmetry_level(0);
  params.set_log_search_progress(true);
  params.set_log_to_stdout(false);
  params.set_log_to_response(true);
  return params;
}

TEST(ColoringPrimalTest, PublishesVerifiedSolutionAndScaledBoundInPresolve) {
  for (int flags : {0, kForced}) {
    SCOPED_TRACE(flags);
    // Include a vertex outside the seed clique and an isolated row whose
    // variables have no edge-derived column mapping.
    Coloring graph(5, /*linear=*/flags == 0, /*permute=*/true);
    graph.Cycle(0, 3);
    for (int j = 0; j < graph.m; ++j) {
      graph.Edge(1, 3, j);
      graph.proto.mutable_objective()->set_coeffs(j, 2);
    }
    graph.proto.mutable_objective()->set_scaling_factor(0.5);
    graph.proto.mutable_objective()->set_offset(8);
    auto params = SolverParameters(flags);
    EXPECT_FALSE(params.use_coloring_primal_heuristic());
    params.set_use_coloring_primal_heuristic(true);
    params.set_stop_after_presolve(true);
    if (flags == kForced) {
      params.set_num_workers(2);
      params.set_interleave_search(true);
    }
    Model model;
    model.Add(NewSatParameters(params));
    int solutions = 0;
    double last_bound = 0;
    model.Add(NewBestBoundCallback([&](double b) { last_bound = b; }));
    model.Add(NewFeasibleSolutionObserver([&](const CpSolverResponse& r) {
      ++solutions;
      EXPECT_TRUE(SolutionIsFeasible(graph.proto, r.solution()));
      EXPECT_EQ(r.objective_value(), 7);
    }));
    const auto response = SolveCpModel(graph.proto, &model);
    ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
    EXPECT_EQ(response.solution_info(), "coloring_primal");
    EXPECT_EQ(solutions, 1);
    EXPECT_EQ(last_bound, 7);
    EXPECT_EQ(response.objective_value(), 7);
    EXPECT_EQ(response.best_objective_bound(), 7);
    EXPECT_EQ(response.num_branches(), 0);
    EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
  }
}

TEST(ColoringPrimalTest, RejectsUnverifiedCandidateWithoutRestrictingSearch) {
  Coloring graph(3);
  graph.Cycle(0, 3);
  // The greedy clique assigns vertex zero to color zero. Another permutation
  // remains feasible, but this constraint rules out that first assignment.
  graph.proto.add_constraints()->mutable_bool_or()->add_literals(
      -graph.X(0, 0) - 1);
  auto params = SolverParameters(0);
  params.set_use_coloring_primal_heuristic(true);
  Model model;
  model.Add(NewSatParameters(params));
  model.Add(NewFeasibleSolutionObserver([&](const CpSolverResponse& r) {
    EXPECT_TRUE(SolutionIsFeasible(graph.proto, r.solution()));
  }));
  const auto response = SolveCpModel(graph.proto, &model);
  ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
  EXPECT_NE(response.solution_info(), "coloring_primal");
  EXPECT_EQ(response.objective_value(), 3);
  EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
}

TEST(ColoringPrimalTest, FeasibilityAloneCannotCertifyTheBound) {
  Coloring graph(3);
  graph.Cycle(0, 3);
  // The all-active three-color assignment remains feasible. Dropping even
  // one edge witness permits vertices 0 and 1 to share the first color.
  graph.proto.mutable_constraints()->DeleteSubrange(3, 1);
  auto params = SolverParameters(kForced);
  params.set_use_coloring_primal_heuristic(true);
  Model model;
  model.Add(NewSatParameters(params));
  const auto response = SolveCpModel(graph.proto, &model);
  ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
  EXPECT_NE(response.solution_info(), "coloring_primal");
  EXPECT_EQ(response.objective_value(), 2);
  EXPECT_EQ(response.best_objective_bound(), 2);
  EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
}

TEST(ColoringPrimalTest, CannotColorCliqueLargerThanPalette) {
  Coloring graph(4);
  for (int i = 0; i < 4; ++i) {
    for (int k = 0; k < i; ++k) {
      for (int j = 0; j < graph.m; ++j) graph.Edge(k, i, j);
    }
  }
  auto params = SolverParameters(0);
  params.set_use_coloring_primal_heuristic(true);
  Model model;
  model.Add(NewSatParameters(params));
  model.Add(NewFeasibleSolutionObserver(
      [](const CpSolverResponse&) { ADD_FAILURE() << "Invalid incumbent"; }));
  EXPECT_EQ(SolveCpModel(graph.proto, &model).status(),
            CpSolverStatus::INFEASIBLE);
}

TEST(ColoringPrimalTest, RespectsObjectiveDomain) {
  Coloring graph(3);
  graph.Cycle(0, 3);
  graph.proto.mutable_objective()->add_domain(0);
  graph.proto.mutable_objective()->add_domain(2);
  auto params = SolverParameters(0);
  params.set_use_coloring_primal_heuristic(true);
  Model model;
  model.Add(NewSatParameters(params));
  model.Add(NewFeasibleSolutionObserver(
      [](const CpSolverResponse&) { ADD_FAILURE() << "Invalid incumbent"; }));
  EXPECT_EQ(SolveCpModel(graph.proto, &model).status(),
            CpSolverStatus::INFEASIBLE);
}

TEST(ColoringPrimalTest, SkipsUnsupportedInputsAndParameters) {
  const auto check = [](const CpModelProto& proto, const SatParameters& params) {
    Model model;
    model.Add(NewSatParameters(params));
    const auto response = SolveCpModel(proto, &model);
    ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
    EXPECT_NE(response.solution_info(), "coloring_primal");
    EXPECT_EQ(response.objective_value(), 3);
    EXPECT_EQ(response.best_objective_bound(), 3);
    EXPECT_TRUE(SolutionIsFeasible(proto, response.solution()));
  };
  Coloring graph(3);
  graph.Cycle(0, 3);
  auto params = SolverParameters(0);
  check(graph.proto, params);
  params.set_use_coloring_primal_heuristic(true);
  Coloring slack(3, /*linear=*/false, /*permute=*/false, /*colors=*/4);
  slack.Cycle(0, 3);
  check(slack.proto, params);
  CpModelProto hinted = graph.proto;
  hinted.mutable_solution_hint()->add_vars(graph.X(0, 1));
  hinted.mutable_solution_hint()->add_values(1);
  check(hinted, params);
  CpModelProto assumed = graph.proto;
  assumed.add_assumptions(graph.X(0, 1));
  check(assumed, params);
  CpModelProto supplied = graph.proto;
  supplied.mutable_symmetry();
  check(supplied, params);
  CpModelProto extra = graph.proto;
  *extra.add_variables() = graph.proto.variables(0);
  check(extra, params);
  CpModelProto floating = graph.proto;
  floating.clear_objective();
  for (int j = 0; j < graph.m; ++j) {
    floating.mutable_floating_point_objective()->add_vars(graph.Y(j));
    floating.mutable_floating_point_objective()->add_coeffs(1.0);
  }
  check(floating, params);
  params.set_use_optimization_hints(false);
  check(graph.proto, params);
  params.set_use_optimization_hints(true);
  params.set_keep_all_feasible_solutions_in_presolve(true);
  check(graph.proto, params);
  params.set_keep_all_feasible_solutions_in_presolve(false);
  params.set_fill_tightened_domains_in_response(true);
  check(graph.proto, params);
  params.set_fill_tightened_domains_in_response(false);
  params.set_max_presolve_iterations(0);
  check(graph.proto, params);
  params.clear_max_presolve_iterations();
  params.set_cp_model_presolve(false);
  check(graph.proto, params);
}

TEST(ColoringPrimalTest, CertifiesSpareColumnsInPresolve) {
  for (int k : {2, 3}) {
    SCOPED_TRACE(k);
    // More columns than vertices. Use either one edge or a triangle with
    // a pendant vertex, with the row order independent of the column order.
    Coloring graph(k == 2 ? 2 : 4, /*linear=*/k == 2, /*permute=*/true,
                   /*colors=*/k + 3);
    if (k == 3) graph.Cycle(0, 3);
    auto* obj = graph.proto.mutable_objective();
    for (int j = 0; j < graph.m; ++j) {
      graph.Edge(1, k == 2 ? 0 : 3, j);
      obj->set_coeffs(j, 2);
    }
    obj->set_scaling_factor(-0.5);
    obj->set_offset(-20);
    auto params = SolverParameters(k == 2 ? 0 : kForced);
    EXPECT_FALSE(params.use_coloring_primal_with_slack());
    params.set_use_coloring_primal_with_slack(true);
    params.set_stop_after_presolve(true);
    Model model;
    model.Add(NewSatParameters(params));
    double bound = 0;
    model.Add(NewBestBoundCallback([&](double b) { bound = b; }));
    const auto response = SolveCpModel(graph.proto, &model);
    ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
    EXPECT_EQ(response.solution_info(), "coloring_primal");
    EXPECT_EQ(response.num_branches(), 0);
    EXPECT_EQ(response.objective_value(), 10 - k);
    EXPECT_EQ(response.best_objective_bound(), 10 - k);
    EXPECT_EQ(bound, 10 - k);
    ASSERT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
    int active = 0;
    for (int j = 0; j < graph.m; ++j) active += response.solution(graph.Y(j));
    EXPECT_EQ(active, k);
  }
}

TEST(ColoringPrimalTest, SpareColumnsRequireMatchingProofAndFeasibleSolution) {
  const auto check = [](const CpModelProto& proto, int optimum) {
    auto params = SolverParameters(kForced);
    params.set_use_coloring_primal_with_slack(true);
    Model model;
    model.Add(NewSatParameters(params));
    const auto response = SolveCpModel(proto, &model);
    ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
    EXPECT_NE(response.solution_info(), "coloring_primal");
    EXPECT_EQ(response.objective_value(), optimum);
    EXPECT_EQ(response.best_objective_bound(), optimum);
    EXPECT_TRUE(SolutionIsFeasible(proto, response.solution()));
  };
  Coloring odd(5, /*linear=*/true, /*permute=*/false, /*colors=*/4);
  odd.Cycle(0, 5);
  check(odd.proto, 3);  // A two-vertex clique cannot certify this coloring.

  Coloring graph(3, /*linear=*/false, /*permute=*/false, /*colors=*/4);
  graph.Cycle(0, 3);
  CpModelProto restricted = graph.proto;
  restricted.mutable_objective()->add_domain(4);
  restricted.mutable_objective()->add_domain(4);
  check(restricted, 4);
  CpModelProto forbidden = graph.proto;
  forbidden.add_constraints()->mutable_bool_or()->add_literals(
      -graph.X(0, 0) - 1);
  check(forbidden, 3);  // A different permutation is feasible.

  CpModelProto weighted = graph.proto;
  weighted.mutable_objective()->set_coeffs(0, 9);
  check(weighted, 3);  // Greedily using the first column costs too much.
  CpModelProto repeated = graph.proto;
  repeated.mutable_objective()->set_vars(3, graph.Y(0));
  check(repeated, 2);  // Column 3 is free and column 0 is charged twice.

  // Removing the first column's edge witnesses allows all vertices to use
  // it without activating any column. The other three triangles prove no LB.
  for (int i = 2; i >= 0; --i) {
    graph.proto.mutable_constraints()->DeleteSubrange(graph.n + i * graph.m, 1);
  }
  check(graph.proto, 0);
}

TEST(ColoringPrimalTest, FailedAttemptSharesTheGraphWithCuts) {
  for (const int flags : {0, kForced, kAll}) {
    SCOPED_TRACE(flags);
    Coloring graph(5, /*linear=*/true);
    graph.Cycle(0, 5);  // Two colors fail. The odd cycle still forces three.
    auto params = SolverParameters(flags);
    params.set_use_coloring_primal_with_slack(true);
    Model model;
    model.Add(NewSatParameters(params));
    const auto response = SolveCpModel(graph.proto, &model);
    ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
    EXPECT_EQ(response.objective_value(), 3);
    EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
    const auto& log = response.solve_log();
    EXPECT_NE(log.find("[ColoringGraph] normalized"), std::string::npos);
    EXPECT_EQ(log.find("[ColoringGraph] working"), std::string::npos);
    EXPECT_EQ(log.find("[ColoringCuts]") != std::string::npos, flags != 0);
    if (flags != 0) EXPECT_NE(log.find("bound=3 time="), std::string::npos);
  }
}

TEST(ColoringPrimalTest, ReusesNormalizedEdgesWithZeroTerms) {
  Coloring graph(3, /*linear=*/true);
  graph.Cycle(0, 3);
  for (int i = 3; i < graph.proto.constraints_size(); ++i) {
    auto* edge = graph.proto.mutable_constraints(i)->mutable_linear();
    edge->add_vars(graph.X(0, 0));
    edge->add_coeffs(0);
  }
  auto params = SolverParameters(kForced);
  params.set_use_coloring_primal_with_slack(true);
  for (bool forbid_first : {false, true}) {
    if (forbid_first) {
      graph.proto.add_constraints()->mutable_bool_or()->add_literals(
          -graph.X(0, 0) - 1);
    }
    Model model;
    model.Add(NewSatParameters(params));
    const auto response = SolveCpModel(graph.proto, &model);
    ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
    EXPECT_EQ(response.objective_value(), 3);
    EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
    EXPECT_EQ(response.solution_info() == "coloring_primal", !forbid_first);
    EXPECT_EQ(response.solve_log().find("[ColoringGraph] working"),
              std::string::npos);
    EXPECT_EQ(response.solve_log().find("bound=3 time=") != std::string::npos,
              forbid_first);
  }
}

TEST(ColoringPrimalTest, RetryLevelsCertifyDifferentGraphs) {
  // In all three cases the first seed is {0, 1, 2}. The last two columns
  // are spare. Exercise the actual presolve path without subsequent search.
  for (int required : {1, 2, 3}) {
    Coloring graph(required == 3 ? 7 : 6, /*linear=*/true, /*permute=*/false,
                   /*colors=*/5);
    graph.Cycle(0, 3);
    graph.Cycle(3, 3);
    std::vector<std::pair<int, int>> links;
    if (required == 1) {
      // DSATUR visits 5 before 4. Counting neighbors instead gets stuck.
      links = {{0, 4}, {1, 3}, {2, 5}};
    } else if (required == 2) {
      // Move 3 from color 0 to 1 to make room for 5.
      links = {{1, 4}, {1, 5}, {2, 3}};
    } else {
      // The first saturation order fails even with one-vertex repairs.
      links = {{0, 6}, {2, 4}, {3, 6}, {5, 6}};
    }
    for (auto [u, v] : links) {
      for (int j = 0; j < graph.m; ++j) graph.Edge(u, v, j);
    }
    for (int level = 0; level <= 3; ++level) {
      SCOPED_TRACE(required);
      SCOPED_TRACE(level);
      auto params = SolverParameters(kForced);
      params.set_stop_after_presolve(true);
      params.set_use_coloring_primal_with_slack(true);
      params.set_coloring_primal_retry_level(level);
      Model model;
      model.Add(NewSatParameters(params));
      const auto response = SolveCpModel(graph.proto, &model);
      EXPECT_NE(response.status(), CpSolverStatus::MODEL_INVALID);
      EXPECT_EQ(response.solution_info() == "coloring_primal", level >= required);
      const auto& log = response.solve_log();
      EXPECT_EQ(log.find("[ColoringRetry]") != std::string::npos, level != 0);
      EXPECT_EQ(log.find("[ColoringGraph] working"), std::string::npos);
      if (level < required) continue;
      ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
      EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
      EXPECT_EQ(response.num_branches(), 0);
      EXPECT_EQ(response.objective_value(), 3);
      EXPECT_EQ(response.best_objective_bound(), 3);
      if (required == 2) {
        EXPECT_NE(log.find("tries=1 repairs=1 winner=1"), std::string::npos);
      }
    }
  }
}

TEST(ColoringPrimalTest, RetryChecksEveryCandidateAndRespectsGuards) {
  Coloring graph(3, /*linear=*/true, /*permute=*/false, /*colors=*/4);
  graph.Cycle(0, 3);
  // The first activation must be off. A relabeling within the initial three
  // colors cannot meet this restriction. A different palette can.
  graph.proto.add_constraints()->mutable_bool_or()->add_literals(
      -graph.Y(0) - 1);
  auto params = SolverParameters(0);
  EXPECT_EQ(params.coloring_primal_retry_level(), 0);
  params.set_coloring_primal_retry_level(3);
  auto solve = [&]() {
    Model model;
    model.Add(NewSatParameters(params));
    model.Add(NewFeasibleSolutionObserver([&](const CpSolverResponse& r) {
      EXPECT_TRUE(SolutionIsFeasible(graph.proto, r.solution()));
    }));
    return SolveCpModel(graph.proto, &model);
  };
  EXPECT_EQ(solve().solve_log().find("[ColoringRetry]"), std::string::npos);
  params.set_use_coloring_primal_with_slack(true);
  const auto result = solve();
  ASSERT_EQ(result.status(), CpSolverStatus::OPTIMAL);
  EXPECT_EQ(result.solution_info(), "coloring_primal");
  EXPECT_EQ(result.solution(graph.Y(0)), 0);
  EXPECT_EQ(result.objective_value(), 3);
  EXPECT_NE(result.solve_log().find("winner=3"), std::string::npos);
  graph.proto.mutable_solution_hint()->add_vars(graph.Y(0));
  graph.proto.mutable_solution_hint()->add_values(0);
  EXPECT_EQ(solve().solve_log().find("[ColoringRetry]"), std::string::npos);
  graph.proto.clear_solution_hint();
  graph.proto.mutable_objective()->add_domain(4);
  graph.proto.mutable_objective()->add_domain(4);
  EXPECT_EQ(solve().status(), CpSolverStatus::INFEASIBLE);
  for (int level : {-1, 4}) {
    params.set_coloring_primal_retry_level(level);
    EXPECT_EQ(solve().status(), CpSolverStatus::MODEL_INVALID);
  }
}

TEST(ColoringPrimalTest, KempeExchangeAfterFourFailedStarts) {
  // At vertex 5 exchange colors 0 and 2 in the component {6, 8, 9}.
  Coloring graph(10, true, false, 5);
  const std::vector<std::pair<int, int>> edges = {
      {0, 1}, {0, 7}, {1, 6}, {1, 7}, {1, 9}, {2, 6}, {2, 8}, {2, 9},
      {3, 4}, {3, 5}, {3, 6}, {3, 7}, {3, 8}, {5, 7}, {5, 9}, {6, 8},
      {6, 9}};
  for (auto [i, j] : edges) {
    for (int c = 0; c < graph.m; ++c) graph.Edge(i, j, c);
  }
  auto params = SolverParameters(0);
  EXPECT_FALSE(params.use_coloring_kempe());
  EXPECT_FALSE(params.add_coloring_search_bound());
  params.set_use_coloring_primal_with_slack(true);
  params.set_coloring_primal_retry_level(3);
  params.set_stop_after_presolve(true);
  auto solve = [&]() {
    Model model;
    model.Add(NewSatParameters(params));
    return SolveCpModel(graph.proto, &model);
  };
  EXPECT_NE(solve().solution_info(), "coloring_primal");
  params.set_use_coloring_kempe(true);
  auto r = solve();
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_EQ(r.solution_info(), "coloring_primal");
  EXPECT_TRUE(SolutionIsFeasible(graph.proto, r.solution()));
  EXPECT_EQ(r.objective_value(), 3);
  EXPECT_EQ(r.best_objective_bound(), 3);
  EXPECT_EQ(r.num_branches(), 0);
  EXPECT_NE(r.solve_log().find("tries=1 swaps=1 winner=1"), std::string::npos);
  EXPECT_EQ(r.solve_log().find("[ColoringBound]"), std::string::npos);
  // The first two palettes cannot give the same verified solution.
  graph.proto.add_constraints()->mutable_bool_or()->add_literals(
      -graph.X(0, 0) - 1);
  r = solve();
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_TRUE(SolutionIsFeasible(graph.proto, r.solution()));
  EXPECT_NE(r.solve_log().find("tries=3 swaps=2 winner=3"), std::string::npos);
  params.clear_use_coloring_primal_with_slack();
  params.clear_coloring_primal_retry_level();
  EXPECT_EQ(solve().solution_info(), "coloring_primal");
  graph.proto.mutable_solution_hint()->add_vars(graph.Y(0));
  graph.proto.mutable_solution_hint()->add_values(1);
  EXPECT_EQ(solve().solve_log().find("[ColoringKempe]"), std::string::npos);
}

TEST(ColoringCutsTest, SearchIndependentlyExcludesTooFewColors) {
  // A 5-cycle joined to zero, one or two universal vertices has clique
  // number 2+h and chromatic number 3+h, even with spare columns.
  for (int h : {0, 1, 2}) {
    Coloring graph(5 + h, true, true, 6);
    graph.Cycle(0, 5);
    for (int i = 5; i < graph.n; ++i) {
      for (int j = 0; j < i; ++j) {
        for (int c = 0; c < graph.m; ++c) graph.Edge(j, i, c);
      }
    }
    CpModelProto copy = graph.proto;
    Model model;
    model.GetOrCreate<SatParameters>()->set_add_coloring_search_bound(true);
    CpModelProto mapping;
    PresolveContext context(&model, &copy, &mapping);
    ASSERT_EQ(context.InitializeNewDomains(), kOk);
    context.ReadObjectiveFromProto();
    const auto stats = AddColoringCuts(&context);
    EXPECT_EQ(stats.lower_bound, 3 + h);
    ASSERT_EQ(copy.constraints_size(), graph.proto.constraints_size() + 1);
    EXPECT_EQ(copy.constraints(copy.constraints_size() - 1).linear().domain(0),
              3 + h);
    auto params = SolverParameters(0);
    params.set_add_coloring_search_bound(true);
    params.set_use_coloring_primal_with_slack(true);
    params.set_stop_after_presolve(true);
    Model solve;
    solve.Add(NewSatParameters(params));
    const auto r = SolveCpModel(graph.proto, &solve);
    ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
    EXPECT_EQ(r.solution_info(), "coloring_primal");
    EXPECT_TRUE(SolutionIsFeasible(graph.proto, r.solution()));
    EXPECT_EQ(r.objective_value(), 3 + h);
    EXPECT_EQ(r.best_objective_bound(), 3 + h);
    EXPECT_EQ(r.num_branches(), 0);
    EXPECT_EQ(r.solve_log().find("[ColoringKempe]"), std::string::npos);
  }
}

TEST(ColoringCutsTest, SearchBoundSurvivesFailedOrIncompleteAssignments) {
  Coloring graph(5, true, false, 4);
  graph.Cycle(0, 5);
  auto params = SolverParameters(0);
  params.set_add_coloring_search_bound(true);
  params.set_use_coloring_kempe(true);
  auto solve = [&]() {
    Model model;
    model.Add(NewSatParameters(params));
    return SolveCpModel(graph.proto, &model);
  };
  // An abstract graph solution using three colors violates this objective.
  graph.proto.mutable_objective()->add_domain(4);
  graph.proto.mutable_objective()->add_domain(4);
  auto r = solve();
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_NE(r.solution_info(), "coloring_primal");
  EXPECT_EQ(r.objective_value(), 4);
  EXPECT_NE(r.solve_log().find("seed=2 lower=3"), std::string::npos);
  graph.proto.mutable_objective()->clear_domain();
  for (int i = 0; i < 4; ++i) {
    auto* var = graph.proto.add_variables();
    var->add_domain(0);
    var->add_domain(1);
  }
  r = solve();
  EXPECT_NE(r.solution_info(), "coloring_primal");
  EXPECT_NE(r.solve_log().find("odd=0 bound=3"), std::string::npos);
  EXPECT_EQ(r.objective_value(), 3);
}

TEST(ColoringCutsTest, InterruptedGraphSearchKeepsCertifiedScaledBound) {
  // Mycielski lifts of C5 preserve the largest clique of size two and
  // increase the chromatic number by one at each step.
  int n = 5;
  std::vector<std::pair<int, int>> edges = {
      {0, 1}, {1, 2}, {2, 3}, {3, 4}, {0, 4}};
  for (int step = 0; step < 4; ++step) {
    const int count = edges.size();
    for (int i = 0; i < count; ++i) {
      const auto [a, b] = edges[i];
      edges.emplace_back(a, b + n);
      edges.emplace_back(b, a + n);
    }
    for (int i = n; i < 2 * n; ++i) edges.emplace_back(i, 2 * n);
    n = 2 * n + 1;
  }
  Coloring graph(n, true, false, 9);
  for (auto [a, b] : edges) {
    for (int j = 0; j < graph.m; ++j) graph.Edge(a, b, j);
  }
  auto* obj = graph.proto.mutable_objective();
  for (int j = 0; j < graph.m; ++j) obj->set_coeffs(j, 3);
  obj->set_offset(2);
  for (double scale : {2.0, -2.0}) {
    obj->set_scaling_factor(scale);
    auto params = SolverParameters(kForced);
    params.set_use_coloring_primal_with_slack(true);
    params.set_add_coloring_search_bound(true);
    params.set_stop_after_presolve(true);
    Model model;
    model.Add(NewSatParameters(params));
    const auto r = SolveCpModel(graph.proto, &model);
    EXPECT_EQ(r.status(), CpSolverStatus::UNKNOWN);
    EXPECT_NE(r.solve_log().find("nodes=512 found=0"), std::string::npos);
    EXPECT_NE(r.solve_log().find("odd=0 bound=0"), std::string::npos);
    // Three colors are impossible. The partial search cannot exclude seven.
    EXPECT_GE(r.inner_objective_lower_bound(), 3 * 4);
    EXPECT_LE(r.inner_objective_lower_bound(), 3 * 7);
    EXPECT_EQ(r.best_objective_bound(),
              scale * (2 + r.inner_objective_lower_bound()));
  }
}

TEST(ColoringCutsIntegrationTest, AllSwitchesWithoutSymmetryDetection) {
  for (int n : {3, 5}) {
    SCOPED_TRACE(n);
    Coloring graph(n, /*linear=*/n == 5, /*permute=*/false, /*colors=*/4);
    graph.Cycle(0, n);
    for (int flags = 0; flags <= kAll; ++flags) {
      SCOPED_TRACE(flags);
      Model model;
      model.Add(NewSatParameters(SolverParameters(flags)));
      const auto response = SolveCpModel(graph.proto, &model);
      ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
      EXPECT_EQ(response.objective_value(), 3);
      EXPECT_EQ(response.best_objective_bound(), 3);
      EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
      // Each of these graphs has exactly one relevant vertex set. Verify
      // all four activations reached the real presolve pass.
      const int cliques = n == 3 && (flags & kClique) ? graph.m : 0;
      const int odd = n == 5 && (flags & kOdd) ? graph.m : 0;
      // Four available colors leave slack. Only the unconditional bound
      // should fire, including when both bound switches are enabled.
      const int bound = flags & kBound ? 3 : 0;
      if (!bound) {
        EXPECT_EQ(response.solve_log().find("coloring: activation lower bound"),
                  std::string::npos);
      }
      if (flags == 0) {
        EXPECT_EQ(response.solve_log().find("[ColoringCuts]"), std::string::npos);
      } else if (cliques || odd || bound) {
        const std::string marker = "[ColoringCuts] clique=" +
                                   std::to_string(cliques) +
                                   " odd=" + std::to_string(odd) +
                                   " bound=" + std::to_string(bound);
        EXPECT_NE(response.solve_log().find(marker), std::string::npos)
            << response.solve_log();
      }
    }
  }
}

TEST(ColoringCutsIntegrationTest, TwoColorsCannotCoverFiveCycle) {
  Coloring graph(5, /*linear=*/false, /*permute=*/false, /*colors=*/2);
  graph.Cycle(0, 5);
  for (int flags = 0; flags <= kAll; ++flags) {
    Model model;
    model.Add(NewSatParameters(SolverParameters(flags)));
    EXPECT_EQ(SolveCpModel(graph.proto, &model).status(),
              CpSolverStatus::INFEASIBLE)
        << flags;
  }
}

TEST(ColoringCutsIntegrationTest, ObjectiveScalingAndOffset) {
  for (int m : {3, 4}) {
    Coloring graph(5, /*linear=*/true, /*permute=*/true, m);
    graph.Cycle(0, 5);
    auto* obj = graph.proto.mutable_objective();
    for (int j = 0; j < graph.m; ++j) obj->set_coeffs(j, 2);
    obj->set_scaling_factor(0.5);
    obj->set_offset(8);
    for (int flags : {0, kBound, kForced, kAll}) {
      Model model;
      model.Add(NewSatParameters(SolverParameters(flags)));
      const auto response = SolveCpModel(graph.proto, &model);
      ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
      EXPECT_EQ(response.objective_value(), 7);
      EXPECT_EQ(response.best_objective_bound(), 7);
      EXPECT_TRUE(SolutionIsFeasible(graph.proto, response.solution()));
      if (flags == kForced) {
        const std::string event = "[ColoringCuts] clique=0 odd=0 bound=3";
        EXPECT_EQ(response.solve_log().find(event) != std::string::npos, m == 3);
      }
    }
  }
}

TEST(ColoringCutsIntegrationTest, ForcedBoundRespectsSuppliedSymmetry) {
  Coloring graph(3);
  graph.Cycle(0, 3);
  graph.proto.mutable_symmetry();
  Model model;
  model.Add(NewSatParameters(SolverParameters(kForced)));
  const auto response = SolveCpModel(graph.proto, &model);
  ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
  EXPECT_EQ(response.objective_value(), 3);
  EXPECT_EQ(response.solve_log().find("[ColoringCuts]"), std::string::npos);
}

TEST(ColoringCutsIntegrationTest, DisabledPresolveBypassesCuts) {
  Coloring graph(5);
  graph.Cycle(0, 5);
  Model model;
  auto params = SolverParameters(kAll);
  params.set_cp_model_presolve(false);
  model.Add(NewSatParameters(params));
  const auto response = SolveCpModel(graph.proto, &model);
  ASSERT_EQ(response.status(), CpSolverStatus::OPTIMAL);
  EXPECT_EQ(response.objective_value(), 3);
  EXPECT_EQ(response.solve_log().find("[ColoringCuts]"), std::string::npos);
}

TEST(ColoringCutsIntegrationTest, EnumerateEveryActivation) {
  Coloring graph(3, /*linear=*/false, /*permute=*/false, /*colors=*/4);
  graph.Cycle(0, 3);
  graph.proto.clear_objective();
  std::set<std::vector<int64_t>> solutions;
  Model model;
  auto params = SolverParameters(kAll);
  params.set_enumerate_all_solutions(true);
  params.set_use_coloring_primal_heuristic(true);
  model.Add(NewSatParameters(params));
  model.Add(NewFeasibleSolutionObserver([&](const CpSolverResponse& r) {
    EXPECT_TRUE(SolutionIsFeasible(graph.proto, r.solution()));
    EXPECT_TRUE(solutions.emplace(r.solution().begin(), r.solution().end())
                    .second);
  }));
  EXPECT_EQ(SolveCpModel(graph.proto, &model).status(), CpSolverStatus::OPTIMAL);
  // 4 * 3 * 2 possible assignments, with a free activation for the last color.
  EXPECT_EQ(solutions.size(), 48);
}

}  // namespace
}  // namespace sat
}  // namespace operations_research
