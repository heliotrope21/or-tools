// Experimental presolve hook for a build-tree copy only.
#ifndef SATSUMA_REF_FORCED_BOUND_PRIMAL_H_
#define SATSUMA_REF_FORCED_BOUND_PRIMAL_H_

#include <bitset>
#include <cstdint>
#include <tuple>
#include <vector>

#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/presolve_context.h"

namespace operations_research::sat::coloring_experiment {

// Start with the certified clique. Then use maximum cardinality search,
// choosing a vertex adjacent to the most previously colored vertices. Break
// ties by degree and row number. This differs from the DSATUR order used to
// size the test models. Every choice is derived from the working model.
template <typename Matrix>
bool TryHint(const Matrix& matrix, const std::vector<int>& clique,
             PresolveContext* context, int64_t* work) {
  const auto& model = context->WorkingModel();
  const auto& p = context->params();
  const int n = matrix.cell.size();
  const int m = matrix.activation.size();
  if (clique.size() != m || context->NumVariables() != m * (n + 1) ||
      model.has_solution_hint() || context->solution_crush().SolutionIsLoaded() ||
      !model.assumptions().empty() || p.enumerate_all_solutions() ||
      p.keep_all_feasible_solutions_in_presolve() || p.fix_variables_to_their_hinted_value() ||
      !p.use_optimization_hints() || context->time_limit()->LimitReached()) {
    return false;
  }
  std::vector<int> colors(n, -1);
  std::vector<int> count(n);
  std::vector<int64_t> values(context->NumVariables(), 0);
  for (int y : matrix.activation) values[y] = 1;
  for (int step = 0; step < n; ++step) {
    int v = -1;
    if (step < m) {
      v = clique[step];
    } else {
      std::tuple<int, int, int> best(-1, -1, 0);
      for (int i = 0; i < n; ++i) {
        if (colors[i] != -1) continue;
        const std::tuple<int, int, int> score(count[i], matrix.adj[i].count(), -i);
        if (score > best) {
          best = score;
          v = i;
        }
      }
    }
    if (v < 0 || colors[v] >= 0) return false;
    *work += 2 * n;
    std::vector<bool> forbidden(m);
    for (int i = 0; i < n; ++i) {
      if (!matrix.adj[v].test(i)) continue;
      ++count[i];
      if (colors[i] >= 0) forbidden[colors[i]] = true;
    }
    int j = 0;
    while (j < m && forbidden[j]) ++j;
    if (j == m) return false;
    colors[v] = j;
    // An isolated row has no edge-derived column map. Try one of its
    // choices, then verify all constraints, including side constraints.
    const int x = matrix.adj[v].none() ? matrix.first[v] : matrix.cell[v][j];
    if (x < 0) return false;
    values[x] = 1;
  }
  *work += context->NumConstraints() + context->NumVariables();
  if (context->time_limit()->LimitReached() ||
      !SolutionIsFeasible(model, values)) return false;
  for (int i = 0; i < context->NumVariables(); ++i) {
    if (!context->DomainOf(i).Contains(values[i])) return false;
  }
  context->solution_crush().LoadSolution(values);
  return true;
}

}  // namespace operations_research::sat::coloring_experiment

#endif  // SATSUMA_REF_FORCED_BOUND_PRIMAL_H_
