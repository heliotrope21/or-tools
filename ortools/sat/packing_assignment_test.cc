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

#include <algorithm>
#include <cstdint>
#include <limits>
#include <string>
#include <vector>

#include "gtest/gtest.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_solver.h"
#include "ortools/sat/model.h"
#include "ortools/sat/sat_parameters.pb.h"

namespace operations_research {
namespace sat {
namespace {

constexpr char kSource[] = "packing_assignment";
constexpr char kLog[] = "[PackingAssignment]";
constexpr int64_t kMin = std::numeric_limits<int64_t>::min();

SatParameters Parameters(bool symmetry, bool bounds) {
  SatParameters params;
  params.set_num_workers(1);
  params.set_symmetry_level(2);
  params.set_stop_after_presolve(true);
  params.set_log_search_progress(true);
  params.set_log_to_stdout(false);
  params.set_log_to_response(true);
  params.set_use_packing_symmetry(symmetry);
  params.set_use_packing_bounds(bounds);
  return params;
}

CpSolverResponse RunPacking(const CpModelProto& proto,
                            const SatParameters& params) {
  Model model;
  model.Add(NewSatParameters(params));
  model.Add(NewFeasibleSolutionObserver([&](const CpSolverResponse& response) {
    EXPECT_TRUE(SolutionIsFeasible(proto, response.solution()));
  }));
  return SolveCpModel(proto, &model);
}

void ExpectCertificate(const CpModelProto& proto, const SatParameters& params,
                       double optimum) {
  const CpSolverResponse r = RunPacking(proto, params);
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_EQ(r.solution_info(), kSource);
  EXPECT_NE(r.solve_log().find(kLog), std::string::npos);
  EXPECT_TRUE(SolutionIsFeasible(proto, r.solution()));
  EXPECT_EQ(r.objective_value(), optimum);
  EXPECT_EQ(r.best_objective_bound(), optimum);
  EXPECT_EQ(r.num_branches(), 0);
  EXPECT_EQ(r.num_conflicts(), 0);
  EXPECT_EQ(r.num_lp_iterations(), 0);
}

void AddVariable(CpModelProto* proto, int upper) {
  auto* var = proto->add_variables();
  var->add_domain(0);
  var->add_domain(upper);
}

LinearConstraintProto* AddRow(CpModelProto* proto, int64_t lb, int64_t ub) {
  auto* row = proto->add_constraints()->mutable_linear();
  row->add_domain(lb);
  row->add_domain(ub);
  return row;
}

void AddTerm(LinearConstraintProto* row, int index, int weight) {
  row->add_vars(index);
  row->add_coeffs(weight);
}

void AddAssignments(CpModelProto* proto, int n, int m) {
  for (int i = 0; i < n; ++i) {
    auto* row = AddRow(proto, 1, 1);
    for (int j = 0; j < m; ++j) {
      AddTerm(row, proto->variables_size(), 1);
      AddVariable(proto, 1);
    }
  }
}

// Each weight-six job needs its own bin and can take one weight-four job.
// In the makespan variant all columns share a single load variable.
CpModelProto Balanced(bool makespan = false) {
  const int m = makespan ? 3 : 4;
  const int offset = makespan ? 1 : m;
  CpModelProto proto;
  for (int j = 0; j < offset; ++j) {
    AddVariable(&proto, makespan ? 30 : 1);
    proto.mutable_objective()->add_vars(j);
    proto.mutable_objective()->add_coeffs(1);
  }
  AddAssignments(&proto, 6, m);
  for (int j = 0; j < m; ++j) {
    auto* row = AddRow(&proto, kMin, 0);
    AddTerm(row, makespan ? 0 : j, makespan ? -1 : -10);
    for (int i = 0; i < 6; ++i) {
      AddTerm(row, offset + i * m + j, i < 3 ? 6 : 4);
    }
  }
  return proto;
}

using Matrix = std::vector<std::vector<int>>;

CpModelProto Assignment(const Matrix& weights, const Matrix& costs,
                        const std::vector<int>& capacity) {
  const int n = weights.size();
  const int m = capacity.size();
  CpModelProto proto;
  AddAssignments(&proto, n, m);
  for (int j = 0; j < m; ++j) {
    auto* row = AddRow(&proto, kMin, capacity[j]);
    for (int i = 0; i < n; ++i) {
      AddTerm(row, i * m + j, weights[i][j]);
      proto.mutable_objective()->add_vars(i * m + j);
      proto.mutable_objective()->add_coeffs(costs[i][j]);
    }
  }
  return proto;
}

TEST(PackingAssignmentTest, IndependentSwitchesAndDefault) {
  EXPECT_FALSE(SatParameters().use_packing_symmetry());
  EXPECT_FALSE(SatParameters().use_packing_bounds());
  const CpModelProto proto = Balanced();
  const auto off = RunPacking(proto, Parameters(false, false));
  EXPECT_NE(off.solution_info(), kSource);
  EXPECT_EQ(off.solve_log().find(kLog), std::string::npos);
  ExpectCertificate(proto, Parameters(true, false), 3);
  ExpectCertificate(proto, Parameters(false, true), 3);
  ExpectCertificate(proto, Parameters(true, true), 3);
}

TEST(PackingAssignmentTest, CommonMakespanAndObjectiveScaling) {
  CpModelProto proto = Balanced(/*makespan=*/true);
  ExpectCertificate(proto, Parameters(false, true), 10);
  proto.mutable_objective()->set_offset(8);
  proto.mutable_objective()->set_scaling_factor(-0.5);
  ExpectCertificate(proto, Parameters(false, true), -9);
}

TEST(PackingAssignmentTest, DeferredBoundAndCanonicalSearchAreIndependent) {
  // FFD and BFD both leave two bins of load nine before the last item.
  // Canonical search instead finds {6,2,2} and {5,3,2}.
  auto proto = Balanced();
  const std::vector<int> weights = {6, 5, 3, 2, 2, 2};
  for (int j = 0; j < 4; ++j) {
    auto* row = proto.mutable_constraints(6 + j)->mutable_linear();
    for (int i = 0; i < 6; ++i) row->set_coeffs(i + 1, weights[i]);
    proto.mutable_objective()->set_coeffs(j, 3);
  }
  proto.mutable_objective()->set_offset(2);
  for (double scale : {2.0, -2.0}) {
    proto.mutable_objective()->set_scaling_factor(scale);
    auto params = Parameters(false, true);
    params.set_symmetry_level(0);
    const auto r = RunPacking(proto, params);
    EXPECT_NE(r.solve_log().find("early=0"), std::string::npos);
    EXPECT_EQ(r.inner_objective_lower_bound(), 6);
    EXPECT_EQ(r.best_objective_bound(), scale * 8);
    ExpectCertificate(proto, Parameters(true, false), scale * 8);
    ExpectCertificate(proto, Parameters(true, true), scale * 8);
  }
}

TEST(PackingAssignmentTest, PackingBoundCountsIncompatibleLargeItems) {
  auto proto = Balanced();
  for (int j = 0; j < 4; ++j) {
    auto* row = proto.mutable_constraints(6 + j)->mutable_linear();
    // Four items of size six need four bins despite total volume 26.
    for (int i = 0; i < 6; ++i) row->set_coeffs(i + 1, i < 4 ? 6 : 1);
  }
  ExpectCertificate(proto, Parameters(false, true), 4);
  const auto s = RunPacking(proto, Parameters(true, false));
  EXPECT_NE(s.solution_info(), kSource);
  EXPECT_NE(s.solve_log().find("basic=3 target=3"), std::string::npos);
}

TEST(PackingAssignmentTest, UnitCapacityWithDistinctCosts) {
  // The two cheapest choices for jobs 1 and 2 compete for column 0.
  // Exchanging these columns would change the objective.
  const CpModelProto proto = Assignment(
      Matrix(3, std::vector<int>(3, 1)), {{7, 1, 7}, {3, 6, 8}, {2, 9, 5}},
      {1, 1, 1});
  auto params = Parameters(true, false);
  params.set_stop_after_presolve(false);
  const auto r = RunPacking(proto, params);
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_NE(r.solution_info(), kSource);
  EXPECT_EQ(r.objective_value(), 9);
  EXPECT_EQ(r.solve_log().find(kLog), std::string::npos);
  ExpectCertificate(proto, Parameters(false, true), 9);
}

TEST(PackingAssignmentTest, RectangularMatchingWithZeroAndNegativeCosts) {
  const CpModelProto proto = Assignment(
      Matrix(3, std::vector<int>(4, 1)),
      {{0, 1, 9, -2}, {3, 6, 8, -3}, {2, -1, 5, 1}}, {1, 1, 1, 1});
  ExpectCertificate(proto, Parameters(false, true), -4);
}

TEST(PackingAssignmentTest, NegativeCostsAgreeWithExhaustiveAssignment) {
  const Matrix weights = {{2, 3, 3}, {4, 2, 5}, {3, 2, 3}, {5, 4, 3}};
  const Matrix costs = {{-8, -6, -4}, {-7, -2, -4}, {-11, -5, -3},
                        {-8, -10, -6}};
  const std::vector<int> capacity = {5, 4, 6};
  const CpModelProto proto = Assignment(weights, costs, capacity);
  int optimum = std::numeric_limits<int>::max();
  for (int code = 0; code < 81; ++code) {
    int choice = code;
    int value = 0;
    std::vector<int> left = capacity;
    for (int i = 0; i < 4; ++i) {
      const int j = choice % 3;
      choice /= 3;
      left[j] -= weights[i][j];
      value += costs[i][j];
    }
    if (*std::min_element(left.begin(), left.end()) >= 0) {
      optimum = std::min(optimum, value);
    }
  }
  ASSERT_LT(optimum, 0);
  for (bool symmetry : {false, true}) {
    auto params = Parameters(symmetry, true);
    params.set_stop_after_presolve(false);
    const auto r = RunPacking(proto, params);
    ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
    EXPECT_TRUE(SolutionIsFeasible(proto, r.solution()));
    EXPECT_EQ(r.objective_value(), optimum);
    EXPECT_EQ(r.best_objective_bound(), optimum);
  }
}

TEST(PackingAssignmentTest, PreservesConstraintsOutsideTheMatrix) {
  CpModelProto proto = Balanced();
  // Forbid the canonical first item in the first bin. A column permutation
  // still packs all items into three bins.
  AddTerm(AddRow(&proto, kMin, 0), 4, 1);
  auto params = Parameters(true, true);
  params.set_stop_after_presolve(false);
  const auto r = RunPacking(proto, params);
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_NE(r.solution_info(), kSource);
  EXPECT_EQ(r.solution(4), 0);
  EXPECT_EQ(r.objective_value(), 3);
  EXPECT_TRUE(SolutionIsFeasible(proto, r.solution()));
}

TEST(PackingAssignmentTest, RespectsUserInputAndPresolveGuards) {
  const auto skip = [](const CpModelProto& proto, const SatParameters& params) {
    const auto r = RunPacking(proto, params);
    EXPECT_NE(r.status(), CpSolverStatus::MODEL_INVALID);
    EXPECT_NE(r.solution_info(), kSource);
    EXPECT_EQ(r.solve_log().find(kLog), std::string::npos);
  };
  const CpModelProto proto = Balanced();
  auto params = Parameters(true, true);
  CpModelProto hinted = proto;
  hinted.mutable_solution_hint()->add_vars(4);
  hinted.mutable_solution_hint()->add_values(0);
  skip(hinted, params);
  CpModelProto supplied = proto;
  supplied.mutable_symmetry();
  skip(supplied, params);
  CpModelProto assumed = proto;
  assumed.add_assumptions(4);
  skip(assumed, params);
  params.set_cp_model_presolve(false);
  skip(proto, params);
  params = Parameters(true, false);
  params.set_symmetry_level(0);
  skip(proto, params);
  params.set_use_packing_bounds(true);
  ExpectCertificate(proto, params, 3);
}

SatParameters ExpandedParameters() {
  auto params = Parameters(true, true);
  params.set_use_packing_extended_recognition(true);
  params.set_use_packing_repair(true);
  params.set_use_adaptive_assignment_bounds(true);
  return params;
}

TEST(PackingAssignmentTest, ExtendedProbesAreOptIn) {
  auto proto = Balanced();
  EXPECT_FALSE(SatParameters().use_packing_extended_recognition());
  EXPECT_FALSE(SatParameters().use_packing_repair());
  EXPECT_FALSE(SatParameters().use_adaptive_assignment_bounds());
  // Turn each capacity row into an equality with a nonnegative slack.
  for (int j = 0; j < 4; ++j) {
    AddVariable(&proto, 10);
    auto* row = proto.mutable_constraints(6 + j)->mutable_linear();
    AddTerm(row, proto.variables_size() - 1, 1);
    row->set_domain(0, 0);
  }
  for (int j = 0; j < 3; ++j) {
    auto* row = AddRow(&proto, 0, std::numeric_limits<int64_t>::max());
    AddTerm(row, j, 1);
    AddTerm(row, j + 1, -1);
  }
  const auto original = RunPacking(proto, Parameters(true, true));
  EXPECT_EQ(original.solve_log().find(kLog), std::string::npos);
  ExpectCertificate(proto, ExpandedParameters(), 3);
  // Filling a slack is only valid if its actual domain allows that value.
  for (int j = 0; j < 4; ++j) {
    proto.mutable_variables(28 + j)->set_domain(0, 1);
  }
  EXPECT_NE(RunPacking(proto, ExpandedParameters()).solution_info(), kSource);
}

TEST(PackingAssignmentTest, CapacitatedMatchingAndForbiddenOptimum) {
  auto proto = Assignment(Matrix(4, std::vector<int>(2, 2)),
                          {{-3, 4}, {-2, 3}, {1, 2}, {1, 4}}, {5, 4});
  ExpectCertificate(proto, ExpandedParameters(), 1);
  const auto r = RunPacking(proto, ExpandedParameters());
  EXPECT_NE(r.solve_log().find("slots=4"), std::string::npos);
  // The minimum increases by four when the cheapest edge is forbidden.
  AddTerm(AddRow(&proto, kMin, 0), 0, 1);
  auto params = ExpandedParameters();
  ExpectCertificate(proto, params, 5);
  AddTerm(AddRow(&proto, kMin, 0), 2, 1);
  AddTerm(AddRow(&proto, kMin, 0), 4, 1);
  // Three jobs now compete for two slots. No augmenting path exists.
  params.set_stop_after_presolve(false);
  const auto constrained = RunPacking(proto, params);
  ASSERT_EQ(constrained.status(), CpSolverStatus::INFEASIBLE);
  EXPECT_NE(constrained.solution_info(), kSource);
}

TEST(PackingAssignmentTest, RepairDoesNotRequireSymmetry) {
  auto proto = Balanced();
  const int weights[] = {6, 5, 3, 2, 2, 2};
  for (int j = 0; j < 4; ++j) {
    auto* row = proto.mutable_constraints(6 + j)->mutable_linear();
    for (int i = 0; i < 6; ++i) row->set_coeffs(i + 1, weights[i]);
  }
  auto params = Parameters(false, true);
  params.set_symmetry_level(0);
  params.set_use_packing_repair(true);
  ExpectCertificate(proto, params, 2);
  EXPECT_NE(RunPacking(proto, params).solve_log().find("repaired=1"),
            std::string::npos);
}

TEST(PackingAssignmentTest, OverlappingResourcesAndFloatingObjectiveGuard) {
  CpModelProto proto;
  AddVariable(&proto, 20);
  AddAssignments(&proto, 4, 2);
  for (int r = 0; r < 3; ++r) {
    auto* row = AddRow(&proto, 0, std::numeric_limits<int64_t>::max());
    AddTerm(row, 0, 1);
    for (int i = 0; i < 4; ++i) {
      if (r < 2) {
        AddTerm(row, 1 + 2 * i + r, -3);
      } else {
        AddTerm(row, 1 + 2 * i, -1);
        AddTerm(row, 2 + 2 * i, -1);
      }
    }
  }
  auto* obj = proto.mutable_floating_point_objective();
  obj->add_vars(0);
  obj->add_coeffs(1.0);
  obj->set_offset(5.0);
  auto params = ExpandedParameters();
  const auto r = RunPacking(proto, params);
  EXPECT_NE(r.solve_log().find("kind=4"), std::string::npos);
  EXPECT_EQ(r.best_objective_bound(), 11.0);
  obj->set_coeffs(0, 1.25);
  EXPECT_EQ(RunPacking(proto, params).solve_log().find(kLog), std::string::npos);
  obj->set_coeffs(0, 1.0);
  obj->set_maximize(true);
  EXPECT_EQ(RunPacking(proto, params).solve_log().find(kLog), std::string::npos);
}

TEST(PackingAssignmentTest, TiedCellsRequireMatchingWeightMultisets) {
  CpModelProto proto;
  for (int i = 0; i < 7; ++i) AddVariable(&proto, 1);
  for (int j = 0; j < 2; ++j) {
    proto.mutable_objective()->add_vars(j);
    proto.mutable_objective()->add_coeffs(1);
    auto* row = AddRow(&proto, kMin, 0);
    AddTerm(row, j, -6);
    AddTerm(row, 2, 3);
    AddTerm(row, 3 + j, 3);
    AddTerm(row, 5 + j, 3);
  }
  for (const auto& pair : Matrix{{2, 3}, {2, 4}, {5, 6}}) {
    auto* row = proto.add_constraints()->mutable_exactly_one();
    for (int v : pair) row->add_literals(v);
  }
  const auto r = RunPacking(proto, ExpandedParameters());
  EXPECT_NE(r.solve_log().find("kind=5"), std::string::npos);
  EXPECT_EQ(r.best_objective_bound(), 2);
  proto.mutable_constraints(0)->mutable_linear()->set_coeffs(1, 2);
  EXPECT_EQ(RunPacking(proto, ExpandedParameters()).solve_log().find(kLog),
            std::string::npos);
}

}  // namespace
}  // namespace sat
}  // namespace operations_research
