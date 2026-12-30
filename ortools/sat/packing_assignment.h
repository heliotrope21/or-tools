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

#ifndef ORTOOLS_SAT_PACKING_ASSIGNMENT_H_
#define ORTOOLS_SAT_PACKING_ASSIGNMENT_H_

#include <cstdint>
#include <optional>
#include <vector>

#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/presolve_context.h"

namespace operations_research::sat {

struct PackingCertificate {
  std::optional<int64_t> inner_bound;
  std::vector<int64_t> optimal_solution;
};

// Work only on a validated original model. No decision made by this probe
// is a fixing on the working model.
PackingCertificate ProbePackingAssignment(const CpModelProto& model,
                                           PresolveContext* context);

// Bounds and matching on an integer GCC assignment relaxation. Uses the
// original variable numbering and validates any solution on the full model.
PackingCertificate ProbeWarehouse(const CpModelProto& model,
                                  PresolveContext* context);

}  // namespace operations_research::sat

#endif  // ORTOOLS_SAT_PACKING_ASSIGNMENT_H_
