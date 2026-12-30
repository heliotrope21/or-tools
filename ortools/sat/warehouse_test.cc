// Copyright 2010-2026 Google LLC
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     https://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

#include <cstdint>
#include <limits>
#include <string>
#include <vector>

#include "gtest/gtest.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_solver.h"
#include "ortools/sat/model.h"
#include "ortools/sat/packing_assignment.h"
#include "ortools/sat/presolve_context.h"
#include "ortools/sat/sat_parameters.pb.h"
#include "ortools/util/time_limit.h"

namespace operations_research::sat {
namespace {

using Matrix = std::vector<std::vector<int>>;

LinearConstraintProto* Row(CpModelProto* proto, int64_t lb, int64_t ub) {
  auto* row = proto->add_constraints()->mutable_linear();
  row->add_domain(lb);
  row->add_domain(ub);
  return row;
}

void Term(LinearConstraintProto* row, int var, int coeff) {
  row->add_vars(var);
  row->add_coeffs(coeff);
}

// Only the forward implications are present. The sum of the counts enforces
// exactly one selected literal per job. The first n variables are job indices.
CpModelProto Assignment(const Matrix& costs, const std::vector<int>& cap,
                        const std::vector<int>& fees, int first = 1) {
  CpModelProto proto;
  const int n = costs.size();
  const int m = cap.size();
  const auto var = [&](int lb, int ub) {
    auto* v = proto.add_variables();
    v->add_domain(lb);
    v->add_domain(ub);
    return proto.variables_size() - 1;
  };
  for (int i = 0; i < n; ++i) var(first, first + m - 1);
  Matrix lit(n, std::vector<int>(m));
  std::vector<int> target(n), count(m), open(m);
  for (int i = 0; i < n; ++i) {
    target[i] = var(-100, 100);
    auto* element = proto.add_constraints()->mutable_element();
    auto* index = element->mutable_linear_index();
    index->add_vars(i);
    index->add_coeffs(1);
    index->set_offset(-first);
    element->mutable_linear_target()->add_vars(target[i]);
    element->mutable_linear_target()->add_coeffs(1);
    for (int c : costs[i]) element->add_exprs()->set_offset(c);
    for (int j = 0; j < m; ++j) {
      lit[i][j] = var(0, 1);
      Term(Row(&proto, first + j, first + j), i, 1);
      proto.mutable_constraints(proto.constraints_size() - 1)
          ->add_enforcement_literal(lit[i][j]);
    }
  }
  for (int j = 0; j < m; ++j) {
    count[j] = var(0, fees.empty() ? cap[j] : n);
    if (!fees.empty()) open[j] = var(0, 1);
    auto* row = Row(&proto, 0, 0);
    Term(row, count[j], -1);
    for (int i = 0; i < n; ++i) Term(row, lit[i][j], 1);
  }
  const int z = var(-100000, 100000);
  auto* cost = Row(&proto, 0, 0);
  Term(cost, z, -1);
  for (int t : target) Term(cost, t, 1);
  for (int j = 0; j < fees.size(); ++j) Term(cost, open[j], fees[j]);
  proto.mutable_objective()->add_vars(z);
  proto.mutable_objective()->add_coeffs(1);
  for (int j = 0; j < fees.size(); ++j) {
    auto* link = Row(&proto, std::numeric_limits<int64_t>::min(), 0);
    Term(link, count[j], 1);
    Term(link, open[j], -cap[j]);
  }
  auto* total = Row(&proto, n, n);
  for (int c : count) Term(total, c, 1);
  return proto;
}

CpModelProto Warehouse() {
  // Opening both cheap columns costs 10. Using the third costs at least
  // 5 + 1 in opening fees and 8 in shipping.
  return Assignment(Matrix(3, {0, 0, 8}), {2, 2, 2}, {5, 5, 1});
}

SatParameters Parameters(bool bounds, bool solve, bool symmetry) {
  SatParameters params;
  params.set_num_workers(1);
  params.set_stop_after_presolve(true);
  params.set_log_search_progress(true);
  params.set_log_to_stdout(false);
  params.set_log_to_response(true);
  params.set_use_warehouse_bounds(bounds);
  params.set_use_gcc_assignment(solve);
  params.set_use_gcc_symmetry(symmetry);
  return params;
}

PackingCertificate Probe(CpModelProto proto, const SatParameters& params) {
  EXPECT_EQ(ValidateCpModel(proto), "");
  Model model;
  *model.GetOrCreate<SatParameters>() = params;
  CpModelProto mapping;
  PresolveContext context(&model, &proto, &mapping);
  context.time_limit()->ResetLimitFromParameters(params);
  return ProbeWarehouse(proto, &context);
}

CpSolverResponse SolveWh(const CpModelProto& proto, const SatParameters& params) {
  Model model;
  model.Add(NewSatParameters(params));
  model.Add(NewFeasibleSolutionObserver([&](const CpSolverResponse& r) {
    EXPECT_TRUE(SolutionIsFeasible(proto, r.solution()));
  }));
  return SolveCpModel(proto, &model);
}

void ExpectOptimum(const CpModelProto& proto, const SatParameters& params,
                   double value) {
  const auto r = SolveWh(proto, params);
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_EQ(r.solution_info(), "warehouse");
  EXPECT_TRUE(SolutionIsFeasible(proto, r.solution()));
  EXPECT_EQ(r.objective_value(), value);
  EXPECT_EQ(r.best_objective_bound(), value);
  EXPECT_EQ(r.num_branches(), 0);
}

TEST(WarehouseTest, SwitchesAreIndependentAndOptIn) {
  EXPECT_FALSE(SatParameters().use_warehouse_bounds());
  EXPECT_FALSE(SatParameters().use_gcc_assignment());
  EXPECT_FALSE(SatParameters().use_gcc_symmetry());
  const auto proto = Warehouse();
  const auto off = SolveWh(proto, Parameters(false, false, true));
  EXPECT_EQ(off.solve_log().find("[Warehouse]"), std::string::npos);
  // Split the fee into two units per shipment and one per opened site.
  const auto bound = Probe(proto, Parameters(true, false, false));
  EXPECT_EQ(bound.inner_bound, 8);
  EXPECT_TRUE(bound.optimal_solution.empty());
  const auto match = Probe(proto, Parameters(false, true, false));
  EXPECT_FALSE(match.inner_bound.has_value());
  EXPECT_FALSE(match.optimal_solution.empty());
  ExpectOptimum(proto, Parameters(true, true, true), 10);
}

TEST(WarehouseTest, SignedCostsZeroBasedIndicesAndObjectiveScaling) {
  // The first two jobs compete for site 0, the third can use site 1.
  auto proto = Assignment({{-7, -4, 1}, {-8, 4, 9}, {4, -2, 2}},
                          {1, 2, 1}, {}, /*first=*/0);
  proto.mutable_objective()->set_coeffs(0, 3);
  proto.mutable_objective()->set_scaling_factor(-0.5);
  proto.mutable_objective()->set_offset(2);
  for (bool symmetry : {false, true}) {
    EXPECT_EQ(Probe(proto, Parameters(true, true, symmetry)).inner_bound, -42);
    ExpectOptimum(proto, Parameters(false, true, symmetry), 20);
  }
}

TEST(WarehouseTest, OnlyIdenticalColumnsFormOpeningOrbits) {
  auto params = Parameters(true, true, true);
  const auto enabled = SolveWh(Warehouse(), params);
  EXPECT_NE(enabled.solve_log().find("groups=1 masks=2"), std::string::npos);
  const auto distinct = Assignment(Matrix(3, {0, 0, 8}), {2, 2, 2}, {5, 4, 1});
  ExpectOptimum(distinct, params, 9);
  EXPECT_NE(SolveWh(distinct, params).solve_log().find("groups=0 masks=0"),
            std::string::npos);
  params.set_symmetry_level(0);
  ExpectOptimum(Warehouse(), params, 10);
  const auto disabled = SolveWh(Warehouse(), params);
  EXPECT_NE(disabled.solve_log().find("groups=0 masks=0 slots=0"),
            std::string::npos);
}

TEST(WarehouseTest, ExtraConstraintDistinguishesEquivalentSites) {
  auto proto = Warehouse();
  // Forbid opening the first site. A representative using that site is
  // optimal only in the relaxation and must never be published.
  const int first_link = proto.constraints_size() - 4;
  const int y = proto.constraints(first_link).linear().vars(1);
  Term(Row(&proto, 0, 0), y, 1);
  auto params = Parameters(true, true, true);
  const auto cert = Probe(proto, params);
  EXPECT_EQ(cert.inner_bound, 10);
  EXPECT_TRUE(cert.optimal_solution.empty());
  params.set_stop_after_presolve(false);
  const auto r = SolveWh(proto, params);
  ASSERT_EQ(r.status(), CpSolverStatus::OPTIMAL);
  EXPECT_NE(r.solution_info(), "warehouse");
  EXPECT_EQ(r.solution(y), 0);
  EXPECT_EQ(r.objective_value(), 14);
  EXPECT_EQ(r.best_objective_bound(), 14);
}

TEST(WarehouseTest, RejectsIncompleteChannelsCountsAndCapacityLinks) {
  const auto skip = [](const CpModelProto& proto) {
    const auto cert = Probe(proto, Parameters(true, true, true));
    EXPECT_FALSE(cert.inner_bound.has_value());
    EXPECT_TRUE(cert.optimal_solution.empty());
  };
  auto proto = Warehouse();
  proto.mutable_constraints()->RemoveLast();
  skip(proto);
  proto = Warehouse();
  proto.mutable_constraints(1)->clear_enforcement_literal();
  skip(proto);
  proto = Warehouse();
  proto.mutable_constraints(proto.constraints_size() - 2)
      ->mutable_linear()
      ->set_domain(1, 1);
  skip(proto);
}

TEST(WarehouseTest, UserDataAndPresolveGuards) {
  const auto skip = [](const CpModelProto& proto, const SatParameters& params) {
    const auto r = SolveWh(proto, params);
    EXPECT_NE(r.status(), CpSolverStatus::MODEL_INVALID);
    EXPECT_EQ(r.solve_log().find("[Warehouse]"), std::string::npos);
  };
  auto params = Parameters(true, true, true);
  auto proto = Warehouse();
  proto.mutable_solution_hint()->add_vars(0);
  proto.mutable_solution_hint()->add_values(1);
  skip(proto, params);
  proto = Warehouse();
  proto.add_assumptions(proto.constraints(1).enforcement_literal(0));
  skip(proto, params);
  params.set_cp_model_presolve(false);
  skip(Warehouse(), params);
}

TEST(WarehouseTest, NoPartialCertificateWhenLimitsInterruptEnumeration) {
  auto params = Parameters(false, true, false);
  params.set_max_deterministic_time(1e-6);
  EXPECT_TRUE(Probe(Warehouse(), params).optimal_solution.empty());
  // The unreduced 2^15 subsets exceed the state limit. Only 16 counts
  // remain when the identical sites form a single orbit.
  const auto proto =
      Assignment(Matrix(5, std::vector<int>(15, 0)), std::vector<int>(15, 5),
                 std::vector<int>(15, 3));
  EXPECT_TRUE(Probe(proto, Parameters(false, true, false))
                  .optimal_solution.empty());
  ExpectOptimum(proto, Parameters(false, true, true), 3);
}

TEST(WarehouseTest, RepeatedDemandRowsPreserveTheBound) {
  const Matrix patterns = {{0, 10, 12}, {11, 1, 13}, {12, 10, 2}};
  Matrix costs;
  for (int i = 0; i < 180; ++i) costs.push_back(patterns[i % 3]);
  const auto proto = Assignment(costs, {60, 60, 60}, {60, 60, 60});
  for (bool symmetry : {false, true}) {
    const auto cert = Probe(proto, Parameters(true, true, symmetry));
    // The cheapest assignment uses exactly 60 units of every site.
    EXPECT_EQ(cert.inner_bound, 360);
    EXPECT_TRUE(cert.optimal_solution.empty());
  }
}

}  // namespace
}  // namespace operations_research::sat
