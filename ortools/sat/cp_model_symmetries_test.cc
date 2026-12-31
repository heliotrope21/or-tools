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

#include "ortools/sat/cp_model_symmetries.h"

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <memory>
#include <string>
#include <vector>

#include "absl/log/check.h"
#include "absl/strings/str_cat.h"
#include "gtest/gtest.h"
#include "ortools/algorithms/sparse_permutation.h"
#include "ortools/base/gmock.h"
#include "ortools/base/parse_test_proto.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_solver_helpers.h"
#include "ortools/sat/model.h"
#include "ortools/sat/presolve_context.h"
#include "ortools/sat/sat_parameters.pb.h"
#include "ortools/sat/sat_status.h"
#include "ortools/util/logging.h"
#include "ortools/util/time_limit.h"

namespace operations_research {
namespace sat {
namespace {

using ::google::protobuf::contrib::parse_proto::ParseTestProto;

const char kBaseModel[] = R"pb(
  variables {
    name: 'x'
    domain: [ -5, 5 ]
  }
  variables {
    name: 'y'
    domain: [ 0, 10 ]
  }
  variables {
    name: 'z'
    domain: [ 0, 10 ]
  }
  constraints {
    linear {
      domain: [ 0, 10 ]
      vars: [ 0, 1, 2 ]
      coeffs: [ 1, 2, 2 ]
    }
  }
  constraints {
    linear {
      domain: [ 2, 12 ]
      vars: [ 0, 1, 2 ]
      coeffs: [ 3, 2, 2 ]
    }
  }
)pb";

TEST(FindCpModelSymmetries, FindsSymmetry) {
  const CpModelProto model = ParseTestProto(kBaseModel);

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  SolverLogger logger;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(1 2)");
}

TEST(FindCpModelSymmetries, NoSymmetryIfDifferentVariableBounds) {
  CpModelProto model = ParseTestProto(kBaseModel);
  model.mutable_variables(1)->set_domain(1, 20);

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  SolverLogger logger;

  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 0);
}

TEST(FindCpModelSymmetries, NoSymmetryIfDifferentConstraintCoefficients) {
  CpModelProto model = ParseTestProto(kBaseModel);
  model.mutable_constraints(1)->mutable_linear()->set_coeffs(1, 1);
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 0);
}

TEST(FindCpModelSymmetries, NoSymmetryIfDifferentObjectiveCoefficients) {
  CpModelProto model = ParseTestProto(kBaseModel);
  model.mutable_objective()->add_vars(1);
  model.mutable_objective()->add_coeffs(1);
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 0);
}

const char kConstraintSymmetryModel[] = R"pb(
  variables {
    name: 'x'
    domain: [ -5, 5 ]
  }
  variables {
    name: 'y'
    domain: [ 0, 10 ]
  }
  variables {
    name: 'z'
    domain: [ 0, 10 ]
  }
  constraints {
    linear {
      domain: [ 0, 10 ]
      vars: [ 0, 1, 2 ]
      coeffs: [ 1, 2, 3 ]
    }
  }
  constraints {
    linear {
      domain: [ 0, 10 ]
      vars: [ 0, 1, 2 ]
      coeffs: [ 1, 3, 2 ]
    }
  }
)pb";

TEST(FindCpModelSymmetries, FindsSymmetryIfSameConstraintBounds) {
  CpModelProto model = ParseTestProto(kConstraintSymmetryModel);
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(1 2)");

  // Make sure that if the constraint bounds are different, the symmetry is
  // broken.
  model.mutable_constraints(1)->mutable_linear()->set_domain(1, 20);
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 0);
}

TEST(FindCpModelSymmetries,
     NoSymmetryIfDifferentConstraintEnforcementLiterals) {
  CpModelProto model = ParseTestProto(kConstraintSymmetryModel);
  model.mutable_constraints(0)->add_enforcement_literal(0);
  model.mutable_constraints(1)->add_enforcement_literal(1);
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 0);
}

TEST(FindCpModelSymmetries, FindsSymmetryIfSameConstraintEnforcementLiterals) {
  CpModelProto model = ParseTestProto(kConstraintSymmetryModel);
  model.mutable_constraints(0)->add_enforcement_literal(0);
  model.mutable_constraints(1)->add_enforcement_literal(0);
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(1 2)");
}

TEST(FindCpModelSymmetries,
     FindsSymmetryIfSameNegativeConstraintEnforcementLiterals) {
  CpModelProto model = ParseTestProto(kConstraintSymmetryModel);
  model.mutable_constraints(0)->add_enforcement_literal(-1);
  model.mutable_constraints(1)->add_enforcement_literal(-1);
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(1 2)");
}

TEST(FindCpModelSymmetries, LinMaxConstraint) {
  CpModelProto model = ParseTestProto(R"pb(
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 10 ] }
    constraints {
      lin_max {
        target { vars: 0 coeffs: 1 }
        exprs { vars: 1, coeffs: 2 }
        exprs { vars: 2, coeffs: 2 }
        exprs { vars: 3, coeffs: 3 }
      }
    }
  )pb");
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(1 2)");
}

TEST(FindCpModelSymmetries, CanMapLinearToItsNegation) {
  CpModelProto model = ParseTestProto(R"pb(
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 20 ] }
    variables { domain: [ 0, 20 ] }
    constraints {
      linear {
        vars: [ 0, 2 ]
        coeffs: [ 2, -1 ]
        domain: [ 0, 0 ]
      }
    }
    constraints {
      linear {
        vars: [ 3, 1 ]
        coeffs: [ 1, -2 ]
        domain: [ 0, 0 ]
      }
    }
  )pb");
  SolverLogger logger;

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 1) (2 3)");
}

TEST(FindCpModelSymmetries, UnsupportedConstraintTypeReturnsNoGenerators) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBaseModel, R"pb(
    constraints { table {} }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 0);
}

// We ignore variables that do not appear in any constraint.
TEST(FindCpModelSymmetries, FindsSymmetryIfNoConstraints) {
  CpModelProto model = ParseTestProto(R"pb(
    variables {
      name: 'x'
      domain: [ 0, 10 ]
    }
    variables {
      name: 'y'
      domain: [ -5, 5 ]
    }
    variables {
      name: 'z'
      domain: [ 0, 10 ]
    }
  )pb");

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);
  ASSERT_EQ(generators.size(), 0);
}

TEST(FindCpModelSymmetries, NoSymmetryIfDuplicateConstraints) {
  CpModelProto model = ParseTestProto(R"pb(
    variables {
      name: 'x'
      domain: [ -5, 5 ]
    }
    variables {
      name: 'y'
      domain: [ 0, 10 ]
    }
    variables {
      name: 'z'
      domain: [ -5, 10 ]
    }
    constraints {
      linear {
        domain: [ 0, 10 ]
        vars: [ 0, 1, 2 ]
        coeffs: [ 1, 2, 3 ]
      }
    }
    constraints {
      linear {
        domain: [ 0, 10 ]
        vars: [ 0, 1, 2 ]
        coeffs: [ 1, 2, 3 ]
      }
    }
  )pb");

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 0);
}

// a => not(b)
// not(a) => c >= 4
// not(b) => d >= 4
TEST(FindCpModelSymmetries, ImplicationTestThatUsedToFail) {
  CpModelProto model = ParseTestProto(R"pb(
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 2 ] }
    variables { domain: [ 0, 2 ] }
    constraints {
      enforcement_literal: 0
      bool_and { literals: [ -2 ] }
    }
    constraints {
      enforcement_literal: -1
      linear {
        vars: [ 2 ]
        coeffs: [ 1 ]
        domain: [ 4, 10 ]
      }
    }
    constraints {
      enforcement_literal: -2
      linear {
        vars: [ 3 ]
        coeffs: [ 1 ]
        domain: [ 4, 10 ]
      }
    }
  )pb");

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 1) (2 3)");
}

TEST(DetectAndAddSymmetryToProto, BasicTest) {
  // A model with one (0, 1) (2, 3) symmetry.
  CpModelProto cp_model = ParseTestProto(R"pb(
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 2 ] }
    variables { domain: [ 0, 2 ] }
    constraints {
      enforcement_literal: 0
      bool_and { literals: [ -2 ] }
    }
    constraints {
      enforcement_literal: -1
      linear {
        vars: [ 2 ]
        coeffs: [ 1 ]
        domain: [ 4, 10 ]
      }
    }
    constraints {
      enforcement_literal: -2
      linear {
        vars: [ 3 ]
        coeffs: [ 1 ]
        domain: [ 4, 10 ]
      }
    }
  )pb");

  SolverLogger logger;
  SatParameters params;
  params.set_log_search_progress(true);
  TimeLimit time_limit;
  DetectAndAddSymmetryToProto(params, cp_model, cp_model.mutable_symmetry(),
                              &logger, &time_limit);

  // TODO(user): canonicalize the order in each cycle?
  const SymmetryProto expected = ParseTestProto(R"pb(
    permutations {
      support: [ 1, 0, 3, 2 ]
      cycle_sizes: [ 2, 2 ]
    }
  )pb");

  EXPECT_THAT(cp_model.symmetry(), testing::EqualsProto(expected));
}

const char kBooleanModel[] = R"pb(
  variables {
    name: 'x'
    domain: [ 0, 1 ]
  }
  variables {
    name: 'y'
    domain: [ 0, 1 ]
  }
  variables {
    name: 'z'
    domain: [ 0, 1 ]
  }
)pb";

TEST(FindCpModelSymmetries, FindsSymmetryInBoolOr) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints { bool_or { literals: [ 0, 1 ] } }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 1)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInNegatedBoolOr) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints { bool_or { literals: [ -1, -3 ] } }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 2)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInBoolOrWithEnforcementLiteral) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints {
      enforcement_literal: 1
      bool_or { literals: [ 0, 2 ] }
    }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 2)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInBoolXor) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints { bool_xor { literals: [ 0, 2 ] } }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 2)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInNegatedBoolXor) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints { bool_or { literals: [ -2, -3 ] } }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(1 2)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInBoolXorWithEnforcementLiteral) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints {
      enforcement_literal: 0
      bool_xor { literals: [ 1, 2 ] }
    }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(1 2)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInBoolAnd) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints {
      enforcement_literal: 1
      bool_and { literals: [ 0, 2 ] }
    }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 2)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInNegatedBoolAnd) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints {
      enforcement_literal: 2
      bool_and { literals: [ -1, -2 ] }
    }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 1)");
}

TEST(FindCpModelSymmetries, FindsSymmetryInBoolAndWithEnforcementLiteral) {
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints {
      enforcement_literal: 2
      bool_and { literals: [ 0, 1 ] }
    }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 1)");
}

TEST(FindCpModelSymmetries,
     FindsSymmetryInBoolOrsAndBoolAndWithEnforcementLiteral) {
  // The two BoolOrs and the BoolAnd are equivalent, so this should find a
  // symmetry between literals 0 and 1.
  CpModelProto model = ParseTestProto(absl::StrCat(kBooleanModel, R"pb(
    constraints { bool_or { literals: [ 2, 1 ] } }
    constraints { bool_or { literals: [ 0, 2 ] } }
    constraints {
      enforcement_literal: -3
      bool_and { literals: [ 0, 1 ] }
    }
  )pb"));

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 1)");
}

TEST(FindCpModelSymmetries, BasicSchedulingCase) {
  const CpModelProto model = ParseTestProto(R"pb(
    variables { domain: [ 0, 10 ] }  # start 1
    variables { domain: [ 0, 10 ] }  # start 2
    variables { domain: [ 0, 10 ] }  # start 3
    constraints {
      interval {
        start { vars: 0 coeffs: 1 offset: 0 }
        size { offset: 4 }
        end { vars: 0 coeffs: 1 offset: 4 }
      }
    }
    constraints {
      interval {
        start { vars: 1 coeffs: 1 offset: 0 }
        size { offset: 5 }
        end { vars: 1 coeffs: 1 offset: 5 }
      }
    }
    constraints {
      interval {
        start { vars: 2 coeffs: 1 offset: 0 }
        size { offset: 4 }
        end { vars: 2 coeffs: 1 offset: 4 }
      }
    }
    constraints { no_overlap { intervals: [ 0, 1, 2 ] } }
  )pb");

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  // The two intervals with the same size can be swapped.
  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 2)");
}

// Assigning n items to b identical bins is an example of an orbitope since the
// bins can be freely permuted.
TEST(FindCpModelSymmetries, BinPacking) {
  constexpr int num_items = 10;
  constexpr int num_bins = 7;
  CpModelProto proto;

  // One Boolean per possible assignment.
  int item_to_bin[num_items][num_bins];
  for (int i = 0; i < num_items; ++i) {
    for (int b = 0; b < num_bins; ++b) {
      item_to_bin[i][b] = proto.variables().size();
      auto* var = proto.add_variables();
      var->add_domain(0);
      var->add_domain(1);
    }
  }

  // At most one per row.
  for (int i = 0; i < num_items; ++i) {
    auto* amo = proto.add_constraints()->mutable_at_most_one();
    for (int b = 0; b < num_bins; ++b) {
      amo->add_literals(item_to_bin[i][b]);
    }
  }

  // Simple capacity constraint.
  for (int b = 0; b < num_bins; ++b) {
    auto* linear = proto.add_constraints()->mutable_linear();
    for (int i = 0; i < num_items; ++i) {
      linear->add_vars(item_to_bin[i][b]);
      linear->add_coeffs(i + 1);
    }
    linear->add_domain(0);
    linear->add_domain(10);  // <= 10.
  }

  Model model;
  model.GetOrCreate<SolverLogger>()->EnableLogging(true);
  model.GetOrCreate<SolverLogger>()->SetLogToStdOut(true);
  PresolveContext context(&model, &proto, nullptr);
  EXPECT_EQ(context.InitializeNewDomains(), kOk);
  context.ReadObjectiveFromProto();
  EXPECT_EQ(DetectAndExploitSymmetriesInPresolve(&context), kOk);
  context.LogInfo();

  // We have a 10 x 7 orbitope.
  // Note that here we do not do propagation, just fixing to zero according
  // to the orbitope and the at most ones. We should fix 6 on the first row,
  // and one fewer per row after that.
  for (int i = 0; i < num_items; ++i) {
    int num_fixed = 0;
    for (int b = 0; b < num_bins; ++b) {
      if (context.IsFixed(item_to_bin[i][b])) ++num_fixed;
    }
    CHECK_EQ(num_fixed, std::max(0, 6 - i)) << i;
  }
}

const char kBaseReservoirModel[] = R"pb(
  variables {
    name: 't0'
    domain: [ 0, 10 ]
  }
  variables {
    name: 't1'
    domain: [ 0, 10 ]
  }
  variables {
    name: 'act0'
    domain: [ 0, 1 ]
  }
  variables {
    name: 'act1'
    domain: [ 0, 1 ]
  }
  variables {
    name: 't2'
    domain: [ 0, 10 ]
  }
  variables {
    name: 't3'
    domain: [ 0, 10 ]
  }
  variables {
    name: 'act2'
    domain: [ 0, 1 ]
  }
  variables {
    name: 'act3'
    domain: [ 0, 1 ]
  }
  constraints {
    reservoir {
      min_level: 0
      max_level: 10
      time_exprs {
        vars: [ 0 ]
        coeffs: [ 1 ]
        offset: 0
      }
      time_exprs {
        vars: [ 1 ]
        coeffs: [ 1 ]
        offset: 0
      }
      level_changes { offset: 5 }
      level_changes { offset: 5 }
      active_literals: [ 2, 3 ]
    }
  }
  constraints {
    reservoir {
      min_level: 0
      max_level: 10
      time_exprs {
        vars: [ 4 ]
        coeffs: [ 1 ]
        offset: 0
      }
      time_exprs {
        vars: [ 5 ]
        coeffs: [ 1 ]
        offset: 0
      }
      level_changes { offset: 5 }
      level_changes { offset: 5 }
      active_literals: [ 6, 7 ]
    }
  }
)pb";

TEST(FindCpModelSymmetries, FindsSymmetryInReservoir) {
  CpModelProto model = ParseTestProto(kBaseReservoirModel);
  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  std::vector<std::string> generator_strs;
  for (const auto& gen : generators) {
    generator_strs.push_back(gen->DebugString());
  }
  EXPECT_THAT(generator_strs, testing::UnorderedElementsAre(
                                  "(4 5) (6 7)", "(0 4) (1 5) (2 6) (3 7)"));
}

TEST(FindCpModelSymmetries, ReservoirAsymmetricReservoirs) {
  CpModelProto model = ParseTestProto(kBaseReservoirModel);
  model.mutable_constraints(0)->mutable_reservoir()->set_max_level(8);

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  std::vector<std::string> generator_strs;
  for (const auto& gen : generators) {
    generator_strs.push_back(gen->DebugString());
  }
  EXPECT_THAT(generator_strs,
              testing::UnorderedElementsAre("(0 1) (2 3)", "(4 5) (6 7)"));
}

TEST(FindCpModelSymmetries, ReservoirActiveVariableAsymmetry) {
  CpModelProto model = ParseTestProto(kBaseReservoirModel);
  model.mutable_variables(2)->clear_domain();
  model.mutable_variables(2)->add_domain(1);
  model.mutable_variables(2)->add_domain(1);

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  std::vector<std::string> generator_strs;
  for (const auto& gen : generators) {
    generator_strs.push_back(gen->DebugString());
  }
  EXPECT_THAT(generator_strs, testing::UnorderedElementsAre("(4 5) (6 7)"));
}

TEST(FindCpModelSymmetries, ReservoirTimeVariableAsymmetry) {
  CpModelProto model = ParseTestProto(kBaseReservoirModel);
  model.mutable_variables(0)->clear_domain();
  model.mutable_variables(0)->add_domain(0);
  model.mutable_variables(0)->add_domain(8);

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  std::vector<std::string> generator_strs;
  for (const auto& gen : generators) {
    generator_strs.push_back(gen->DebugString());
  }
  EXPECT_THAT(generator_strs, testing::UnorderedElementsAre("(4 5) (6 7)"));
}

TEST(FindCpModelSymmetries, ReservoirLevelChangeAsymmetry) {
  CpModelProto model = ParseTestProto(kBaseReservoirModel);
  model.mutable_constraints(0)
      ->mutable_reservoir()
      ->mutable_level_changes(0)
      ->set_offset(4);

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  std::vector<std::string> generator_strs;
  for (const auto& gen : generators) {
    generator_strs.push_back(gen->DebugString());
  }
  EXPECT_THAT(generator_strs, testing::UnorderedElementsAre("(4 5) (6 7)"));
}

TEST(FindCpModelSymmetries, RoutesSymmetricNonDepotNodesAndNotDepot) {
  // Complete directed graph on 3 nodes {0, 1, 2} with self-loops on {1, 2}:
  // - var 0: 0 -> 1
  // - var 1: 1 -> 2
  // - var 2: 2 -> 0
  // - var 3: 0 -> 2
  // - var 4: 2 -> 1
  // - var 5: 1 -> 0
  // - var 6: 1 -> 1
  // - var 7: 2 -> 2
  // Node 0 is the depot and cannot be permuted with nodes 1 or 2. Only nodes 1
  // and 2 can be swapped, mapping (0 <-> 3)(1 <-> 4)(2 <-> 5)(6 <-> 7).
  const CpModelProto model = ParseTestProto(R"pb(
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    constraints {
      routes {
        tails: [ 0, 1, 2, 0, 2, 1, 1, 2 ]
        heads: [ 1, 2, 0, 2, 1, 0, 1, 2 ]
        literals: [ 0, 1, 2, 3, 4, 5, 6, 7 ]
      }
    }
  )pb");

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 3) (1 4) (2 5) (6 7)");
}

TEST(FindCpModelSymmetries, RoutesDirectedCycleHasNoSymmetry) {
  // Single directed cycle 0 -> 1 -> 2 -> 0:
  // In a circuit constraint, (0 1 2) would be a rotational symmetry, but in a
  // routes constraint, node 0 is fixed as the depot and arc direction prevents
  // swapping nodes 1 and 2.
  const CpModelProto model = ParseTestProto(R"pb(
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    constraints {
      routes {
        tails: [ 0, 1, 2 ]
        heads: [ 1, 2, 0 ]
        literals: [ 0, 1, 2 ]
      }
    }
  )pb");

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  EXPECT_TRUE(generators.empty());
}

TEST(FindCpModelSymmetries, RoutesWithEnforcementLiteral) {
  CpModelProto model = ParseTestProto(R"pb(
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    constraints {
      enforcement_literal: 4
      routes {
        tails: [ 0, 1 ]
        heads: [ 1, 0 ]
        literals: [ 0, 1 ]
      }
    }
    constraints {
      enforcement_literal: 5
      routes {
        tails: [ 0, 1 ]
        heads: [ 1, 0 ]
        literals: [ 2, 3 ]
      }
    }
  )pb");

  SolverLogger logger;
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  TimeLimit time_limit;
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);

  ASSERT_EQ(generators.size(), 1);
  EXPECT_EQ(generators[0]->DebugString(), "(0 2) (1 3) (4 5)");

  // Fixing one of the enforcement literals breaks the symmetry between the two
  // routes constraints.
  model.mutable_variables(4)->set_domain(0, 1);
  FindCpModelSymmetries({}, model, &generators, &logger, &time_limit);
  EXPECT_TRUE(generators.empty());
}

TEST(DetectAndExploitSymmetriesInPresolveTest,
     SkipsUnusedNonRepresentativeAffineVariables) {
  // 3 symmetric columns j in {0, 1, 2}:
  // - vars 0..2: integer objective variables p_j in [0, 10]
  // - vars 3..5: Boolean indicator variables x_j in [0, 1] with x_j => p_j >= 5
  // - vars 6..8 and 9..11: two unused Boolean variables u_j, v_j per column
  //   that are affine-equal to x_j (u_j == x_j, v_j == x_j) and no longer
  //   appear in any working_model constraint.
  // Adding temporary affine equalities for u_j and v_j would attach twin
  // dangling leaves (u_j, v_j) to x_j and break 3-column orbitope extraction.
  CpModelProto working_model = ParseTestProto(R"pb(
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 10 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    variables { domain: [ 0, 1 ] }
    constraints { bool_or { literals: [ 3, 4, 5 ] } }
    constraints {
      enforcement_literal: [ 3 ]
      linear {
        vars: [ 0 ]
        coeffs: [ 1 ]
        domain: [ 5, 10 ]
      }
    }
    constraints {
      enforcement_literal: [ 4 ]
      linear {
        vars: [ 1 ]
        coeffs: [ 1 ]
        domain: [ 5, 10 ]
      }
    }
    constraints {
      enforcement_literal: [ 5 ]
      linear {
        vars: [ 2 ]
        coeffs: [ 1 ]
        domain: [ 5, 10 ]
      }
    }
    objective {
      vars: [ 0, 1, 2 ]
      coeffs: [ 1, 1, 1 ]
    }
  )pb");
  CpModelProto mapping_model;
  Model model;
  PresolveContext context(&model, &working_model, &mapping_model);
  EXPECT_EQ(context.InitializeNewDomains(), kOk);
  context.ReadObjectiveFromProto();
  EXPECT_EQ(context.CanonicalizeConstraintsLazily(), kOk);

  for (int j = 0; j < 3; ++j) {
    ASSERT_EQ(context.StoreBooleanEqualityRelation(6 + j, 3 + j), kOk);
    ASSERT_EQ(context.StoreBooleanEqualityRelation(9 + j, 3 + j), kOk);
  }

  ASSERT_EQ(DetectAndExploitSymmetriesInPresolve(&context), kOk);
  // The 4 x 3 orbitope should be detected and order the objective row:
  // p_0 - p_1 >= 0 and p_1 - p_2 >= 0 (adding 2 linear constraints).
  ASSERT_EQ(working_model.constraints_size(), 6);
  EXPECT_THAT(working_model.constraints(4).linear().vars(),
              testing::ElementsAre(0, 1));
  EXPECT_THAT(working_model.constraints(4).linear().coeffs(),
              testing::ElementsAre(1, -1));
  EXPECT_EQ(working_model.constraints(4).linear().domain(0), 0);
  EXPECT_THAT(working_model.constraints(5).linear().vars(),
              testing::ElementsAre(1, 2));
  EXPECT_THAT(working_model.constraints(5).linear().coeffs(),
              testing::ElementsAre(1, -1));
  EXPECT_EQ(working_model.constraints(5).linear().domain(0), 0);
}

// Four exchangeable blocks. Coefficients distinguish the three integer keys
// and the three Boolean variables inside a block.
CpModelProto LexBlocks() {
  CpModelProto proto;
  for (int i = 0; i < 4; ++i) {
    auto* row = proto.add_constraints()->mutable_linear();
    for (int j = 0; j < 6; ++j) {
      row->add_vars(proto.variables_size());
      row->add_coeffs(j + 1);
      auto* v = proto.add_variables();
      v->add_domain(0);
      v->add_domain(j < 3 ? 2 : 1);
    }
    row->add_domain(0);
    row->add_domain(9);
  }
  return proto;
}

void ApplyLexPresolve(CpModelProto* proto, SatParameters::AdaptiveLexMode mode,
                      bool first_iteration = true) {
  Model model;
  model.GetOrCreate<SatParameters>()->set_adaptive_lex(mode);
  CpModelProto mapping;
  PresolveContext context(&model, proto, &mapping);
  ASSERT_EQ(context.InitializeNewDomains(), kOk);
  context.ReadObjectiveFromProto();
  ASSERT_EQ(DetectAndExploitSymmetriesInPresolve(&context, first_iteration),
            kOk);
  EXPECT_TRUE(context.ConstraintVariableUsageIsConsistent());
  context.WriteVariableDomainsToProto();
}

TEST(AdaptiveLexTest, OffByDefaultAndOnlyTriedInFirstRound) {
  CpModelProto proto = LexBlocks();
  ApplyLexPresolve(&proto, SatParameters().adaptive_lex());
  EXPECT_EQ(proto.variables_size(), 24);
  ApplyLexPresolve(&proto, SatParameters::ADAPTIVE_LEX_FIRST, false);
  EXPECT_EQ(proto.variables_size(), 24);
}

TEST(AdaptiveLexTest, ProjectedKeysAreExactlyTheSortedTuples) {
  for (const auto mode : {SatParameters::ADAPTIVE_LEX_FIRST,
                          SatParameters::ADAPTIVE_LEX_AFTER_ORBIT,
                          SatParameters::ADAPTIVE_LEX_V2,
                          SatParameters::ADAPTIVE_LEX_V3}) {
    CpModelProto proto = LexBlocks();
    ApplyLexPresolve(&proto, mode);
    ASSERT_EQ(proto.variables_size(), 30);
    ASSERT_EQ(proto.constraints_size(), 19);
    ASSERT_EQ(ValidateCpModel(proto), "");
    using Key = std::array<int, 3>;
    const Key values[] = {{1, 0, 0}, {0, 2, 1}, {0, 2, 0}, {0, 0, 1}};
    for (int code = 0; code < 256; ++code) {
      std::vector<int64_t> x(proto.variables_size(), 0);
      std::array<Key, 4> keys;
      for (int i = 0; i < 4; ++i) {
        keys[i] = values[(code >> (2 * i)) & 3];
        std::copy(keys[i].begin(), keys[i].end(), x.begin() + 6 * i);
      }
      bool accepted = false;
      for (int mask = 0; mask < 64; ++mask) {
        for (int j = 0; j < 6; ++j) x[24 + j] = (mask >> j) & 1;
        accepted |= SolutionIsFeasible(proto, x);
      }
      EXPECT_EQ(accepted, std::is_sorted(keys.rbegin(), keys.rend()));
    }
  }
}

TEST(AdaptiveLexTest, PreferOrbitFixingsWhenRequested) {
  CpModelProto proto = LexBlocks();
  auto* amo = proto.add_constraints()->mutable_at_most_one();
  for (int i = 0; i < 4; ++i) amo->add_literals(6 * i + 3);
  CpModelProto first = proto;
  ApplyLexPresolve(&first, SatParameters::ADAPTIVE_LEX_FIRST);
  EXPECT_EQ(first.variables_size(), 30);
  ApplyLexPresolve(&proto, SatParameters::ADAPTIVE_LEX_AFTER_ORBIT);
  EXPECT_EQ(proto.variables_size(), 24);
  int fixed = 0;
  for (int i = 0; i < 4; ++i) {
    if (proto.variables(6 * i + 3).domain(1) == 0) ++fixed;
  }
  EXPECT_EQ(fixed, 3);
}

TEST(AdaptiveLexTest, OverlappingSwapsPreserveEveryProjectedOrbit) {
  // Three blocks force distinct block swaps to overlap. Interleave the
  // integer indices so comparing in block order and comparing in global
  // variable order need not pick the same representative.
  CpModelProto original = LexBlocks();
  original.mutable_variables()->DeleteSubrange(18, 6);
  original.mutable_constraints()->RemoveLast();
  original.mutable_constraints(0)->mutable_linear()->set_vars(1, 13);
  original.mutable_constraints(2)->mutable_linear()->set_vars(1, 1);
  ASSERT_EQ(ValidateCpModel(original), "");
  CpModelProto prior = original;
  ApplyLexPresolve(&prior, SatParameters::ADAPTIVE_LEX_AFTER_ORBIT);
  EXPECT_EQ(prior.variables_size(), original.variables_size());
  CpModelProto projected = original;
  ApplyLexPresolve(&projected, SatParameters::ADAPTIVE_LEX_V2);
  CpModelProto v3 = original;
  ApplyLexPresolve(&v3, SatParameters::ADAPTIVE_LEX_V3);
  EXPECT_EQ(projected.SerializeAsString(), v3.SerializeAsString());
  ASSERT_EQ(ValidateCpModel(projected), "");
  const int extra = projected.variables_size() - original.variables_size();
  ASSERT_GT(extra, 0);
  ASSERT_LE(extra, 16);

  // Each block takes any of eight binary triples in its integer coordinates.
  // Enumerate all their multisets and independently maximize the full vector
  // on every orbit. The auxiliary guard literals are existential.
  for (int a = 0; a < 8; ++a) {
    for (int b = a; b < 8; ++b) {
      for (int c = b; c < 8; ++c) {
        std::array<int, 3> keys = {a, b, c};
        std::vector<int64_t> best;
        do {
          std::vector<int64_t> x(original.variables_size());
          for (int block = 0; block < 3; ++block) {
            const auto& row = original.constraints(block).linear();
            for (int i = 0; i < 3; ++i) {
              x[row.vars(i)] = (keys[block] >> i) & 1;
            }
          }
          ASSERT_TRUE(SolutionIsFeasible(original, x));
          best = std::max(best, x);
        } while (std::next_permutation(keys.begin(), keys.end()));
        best.resize(projected.variables_size());
        bool feasible = false;
        for (int mask = 0; !feasible && mask < (1 << extra); ++mask) {
          for (int j = 0; j < extra; ++j) {
            best[original.variables_size() + j] = (mask >> j) & 1;
          }
          feasible = SolutionIsFeasible(projected, best);
        }
        EXPECT_TRUE(feasible) << a << " " << b << " " << c;
      }
    }
  }
}

TEST(AdaptiveLexTest, PreservesNativeFixingsAndFirstRoundGuard) {
  for (auto mode : {SatParameters::ADAPTIVE_LEX_V2,
                    SatParameters::ADAPTIVE_LEX_V3}) {
    CpModelProto p = LexBlocks();
    ApplyLexPresolve(&p, mode, false);
    EXPECT_EQ(p.variables_size(), 24);
    auto* amo = p.add_constraints()->mutable_at_most_one();
    for (int j = 0; j < 4; ++j) amo->add_literals(6 * j + 3);
    ApplyLexPresolve(&p, mode);
    EXPECT_EQ(p.variables_size(), 24);
    int zeros = 0;
    for (int j = 0; j < 4; ++j) {
      zeros += p.variables(6 * j + 3).domain(1) == 0;
    }
    EXPECT_EQ(zeros, 3);
  }
}

// Five interchangeable columns. The first three bits of a column can only
// be true if all three bits of every other column are false. A native orbit
// pivot thus fixes twelve bits, more than the ten possible triangular fixings.
// Different coefficients distinguish the remaining payload rows.
CpModelProto BooleanLexColumns(int payload) {
  CpModelProto p;
  const int height = 3 + payload;
  for (int j = 0; j < 5; ++j) {
    auto* linear = p.add_constraints()->mutable_linear();
    int capacity = 0;
    for (int i = 0; i < height; ++i) {
      auto* var = p.add_variables();
      var->add_domain(0);
      var->add_domain(1);
      linear->add_vars(j * height + i);
      linear->add_coeffs(i < 3 ? 1 : i - 1);
      if (i >= 3) capacity += i - 1;
    }
    linear->add_domain(0);
    linear->add_domain(capacity);
    for (int k = 0; k < j; ++k) {
      for (int a = 0; a < 3; ++a) {
        for (int b = 0; b < 3; ++b) {
          if (a == b) continue;
          auto* amo = p.add_constraints()->mutable_at_most_one();
          amo->add_literals(k * height + a);
          amo->add_literals(j * height + b);
        }
      }
    }
  }
  for (int i = 0; i < 3; ++i) {
    auto* amo = p.add_constraints()->mutable_at_most_one();
    for (int j = 0; j < 5; ++j) amo->add_literals(j * height + i);
  }
  return p;
}

TEST(AdaptiveLexTest, V3OrdersOnlyResidualBooleanColumns) {
  CpModelProto p = BooleanLexColumns(8);
  CpModelProto native = p;
  ApplyLexPresolve(&native, SatParameters::ADAPTIVE_LEX_V2);
  ApplyLexPresolve(&p, SatParameters::ADAPTIVE_LEX_V3);
  ASSERT_EQ(ValidateCpModel(p), "");
  ASSERT_EQ(p.variables_size(), 55);
  const int added = p.constraints_size() - native.constraints_size();
  ASSERT_GE(added, 2);
  // Removing the comparisons recovers the exact native domains and
  // implication from the non-pivot members of the distinguished orbit.
  CpModelProto prefix = p;
  prefix.mutable_constraints()->DeleteSubrange(native.constraints_size(), added);
  EXPECT_EQ(prefix.SerializeAsString(), native.SerializeAsString());
  const auto& implication = native.constraints(native.constraints_size() - 1);
  ASSERT_TRUE(implication.has_bool_and());
  ASSERT_EQ(implication.enforcement_literal_size(), 1);
  ASSERT_EQ(implication.bool_and().literals_size(), 2);
  const int pivot = -1 - implication.enforcement_literal(0);
  ASSERT_GE(pivot, 0);
  for (int j = 0; j < 5; ++j) {
    if (j == pivot / 11) continue;
    for (int i = 0; i < 3; ++i) {
      EXPECT_EQ(p.variables(11 * j + i).domain(1), 0);
    }
  }
  // Greedy orbitope extraction need not recover every free column.
  std::array<bool, 5> used{};
  for (int i = native.constraints_size(); i < p.constraints_size(); ++i) {
    const auto& linear = p.constraints(i).linear();
    ASSERT_EQ(linear.vars_size(), 16);
    for (int k = 0; k < linear.vars_size(); ++k) {
      const int v = linear.vars(k);
      ASSERT_GE(v, 0);
      EXPECT_NE(v / 11, pivot / 11);
      ASSERT_GE(v % 11, 3);
      const int weight = 1 << (10 - v % 11);
      EXPECT_THAT(linear.coeffs(k), testing::AnyOf(weight, -weight));
      used[v / 11] = true;
    }
  }
  std::vector<int> cols;
  for (int j = 0; j < 5; ++j) {
    if (used[j]) cols.push_back(j);
  }
  ASSERT_EQ(cols.size(), added + 1);
  // Enumerate residual permutations with ties and a leading bit outweighing
  // all lower bits. Every orbit must retain exactly one tuple in either
  // branch of the native implication.
  for (int value : {0, 1}) {
    for (std::vector<int> keys : {std::vector<int>{0, 127, 128, 255},
                                  std::vector<int>{1, 1, 128, 128}}) {
      keys.resize(cols.size());
      int accepted = 0;
      do {
        std::vector<int64_t> x(p.variables_size());
        x[pivot] = value;
        for (int j = 0; j < cols.size(); ++j) {
          for (int i = 0; i < 8; ++i) {
            x[11 * cols[j] + 3 + i] = (keys[j] >> (7 - i)) & 1;
          }
        }
        ASSERT_TRUE(SolutionIsFeasible(native, x));
        accepted += SolutionIsFeasible(p, x);
      } while (std::next_permutation(keys.begin(), keys.end()));
      EXPECT_EQ(accepted, 1);
    }
  }
}

TEST(AdaptiveLexTest, V3SkipsShortResidualKeysAndLaterRounds) {
  for (int payload : {7, 8}) {
    CpModelProto p = BooleanLexColumns(payload);
    CpModelProto native = p;
    ApplyLexPresolve(&native, SatParameters::ADAPTIVE_LEX_V2);
    ApplyLexPresolve(&p, SatParameters::ADAPTIVE_LEX_V3,
                     /*first_iteration=*/payload == 7);
    EXPECT_EQ(p.SerializeAsString(), native.SerializeAsString());
  }
}

CpModelProto MatchingModel(int rows, int cols, bool require_row) {
  CpModelProto p;
  for (int i = 0; i < rows; ++i) {
    ConstraintProto* ct = p.add_constraints();
    auto* row =
        require_row ? ct->mutable_exactly_one() : ct->mutable_at_most_one();
    for (int j = 0; j < cols; ++j) {
      const int v = p.variables_size();
      auto* var = p.add_variables();
      var->add_domain(0);
      var->add_domain(1);
      row->add_literals(v);
      p.mutable_objective()->add_vars(v);
      p.mutable_objective()->add_coeffs(-1);
    }
  }
  for (int j = 0; j < cols; ++j) {
    auto* column = p.add_constraints()->mutable_at_most_one();
    for (int i = 0; i < rows; ++i) column->add_literals(i * cols + j);
  }
  return p;
}

// All models below have objective -sum(x). Record all feasible costs, not
// just the optimum. The number of solutions at a cost is allowed to decrease.
std::vector<int> FeasibleSizes(const CpModelProto& proto) {
  const int n = proto.variables_size();
  CHECK_LE(n, 12);
  std::vector<bool> possible(n + 1);
  std::vector<int64_t> x(n);
  for (int mask = 0; mask < (1 << n); ++mask) {
    int size = 0;
    for (int j = 0; j < n; ++j) {
      x[j] = (mask >> j) & 1;
      size += x[j];
    }
    if (!possible[size] && SolutionIsFeasible(proto, x)) possible[size] = true;
  }
  std::vector<int> sizes;
  for (int i = 0; i <= n; ++i) {
    if (possible[i]) sizes.push_back(i);
  }
  return sizes;
}

void RunStructuralPass(CpModelProto* proto,
                       SatParameters::StructuralSymmetryMode mode,
                       std::string* log, CpModelProto mapping = {},
                       bool first_iteration = true, bool diagnostics = false) {
  Model model;
  model.GetOrCreate<SatParameters>()->set_structural_symmetry(mode);
  model.GetOrCreate<SatParameters>()->set_log_symmetry_diagnostics(diagnostics);
  auto* logger = model.GetOrCreate<SolverLogger>();
  logger->EnableLogging(true);
  logger->AddInfoLoggingCallback([log](const std::string& s) { *log += s; });
  PresolveContext context(&model, proto, &mapping);
  ASSERT_EQ(context.InitializeNewDomains(), kOk);
  context.ReadObjectiveFromProto();
  ASSERT_EQ(DetectAndExploitSymmetriesInPresolve(&context, first_iteration), kOk);
  EXPECT_TRUE(context.ConstraintVariableUsageIsConsistent());
  context.WriteVariableDomainsToProto();
}

// Distinguishable items and equally many interchangeable sites. Placing the
// opening flags first lets native probing start on an unrestricted orbit.
// The weighted links distinguish the rows without distinguishing columns.
CpModelProto PackingColumns(int cost, int n = 5) {
  CpModelProto p;
  const int total = n * (n + 1) / 2;
  for (int i = 0; i < n + n * n; ++i) {
    auto* var = p.add_variables();
    var->add_domain(0);
    var->add_domain(1);
  }
  for (int i = 0; i < n; ++i) {
    auto* row = p.add_constraints()->mutable_exactly_one();
    for (int j = 0; j < n; ++j) row->add_literals(n + n * i + j);
  }
  for (int j = 0; j < n; ++j) {
    p.mutable_objective()->add_vars(j);
    p.mutable_objective()->add_coeffs(cost);
    // 1 <= load <= total if the site is open, and load = 0 otherwise.
    auto* link = p.add_constraints()->mutable_linear();
    link->add_vars(j);
    link->add_coeffs(-total);
    for (int i = 0; i < n; ++i) {
      link->add_vars(n + n * i + j);
      link->add_coeffs(i + 1);
    }
    link->add_domain(1 - total);
    link->add_domain(0);
  }
  return p;
}

// Enumerate the 5^5 placements directly. Every opening bit is determined
// by whether its site has a nonempty assignment.
std::array<bool, 6> FeasibleSiteCounts(const CpModelProto& p) {
  std::array<bool, 6> possible{};
  for (int code = 0; code < 3125; ++code) {
    std::vector<int64_t> x(30);
    int q = code;
    for (int i = 0; i < 5; ++i) {
      const int j = q % 5;
      q /= 5;
      x[j] = x[5 + 5 * i + j] = 1;
    }
    const int open = std::count(x.begin(), x.begin() + 5, 1);
    if (!possible[open] && SolutionIsFeasible(p, x)) possible[open] = true;
  }
  return possible;
}

TEST(StructuralSymmetryTest, V2RetriesOnlyForRewardedPackingColumns) {
  for (int cost : {-1, 1}) {
    for (auto mode : {SatParameters::AUTO_FIXING,
                      SatParameters::AUTO_FIXING_V2}) {
      CpModelProto p = PackingColumns(cost);
      ASSERT_EQ(ValidateCpModel(p), "");
      const auto sizes = FeasibleSiteCounts(p);
      ASSERT_THAT(sizes, ::testing::ElementsAre(false, true, true, true, true,
                                               true));
      std::string log;
      RunStructuralPass(&p, mode, &log, {}, true, true);
      EXPECT_EQ(FeasibleSiteCounts(p), sizes) << log;
      const bool retry = mode == SatParameters::AUTO_FIXING_V2 && cost < 0;
      EXPECT_EQ(log.find("[AutoDiag] triangle=") != std::string::npos, retry)
          << log;
      EXPECT_EQ(log.find("[AutoDiag] reason=commit") != std::string::npos,
                retry) << log;
    }
  }
}

TEST(StructuralSymmetryTest, V2SkipsMarginalGainsOnSmallPacking) {
  CpModelProto p = PackingColumns(-1, 3);
  const auto sizes = FeasibleSizes(p);
  std::string log;
  RunStructuralPass(&p, SatParameters::AUTO_FIXING_V2, &log, {}, true, true);
  EXPECT_THAT(log, ::testing::HasSubstr("[AutoDiag] reason=thin_margin"));
  EXPECT_EQ(FeasibleSizes(p), sizes);
}

TEST(StructuralSymmetryTest, V2DiagnosticLoggingPreservesDecisions) {
  CpModelProto quiet = PackingColumns(-1);
  CpModelProto verbose = quiet;
  std::string plain_log;
  std::string diag_log;
  RunStructuralPass(&quiet, SatParameters::AUTO_FIXING_V2, &plain_log);
  RunStructuralPass(&verbose, SatParameters::AUTO_FIXING_V2, &diag_log, {},
                    true, true);
  EXPECT_THAT(plain_log, ::testing::Not(::testing::HasSubstr("[AutoDiag]")));
  EXPECT_THAT(diag_log, ::testing::HasSubstr("[AutoDiag]"));
  EXPECT_EQ(quiet.SerializeAsString(), verbose.SerializeAsString());
}

TEST(StructuralSymmetryTest, V2ReportsBudgetLimitedStepsOnlyWithDiagnostics) {
  for (const int n : {5, 24}) {
    CpModelProto quiet = PackingColumns(-1, n);
    CpModelProto verbose = quiet;
    std::string plain_log;
    std::string diag_log;
    RunStructuralPass(&quiet, SatParameters::AUTO_FIXING_V2, &plain_log);
    RunStructuralPass(&verbose, SatParameters::AUTO_FIXING_V2, &diag_log, {},
                      true, true);
    EXPECT_EQ(quiet.SerializeAsString(), verbose.SerializeAsString());
    EXPECT_THAT(plain_log, ::testing::Not(::testing::HasSubstr("limited=")));
    EXPECT_THAT(diag_log, ::testing::HasSubstr("[AutoDiag] reason=commit"));
    // The first step for 24 sites needs 600 * 23 * 24 images. Five sites
    // fit in the budget even with a full stabilizer at every step.
    EXPECT_THAT(diag_log, ::testing::HasSubstr(
                              n == 24 ? " retry_limited=1" : " retry_limited=-"));
    EXPECT_THAT(diag_log, ::testing::HasSubstr(
                              n == 24 ? " limited=1" : " limited=-"));
  }
}

TEST(StructuralSymmetryTest, PartialMatchingAllowsEveryCardinality) {
  for (const auto mode : {SatParameters::STABILIZER_FIXING,
                          SatParameters::ROW_COLUMN_FIXING,
                          SatParameters::COMBINED_FIXING,
                          SatParameters::AUTO_FIXING}) {
    CpModelProto p = MatchingModel(3, 4, false);
    const auto sizes = FeasibleSizes(p);
    ASSERT_THAT(sizes, ::testing::ElementsAre(0, 1, 2, 3));
    std::string log;
    RunStructuralPass(&p, mode, &log);
    EXPECT_EQ(FeasibleSizes(p), sizes) << log;
    if (mode == SatParameters::STABILIZER_FIXING) {
      EXPECT_THAT(log, ::testing::HasSubstr("[Structural] rounds="));
      EXPECT_THAT(log, ::testing::Not(::testing::HasSubstr("rounds=0")));
      EXPECT_THAT(log, ::testing::Not(::testing::HasSubstr("rounds=1")));
    } else if (mode != SatParameters::AUTO_FIXING) {
      EXPECT_THAT(log, ::testing::HasSubstr("independent_axes=2"));
      // The detected generators can certify a proper submatrix. On that
      // block every non-diagonal entry, and only those entries, is fixed.
      const auto pos = log.find(" rows=");
      ASSERT_NE(pos, std::string::npos);
      int rows, cols, fixed;
      ASSERT_EQ(std::sscanf(log.c_str() + pos,
                            " rows=%d cols=%d matrix_fixed=%d", &rows, &cols,
                            &fixed),
                3);
      EXPECT_GE(std::min(rows, cols), 2);
      EXPECT_LE(rows * cols, 12);
      EXPECT_EQ(fixed, rows * cols - std::min(rows, cols));
      if (mode == SatParameters::ROW_COLUMN_FIXING) {
        int zeros = 0;
        for (const auto& variable : p.variables()) {
          if (variable.domain(1) == 0) ++zeros;
        }
        EXPECT_EQ(zeros, fixed);
      }
    }
  }
}

TEST(StructuralSymmetryTest, SimultaneousAxisExchangeDoesNotJustifyDiagonal) {
  // A 3-by-3 permutation matrix with exactly one diagonal entry. Fixing all
  // off-diagonal entries to zero would incorrectly prove infeasibility.
  for (const auto mode : {SatParameters::STABILIZER_FIXING,
                          SatParameters::ROW_COLUMN_FIXING,
                          SatParameters::COMBINED_FIXING,
                          SatParameters::AUTO_FIXING}) {
    CpModelProto p = MatchingModel(3, 3, true);
    auto* diagonal = p.add_constraints()->mutable_exactly_one();
    for (int v : {0, 4, 8}) diagonal->add_literals(v);
    ASSERT_THAT(FeasibleSizes(p), ::testing::ElementsAre(3));
    std::string log;
    RunStructuralPass(&p, mode, &log);
    EXPECT_THAT(log, ::testing::Not(::testing::HasSubstr("independent_axes=2")));
    EXPECT_THAT(FeasibleSizes(p), ::testing::ElementsAre(3)) << log;
  }
}

TEST(StructuralSymmetryTest, NegativeLiteralsAndIndependentCovers) {
  CpModelProto p = MatchingModel(3, 3, true);
  p.mutable_constraints()->DeleteSubrange(3, 3);
  for (auto& ct : *p.mutable_constraints()) {
    for (int& lit : *ct.mutable_exactly_one()->mutable_literals()) {
      lit = -lit - 1;
    }
  }
  std::string log;
  RunStructuralPass(&p, SatParameters::STABILIZER_FIXING, &log);
  EXPECT_THAT(log, ::testing::HasSubstr("rounds=3 fixed=9"));
  EXPECT_THAT(FeasibleSizes(p), ::testing::ElementsAre(6));
}

TEST(StructuralSymmetryTest, ConditionalCoverCannotForceARepresentative) {
  CpModelProto p = MatchingModel(1, 4, false);
  p.clear_constraints();
  auto* ct = p.add_constraints();
  ct->add_enforcement_literal(3);
  for (int v : {0, 1, 2}) ct->mutable_bool_or()->add_literals(v);
  const auto sizes = FeasibleSizes(p);
  std::string log;
  RunStructuralPass(&p, SatParameters::COMBINED_FIXING, &log);
  EXPECT_THAT(log, ::testing::HasSubstr("rounds=0 fixed=0"));
  EXPECT_EQ(FeasibleSizes(p), sizes);
}

TEST(StructuralSymmetryTest, ConservativeObjectiveAndRoundGuards) {
  for (int test = 0; test < 3; ++test) {
    CpModelProto p = MatchingModel(3, 4, false);
    CpModelProto mapping;
    if (test == 0) {
      *mapping.mutable_objective() = p.objective();
      mapping.mutable_objective()->set_scaling_factor(1);
      auto* fp = mapping.mutable_floating_point_objective();
      for (int i = 0; i < 12; ++i) {
        fp->add_vars(i);
        fp->add_coeffs(i == 0 ? -1.000001 : -1.0);
      }
    }
    std::string log;
    RunStructuralPass(&p, test == 1 ? SatParameters().structural_symmetry()
                                    : SatParameters::COMBINED_FIXING,
                      &log, mapping, test != 2);
    EXPECT_THAT(log, ::testing::Not(::testing::HasSubstr("[Structural]")));
  }
}

TEST(StructuralSymmetryTest, CheckGuardsBeforeModelCopy) {
  auto check = [](const CpModelProto& p, SatParameters initial = {}) {
    for (auto mode : {SatParameters::COMBINED_FIXING,
                      SatParameters::AUTO_FIXING_V2}) {
      Model model;
      auto* params = model.GetOrCreate<SatParameters>();
      *params = initial;
      params->set_num_workers(1);
      params->set_structural_symmetry(mode);
      AdaptGlobalParameters(p, &model);
      EXPECT_EQ(params->structural_symmetry(),
                SatParameters::STRUCTURAL_SYMMETRY_OFF);
    }
  };
  CpModelProto p = MatchingModel(3, 4, false);
  p.add_assumptions(1);
  check(p);
  p.clear_assumptions();
  p.mutable_solution_hint()->add_vars(0);
  p.mutable_solution_hint()->add_values(0);
  check(p);
  p.clear_solution_hint();
  p.mutable_symmetry();
  check(p);
  p.clear_symmetry();
  SatParameters params;
  params.set_enumerate_all_solutions(true);
  check(p, params);
  params.Clear();
  params.set_fill_tightened_domains_in_response(true);
  check(p, params);
  params.Clear();
  params.set_cp_model_direct_solve(true);
  check(p, params);
}

// Two 2 x 2 layers with simultaneous row and column symmetries. The two
// generators overlap, so the native orbitope has four rows and two columns.
// The integer upper bound t is fixed by every permutation.
CpModelProto IntegerLexColumns(int cost) {
  CpModelProto p;
  for (int i = 0; i < 9; ++i) {
    auto* v = p.add_variables();
    v->add_domain(0);
    v->add_domain(i == 8 ? 16 : 2);
  }
  for (int axis = 0; axis < 2; ++axis) {
    for (int j = 0; j < 2; ++j) {
      auto* ct = p.add_constraints()->mutable_linear();
      for (int i = 0; i < 8; ++i) {
        if (((i >> axis) & 1) != j) continue;
        ct->add_vars(i);
        ct->add_coeffs(i < 4 ? 1 : 2 + axis);
      }
      ct->add_vars(8);
      ct->add_coeffs(-1);
      ct->add_domain(-16);
      ct->add_domain(0);
    }
  }
  p.mutable_objective()->add_vars(8);
  p.mutable_objective()->add_coeffs(cost);
  return p;
}

TEST(AdaptiveLexTest, IntegerOrderRetainsAnExtensionAtEveryObjectiveValue) {
  for (const int sign : {-1, 1}) {
    const CpModelProto original = IntegerLexColumns(sign);
    CpModelProto p = original;
    ApplyLexPresolve(&p, SatParameters::ADAPTIVE_LEX_V3_WITH_OBJECTIVE);
    ASSERT_EQ(ValidateCpModel(p), "");
    ASSERT_EQ(p.variables_size(), 11);
    ASSERT_EQ(p.objective().vars_size(), 1);
    EXPECT_EQ(p.objective().vars(0), 8);
    EXPECT_EQ(p.objective().coeffs(0), sign);
    // Enumerate both endpoint values of every coordinate and all values
    // of t. Enumerate the two axes and both auxiliary bits independently.
    for (int code = 0; code < 256; ++code) {
      std::vector<int64_t> x(9);
      for (int i = 0; i < 8; ++i) x[i] = 2 * ((code >> i) & 1);
      for (int value = 0; value <= 16; ++value) {
        x[8] = value;
        const bool feasible = SolutionIsFeasible(original, x);
        auto y = x;
        y.resize(11);
        bool retained = false;
        for (int flip = 0; flip < 4 && !retained; ++flip) {
          for (int i = 0; i < 8; ++i) y[i] = x[i ^ flip];
          for (int mask = 0; mask < 4; ++mask) {
            y[9] = mask & 1;
            y[10] = mask >> 1;
            retained |= SolutionIsFeasible(p, y);
          }
        }
        EXPECT_EQ(feasible, retained) << code << " " << value;
      }
    }
  }
}

TEST(AdaptiveLexTest, IntegerOrderNeedsExplicitModeAndAnUntouchedObjective) {
  for (const auto mode : {SatParameters::ADAPTIVE_LEX_V2,
                          SatParameters::ADAPTIVE_LEX_V3}) {
    CpModelProto p = IntegerLexColumns(1);
    ApplyLexPresolve(&p, mode);
    EXPECT_EQ(p.variables_size(), 9);
  }
  CpModelProto p = IntegerLexColumns(1);
  p.mutable_objective()->set_vars(0, 0);
  p.mutable_objective()->add_vars(3);
  p.mutable_objective()->add_coeffs(1);
  ApplyLexPresolve(&p, SatParameters::ADAPTIVE_LEX_V3_WITH_OBJECTIVE);
  EXPECT_EQ(p.variables_size(), 9);
}

TEST(AdaptiveLexTest, V2SwitchesAreIndependentAndOptIn) {
  EXPECT_EQ(SatParameters().adaptive_lex(), SatParameters::ADAPTIVE_LEX_OFF);
  EXPECT_EQ(SatParameters().structural_symmetry(),
            SatParameters::STRUCTURAL_SYMMETRY_OFF);
  EXPECT_FALSE(SatParameters().log_symmetry_diagnostics());
  for (int mask = 0; mask < 4; ++mask) {
    Model model;
    auto* params = model.GetOrCreate<SatParameters>();
    params->set_num_workers(1);
    if (mask & 1) params->set_adaptive_lex(SatParameters::ADAPTIVE_LEX_V2);
    if (mask & 2) {
      params->set_structural_symmetry(SatParameters::AUTO_FIXING_V2);
    }
    params->set_log_symmetry_diagnostics(true);
    const auto lex = params->adaptive_lex();
    const auto structural = params->structural_symmetry();
    AdaptGlobalParameters(LexBlocks(), &model);
    EXPECT_EQ(params->adaptive_lex(), lex);
    EXPECT_EQ(params->structural_symmetry(), structural);
    AdaptGlobalParameters(PackingColumns(-1), &model);
    EXPECT_EQ(params->adaptive_lex(), SatParameters::ADAPTIVE_LEX_OFF);
    EXPECT_EQ(params->structural_symmetry(), structural);
  }
}

TEST(AdaptiveLexTest, CheckGuardsBeforeModelCopy) {
  auto check = [](CpModelProto proto, SatParameters initial = {}) {
    for (auto mode : {SatParameters::ADAPTIVE_LEX_AFTER_ORBIT,
                      SatParameters::ADAPTIVE_LEX_V2,
                      SatParameters::ADAPTIVE_LEX_V3,
                      SatParameters::ADAPTIVE_LEX_V3_WITH_OBJECTIVE}) {
      Model model;
      auto* params = model.GetOrCreate<SatParameters>();
      *params = initial;
      params->set_num_workers(1);
      params->set_adaptive_lex(mode);
      AdaptGlobalParameters(proto, &model);
      const bool allowed = proto.has_objective() &&
                           mode == SatParameters::ADAPTIVE_LEX_V3_WITH_OBJECTIVE;
      EXPECT_EQ(params->adaptive_lex(),
                allowed ? mode : SatParameters::ADAPTIVE_LEX_OFF);
    }
  };
  CpModelProto proto = LexBlocks();
  proto.mutable_objective()->add_vars(0);
  proto.mutable_objective()->add_coeffs(1);
  check(proto);
  proto.clear_objective();
  proto.mutable_floating_point_objective()->add_vars(0);
  proto.mutable_floating_point_objective()->add_coeffs(1.5);
  check(proto);
  proto.clear_floating_point_objective();
  proto.add_assumptions(3);
  check(proto);
  proto.clear_assumptions();
  proto.mutable_solution_hint()->add_vars(0);
  proto.mutable_solution_hint()->add_values(0);
  check(proto);
  proto.clear_solution_hint();
  proto.mutable_symmetry();
  check(proto);
  proto.clear_symmetry();
  SatParameters params;
  params.set_enumerate_all_solutions(true);
  params.set_keep_all_feasible_solutions_in_presolve(false);
  check(proto, params);
  params.Clear();
  params.set_fill_tightened_domains_in_response(true);
  check(proto, params);
  params.Clear();
  params.set_cp_model_direct_solve(true);
  check(proto, params);
}

}  // namespace
}  // namespace sat
}  // namespace operations_research
