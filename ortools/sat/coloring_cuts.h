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

#ifndef ORTOOLS_SAT_COLORING_CUTS_H_
#define ORTOOLS_SAT_COLORING_CUTS_H_

#include <cstdint>
#include <vector>

#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/presolve_context.h"
#include "ortools/util/logging.h"
#include "ortools/util/time_limit.h"

namespace operations_research::sat {

struct ColoringCutStats {
  int clique_rows = 0;
  int odd_rows = 0;
  int lower_bound = 0;
};

// Recognizes a Boolean coloring matrix using only unconditional constraints.
// Run once after reading the objective and before the first presolve pass.
// The added rows are redundant for every integer solution, including solutions
// that use more colors than necessary. No orbit or objective fixing is done.
ColoringCutStats AddColoringCuts(PresolveContext* context);

// On a validated input proto, return a complete feasible coloring only if
// a clique forces all objective variables to one. Otherwise return empty.
// The values use original indices, before presolve and postsolve mappings.
std::vector<int64_t> FindOptimalColoring(const CpModelProto& model,
                                         TimeLimit* limit, SolverLogger* logger);

}  // namespace operations_research::sat

#endif  // ORTOOLS_SAT_COLORING_CUTS_H_
