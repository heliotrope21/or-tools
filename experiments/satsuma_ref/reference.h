#pragma once

#include <string>

#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/model.h"
#include "ortools/sat/sat_parameters.pb.h"

namespace operations_research::sat::satsuma_ref {
struct Options {
  int depth = 8;
  bool reverse = false;
  bool trace = false;
  bool swaps_only = false;
  // Diagnostic controls for the shape of the first comparison graph.
  std::string order = "original";
};

struct Stats {
  std::string reason = "off";
  int gens = 0, fixes = 0, lex = 0, aux = 0, pinned = 0;
  int nodes = 0, skipped_rows = 0;
  int min_support = 0, max_support = 0, moved = 0, moved_integer = 0;
  int swaps = 0;
  int block_swaps = 0, block_moved = 0, chain = 0;
  bool reordered = false;
  bool limited = false;
  double detect_s = 0;
};

// Requires a valid, unpresolved proto. Only appends constraints/variables.
Stats Apply(CpModelProto& model, const SatParameters& params,
            bool fixing, bool lex, Options options = {});

// Leave output untouched on a bypass. Do not copy large rejected inputs.
Stats Adaptive(const CpModelProto& input, const SatParameters& params,
               CpModelProto& output, bool trace = false);

// Call site injected into temporary copies of the two stock converters.
CpSolverResponse Run(const CpModelProto& original, Model* model);
}  // namespace operations_research::sat::satsuma_ref
