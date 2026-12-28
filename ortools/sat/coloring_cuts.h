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

// On a validated input and its initial copy, before any variable remapping,
// return a complete feasible coloring only if it attains a proven lower bound
// from a clique or from exhaustive exclusions on the common graph.
// In slack mode, reuse the same evidence for requested cuts on failure.
// A positive deferred_bound is an activation count certified on the graph
// but not injected into the working LP. Publish it after the search.
std::vector<int64_t> FindOptimalColoring(const CpModelProto& model,
                                         PresolveContext* context,
                                         int* deferred_bound);

}  // namespace operations_research::sat

#endif  // ORTOOLS_SAT_COLORING_CUTS_H_
