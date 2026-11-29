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

#include <memory>

#include "gtest/gtest.h"
#include "ortools/linear_solver/linear_solver.h"

namespace operations_research {
namespace {

TEST(HighsInterfaceTest, NodeLimitPreservesFeasibleHint) {
  const std::unique_ptr<MPSolver> solver(MPSolver::CreateSolver("HIGHS"));
  ASSERT_NE(solver, nullptr);
  ASSERT_TRUE(solver->SetSolverSpecificParametersAsString(
      "threads=1,presolve=off,mip_max_nodes=0,mip_heuristic_effort=0"));
  const MPVariable* const x = solver->MakeBoolVar("x");
  const MPVariable* const y = solver->MakeBoolVar("y");
  MPConstraint* const pick_one = solver->MakeRowConstraint(1.0, 1.0);
  pick_one->SetCoefficient(x, 1.0);
  pick_one->SetCoefficient(y, 1.0);
  MPObjective* const objective = solver->MutableObjective();
  objective->SetCoefficient(x, 2.0);
  objective->SetCoefficient(y, 5.0);
  objective->SetMinimization();

  EXPECT_EQ(solver->Solve(), MPSolver::NOT_SOLVED);

  solver->SetHint({{x, 0.0}, {y, 1.0}});
  ASSERT_EQ(solver->Solve(), MPSolver::FEASIBLE);
  EXPECT_DOUBLE_EQ(x->solution_value(), 0.0);
  EXPECT_DOUBLE_EQ(y->solution_value(), 1.0);
  EXPECT_DOUBLE_EQ(objective->Value(), 5.0);
  EXPECT_LE(objective->BestBound(), 2.0);
}

}  // namespace
}  // namespace operations_research
