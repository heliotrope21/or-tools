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

#include <algorithm>
#include <bitset>
#include <cstddef>
#include <cstdint>
#include <set>
#include <tuple>
#include <utility>
#include <vector>

#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_utils.h"
#include "ortools/sat/presolve_context.h"
#include "ortools/sat/sat_parameters.pb.h"
#include "ortools/util/logging.h"
#include "ortools/util/time_limit.h"

namespace operations_research::sat {
namespace {

// Bounds on the dense intersection graph and on the extra presolve work.
constexpr int kMaxVertices = 256;
constexpr int kMaxColors = 128;
constexpr int kMaxAddedTerms = 250000;
using Graph = std::vector<std::bitset<kMaxVertices>>;
using Groups = std::set<std::vector<int>>;

struct Matrix {
  std::vector<int> activation;
  std::vector<int> first;  // One choice per row, including isolated vertices.
  std::vector<std::vector<int>> cell;
  Graph adj;
};

bool FreeBoolean(const PresolveContext& context, int v) {
  return v >= 0 && !context.VariableWasRemoved(v) && context.MinOf(v) == 0 &&
         context.MaxOf(v) == 1;
}

// A uniform objective is a cheap filter for the activation variables. Its
// coefficients are never used as evidence of a constraint or a symmetry.
bool FindActivations(const PresolveContext& context, Matrix* matrix) {
  const auto& objective = context.ObjectiveMap();
  if (objective.size() < 2 || objective.size() > kMaxColors) return false;
  const int64_t unit = objective.begin()->second;
  for (const auto& [v, coeff] : objective) {
    if (unit <= 0 || coeff != unit || !FreeBoolean(context, v)) return false;
    matrix->activation.push_back(v);
  }
  return true;
}

template <typename IsFreeBoolean>
bool FindRows(const CpModelProto& model, IsFreeBoolean is_free_boolean,
              bool accept_pair, Matrix* matrix, std::vector<int>* row,
              std::vector<int>* color) {
  const int m = matrix->activation.size();
  std::sort(matrix->activation.begin(), matrix->activation.end());
  if (std::adjacent_find(matrix->activation.begin(), matrix->activation.end()) !=
      matrix->activation.end()) {
    return false;
  }
  color->assign(model.variables_size(), -1);
  row->assign(model.variables_size(), -1);
  for (int j = 0; j < m; ++j) (*color)[matrix->activation[j]] = j;

  int n = 0;
  for (const ConstraintProto& ct : model.constraints()) {
    if (!ct.enforcement_literal().empty()) continue;
    if (!ct.has_exactly_one() && !ct.has_linear()) continue;
    const auto& vars = ct.has_exactly_one() ? ct.exactly_one().literals()
                                            : ct.linear().vars();
    if (vars.size() != m) continue;
    if (ct.has_linear()) {
      const auto& l = ct.linear();
      if (l.domain_size() != 2 || l.domain(0) != 1 || l.domain(1) != 1 ||
          !std::all_of(l.coeffs().begin(), l.coeffs().end(),
                       [](int64_t c) { return c == 1; })) {
        continue;
      }
    }
    // Greedily retain disjoint rows. Repeated variables do not prove cover.
    int used = 0;
    for (int v : vars) {
      if (!is_free_boolean(v) || (*color)[v] >= 0 || (*row)[v] >= 0) {
        break;
      }
      (*row)[v] = n;
      ++used;
    }
    if (used != m) {
      for (int i = 0; i < used; ++i) (*row)[vars.Get(i)] = -1;
      continue;
    }
    matrix->first.push_back(vars.Get(0));
    if (++n > kMaxVertices) return false;
  }
  if (n < (accept_pair ? 2 : 3)) return false;
  matrix->cell.assign(n, std::vector<int>(m, -1));
  return true;
}

// Extract x_a + x_b <= y, independent of term order. An AMO on the two
// variables and the negated activation literal is equivalent. Rows with
// enforcement literals or looser right-hand sides prove no such edge.
bool ReadEdge(const ConstraintProto& ct, int* a, int* b, int* y) {
  if (!ct.enforcement_literal().empty()) return false;
  if (ct.has_linear()) {
    const auto& l = ct.linear();
    if (l.vars_size() != 3 || l.domain_size() != 2 || l.domain(1) != 0) {
      return false;
    }
    for (int i = 0; i < 3; ++i) {
      if (l.vars(i) < 0) return false;
      if (l.coeffs(i) == -1 && *y < 0) {
        *y = l.vars(i);
      } else if (l.coeffs(i) == 1) {
        (*a < 0 ? *a : *b) = l.vars(i);
      } else {
        return false;
      }
    }
  } else if (ct.has_at_most_one() && ct.at_most_one().literals_size() == 3) {
    for (int lit : ct.at_most_one().literals()) {
      if (RefIsPositive(lit)) {
        (*a < 0 ? *a : *b) = lit;
      } else {
        *y = PositiveRef(lit);
      }
    }
  }
  return *a >= 0 && *b >= 0 && *y >= 0;
}

template <typename IsFreeBoolean>
bool RecoverGraph(const CpModelProto& model, IsFreeBoolean is_free_boolean,
                  bool accept_pair, Matrix* matrix) {
  std::vector<int> row, color;
  if (!FindRows(model, is_free_boolean, accept_pair, matrix, &row, &color)) {
    return false;
  }
  const int n = matrix->cell.size();
  const int m = matrix->activation.size();
  std::vector<std::bitset<kMaxColors>> witnesses(n * n);
  std::vector<int> column(model.variables_size(), -1);
  for (const ConstraintProto& ct : model.constraints()) {
    int a = -1, b = -1, y = -1;
    if (!ReadEdge(ct, &a, &b, &y)) continue;
    const int j = color[y];
    if (j < 0 || row[a] < 0 || row[b] < 0 || row[a] == row[b]) continue;
    // Require one-to-one incidence. In particular, a variable appearing with
    // two activations cannot stand for two different colors of the same row.
    for (int v : {a, b}) {
      int& cell = matrix->cell[row[v]][j];
      if ((cell >= 0 && cell != v) || (column[v] >= 0 && column[v] != j)) {
        return false;
      }
      cell = v;
      column[v] = j;
    }
    const auto [u, v] = std::minmax(row[a], row[b]);
    witnesses[u * n + v].set(j);
  }
  // Intersect edges across columns. Every incident row then has all m
  // distinct cells, so it is exactly the cover collected in FindRows().
  matrix->adj.resize(n);
  bool found = false;
  for (int u = 0; u < n; ++u) {
    for (int v = u + 1; v < n; ++v) {
      if (witnesses[u * n + v].count() != m) continue;
      matrix->adj[u].set(v);
      matrix->adj[v].set(u);
      found = true;
    }
  }
  return found;
}

// Grow a clique from each start vertex. Every candidate is a neighbor of
// all previous choices. Prefer high induced degree, then graph degree.
Groups FindCliques(const Graph& adj, std::size_t target, TimeLimit* limit,
                   int64_t* work, bool keep_largest = false) {
  Groups groups;
  std::size_t minimum = keep_largest ? 3 : target;
  const int n = adj.size();
  for (int root = 0; root < n; ++root) {
    if (limit->LimitReached()) break;
    std::vector<int> clique = {root};
    auto candidates = adj[root];
    while (candidates.any()) {
      // In slack mode, only grow a clique if it can improve the best seed.
      // A zero target with keep_largest=false collects all clique cuts.
      if (clique.size() + candidates.count() < minimum) break;
      int best = -1;
      std::pair<int, int> score(-1, -1);
      *work += n;
      for (int i = 0; i < n; ++i) {
        if (!candidates.test(i)) continue;
        const std::pair<int, int> next((adj[i] & candidates).count(),
                                       adj[i].count());
        if (next > score) {
          best = i;
          score = next;
        }
      }
      clique.push_back(best);
      candidates &= adj[best];
    }
    if (clique.size() < 3 || clique.size() < minimum) continue;
    const bool reached = target > 0 && clique.size() >= target;
    if (keep_largest) {
      groups.clear();
      minimum = clique.size() + 1;
    }
    std::sort(clique.begin(), clique.end());
    groups.insert(std::move(clique));
    if (reached) break;
  }
  return groups;
}

// An edge between vertices at equal BFS depth closes a simple odd cycle
// through the lowest common ancestor. Triangles are handled as cliques.
Groups FindOddCycles(const Graph& adj, TimeLimit* limit, int64_t* work) {
  Groups groups;
  const int n = adj.size();
  std::vector<int> parent(n), depth(n), queue(n);
  for (int root = 0; root < n; ++root) {
    if (limit->LimitReached()) break;
    std::fill(depth.begin(), depth.end(), -1);
    depth[root] = 0;
    queue[0] = root;
    int end = 1;
    bool done = false;
    for (int head = 0; head < end && !done; ++head) {
      const int u = queue[head];
      *work += n;
      for (int v = 0; v < n; ++v) {
        if (!adj[u].test(v)) continue;
        if (depth[v] == -1) {
          depth[v] = depth[u] + 1;
          parent[v] = u;
          queue[end++] = v;
        } else if (depth[u] == depth[v]) {
          int a = u;
          int b = v;
          std::vector<int> cycle;
          while (a != b) {
            cycle.push_back(a);
            cycle.push_back(b);
            a = parent[a];
            b = parent[b];
          }
          cycle.push_back(a);
          if (cycle.size() >= 5) {
            std::sort(cycle.begin(), cycle.end());
            groups.insert(std::move(cycle));
          }
          done = true;
          break;
        }
      }
    }
  }
  return groups;
}

// For a clique at most one vertex uses j. Summing the edge inequalities
// around an odd cycle of length 2k+1 and rounding down gives at most k if
// j is active, and zero otherwise.
void AddColumnRows(const Matrix& matrix, const std::vector<int>& group,
                   int k, PresolveContext* context) {
  const int m = matrix.activation.size();
  for (int j = 0; j < m; ++j) {
    auto* linear = context->AddConstraint()->mutable_linear();
    linear->add_vars(matrix.activation[j]);
    linear->add_coeffs(-k);
    for (int v : group) {
      linear->add_vars(matrix.cell[v][j]);
      linear->add_coeffs(1);
    }
    linear->add_domain(-k);
    linear->add_domain(0);
  }
}

// Assign exactly k distinct activation columns, even after a restart. The
// projection of the common clique proves that no solution can use fewer.
std::vector<int64_t> ColoringValues(const Matrix& matrix,
                                    const std::vector<int>& colors, int k,
                                    int offset) {
  const int n = matrix.cell.size();
  const int m = matrix.activation.size();
  std::vector<int64_t> values(m * (n + 1), 0);
  for (int j = 0; j < k; ++j) {
    values[matrix.activation[(j + offset) % m]] = 1;
  }
  for (int i = 0; i < n; ++i) {
    // An isolated vertex has no edge-derived column mapping.
    const int column = (colors[i] + offset) % m;
    const int x =
        matrix.adj[i].none() ? matrix.first[i] : matrix.cell[i][column];
    values[x] = 1;
  }
  return values;
}

// Maximum cardinality order after the seed clique. Failure is never a
// proof of infeasibility.
std::vector<int64_t> GreedyColoring(const Matrix& matrix,
                                    const std::vector<int>& clique) {
  const int n = matrix.cell.size();
  const int m = matrix.activation.size();
  const int k = clique.size();
  if (k < 2 || k > m) return {};
  std::vector<int> colors(n, -1);
  std::vector<int> count(n, 0);
  for (int step = 0; step < n; ++step) {
    int v = -1;
    if (step < k) {
      v = clique[step];
    } else {
      std::tuple<int, int, int> best(-1, -1, 0);
      for (int i = 0; i < n; ++i) {
        if (colors[i] >= 0) continue;
        const std::tuple<int, int, int> score(count[i], matrix.adj[i].count(),
                                              -i);
        if (score > best) {
          best = score;
          v = i;
        }
      }
    }
    std::bitset<kMaxColors> forbidden;
    for (int i = 0; i < n; ++i) {
      if (!matrix.adj[v].test(i)) continue;
      ++count[i];
      if (colors[i] >= 0) forbidden.set(colors[i]);
    }
    int j = 0;
    while (j < k && forbidden.test(j)) ++j;
    if (j == k) return {};
    colors[v] = j;
  }
  return ColoringValues(matrix, colors, k, /*offset=*/0);
}

// DSATUR counts distinct neighboring colors, not colored neighbors. Keep
// multiplicities so that moving a blocker removes a forbidden color exactly
// when the last neighbor of that color moves. All state is local to a start.
std::vector<int64_t> SaturationColoring(
    const Matrix& matrix, const std::vector<int>& seed, int start,
    bool allow_repairs, TimeLimit* limit, int64_t* work, int* repairs) {
  const int n = matrix.cell.size();
  const int k = seed.size();
  constexpr int kMaxRepairs = 4;
  std::vector<int> colors(n, -1), saturation(n), degree(n), residual(n);
  std::vector<int> multiplicity(n * k);
  std::bitset<kMaxVertices> fixed;
  *work += n * k;
  for (int i = 0; i < n; ++i) {
    degree[i] = residual[i] = matrix.adj[i].count();
  }
  auto assign = [&](int v, int color) {
    const int old = colors[v];
    colors[v] = color;
    *work += n;
    for (int u = 0; u < n; ++u) {
      if (!matrix.adj[v].test(u)) continue;
      if (old == -1) {
        --residual[u];
      } else if (--multiplicity[u * k + old] == 0) {
        --saturation[u];
      }
      if (++multiplicity[u * k + color] == 1) ++saturation[u];
    }
  };
  auto first_free = [&](int v) {
    for (int c = 0; c < k; ++c) {
      ++*work;
      if (c != colors[v] && multiplicity[v * k + c] == 0) return c;
    }
    return -1;
  };

  // Deterministic starts require no random state from the solver. Change
  // the clique order, the degree tie-break, and finally the column subset.
  for (int i = 0; i < k; ++i) {
    fixed.set(seed[i]);
    int color = i;
    if (start == 1) color = k - 1 - i;
    if (start == 2) color = (i + 1) % k;
    if (start == 3) color = (i + k / 2) % k;
    assign(seed[i], color);
  }
  for (int step = k; step < n; ++step) {
    if (limit->LimitReached()) return {};
    int v = -1;
    std::tuple<int, int, int> best(-1, -1, 0);
    *work += n;
    for (int i = 0; i < n; ++i) {
      if (colors[i] != -1) continue;
      const int tie = (start == 1 || start == 2) ? residual[i] : degree[i];
      const auto score = std::make_tuple(saturation[i], tie, start % 2 ? i : -i);
      if (score > best) {
        best = score;
        v = i;
      }
    }
    int color = first_free(v);
    if (color < 0 && allow_repairs && *repairs < kMaxRepairs) {
      // Only one neighbor may be blocking this color. Move that neighbor
      // to a free color without changing the seed or recursing.
      std::vector<int> blocker(k, -1);
      *work += n + k;
      for (int u = 0; u < n; ++u) {
        if (!matrix.adj[v].test(u) || fixed.test(u) || colors[u] < 0) continue;
        if (multiplicity[v * k + colors[u]] == 1) blocker[colors[u]] = u;
      }
      for (int c = 0; c < k; ++c) {
        const int u = blocker[c];
        if (u < 0) continue;
        const int alternate = first_free(u);
        if (alternate < 0) continue;
        assign(u, alternate);
        ++*repairs;
        color = c;
        break;
      }
    }
    if (color < 0) return {};
    assign(v, color);
  }
  const int offset = start >= 2 ? matrix.activation.size() - k : 0;
  return ColoringValues(matrix, colors, k, offset);
}

// A single common edge suffices to certify two colors, even if more columns
// are available. Keep pairs out of the triangle and odd-cycle cut machinery.
std::vector<int> ColoringSeed(const Matrix& matrix, const Groups& cliques) {
  if (!cliques.empty()) {
    return *std::max_element(cliques.begin(), cliques.end(),
                             [](const auto& a, const auto& b) {
                               return a.size() < b.size();
                             });
  }
  const int n = matrix.adj.size();
  for (int i = 0; i < n; ++i) {
    if (matrix.adj[i].none()) continue;
    for (int j = i + 1; j < n; ++j) {
      if (matrix.adj[i].test(j)) return {i, j};
    }
  }
  return {};
}

ColoringCutStats ApplyColoringCuts(PresolveContext* context,
                                   const Matrix& matrix, const Groups& cliques,
                                   double start, int64_t work);

}  // namespace

std::vector<int64_t> FindOptimalColoring(const CpModelProto& model,
                                         PresolveContext* context) {
  const SatParameters& p = context->params();
  const bool slack = p.use_coloring_primal_with_slack();
  TimeLimit* const limit = context->time_limit();
  const auto& obj = model.objective();
  const int m = obj.vars_size();
  const int size = model.variables_size();
  // CopyModel removes zero terms and merges duplicates. In slack mode this
  // is our only graph scan, so use these normalized rows even for cuts.
  // The objective, Boolean eligibility and final check stay on the input.
  const auto& rows = slack ? context->WorkingModel() : model;
  if (m < 3 || m > kMaxColors || size % m != 0 ||
      size / m - 1 < (slack ? 2 : m) || size / m - 1 > kMaxVertices ||
      rows.variables_size() != size || rows.constraints_size() > 500000 ||
      model.constraints_size() > 500000 ||
      obj.integer_scaling_factor() != 0 || obj.integer_before_offset() != 0 ||
      obj.integer_after_offset() != 0 || limit->LimitReached()) {
    return {};
  }
  const auto is_boolean = [&](int v) {
    if (v < 0) return false;
    const auto& var = model.variables(v);
    return var.domain_size() == 2 && var.domain(0) == 0 && var.domain(1) == 1;
  };
  Matrix matrix;
  for (int j = 0; j < m; ++j) {
    if (!is_boolean(obj.vars(j)) || obj.coeffs(j) <= 0 ||
        obj.coeffs(j) != obj.coeffs(0)) {
      return {};
    }
    matrix.activation.push_back(obj.vars(j));
  }

  const double start = limit->GetElapsedTime();
  SOLVER_LOG(context->logger(),
             slack ? "[ColoringGraph] normalized" : "[ColoringGraph] original");
  const bool all_cliques =
      slack && (p.add_coloring_clique_cuts() || p.add_coloring_lower_bound());
  const bool reuse = slack && (all_cliques || p.add_coloring_forced_bound() ||
                               p.add_coloring_odd_cycle_cuts());
  Groups cliques;
  double dtime = 0;
  auto charge = [&](int64_t work) {
    dtime += 1e-8 * work;
    limit->AdvanceDeterministicTime(1e-8 * work);
  };
  const bool found = RecoverGraph(rows, is_boolean, slack, &matrix);
  charge(2LL * rows.constraints_size() + size);
  auto attempt = [&]() -> std::vector<int64_t> {
    if (!found || limit->LimitReached()) return {};
    int64_t work = 0;
    cliques = FindCliques(matrix.adj, all_cliques ? 0 : m, limit, &work,
                          /*keep_largest=*/slack && !all_cliques);
    charge(work);
    const int n = matrix.cell.size();
    if (size != m * (n + 1) || limit->LimitReached()) return {};
    if (!slack && cliques.empty()) return {};
    // In each column j at most y[j] vertices of this same clique can be
    // assigned. Summing all k exactly-one rows proves k <= sum(y). With
    // distinct activations and equal positive costs, attaining k is optimal.
    const std::vector<int> seed = ColoringSeed(matrix, cliques);
    auto verified = [&](const std::vector<int64_t>& values) {
      if (values.empty() || limit->LimitReached()) return false;
      // Every candidate must satisfy the original domains, side constraints
      // and objective domain, even after a change of palette.
      const bool valid = SolutionIsFeasible(model, values) &&
                         SolutionCanBeOptimal(model, values);
      charge(model.constraints_size() + size);
      return valid && !limit->LimitReached();
    };
    auto solution = GreedyColoring(matrix, seed);
    charge(2LL * n * n);
    if (verified(solution)) return solution;

    const int level = p.coloring_primal_retry_level();
    if (!slack || level == 0 || seed.size() < 2 || seed.size() > m ||
        limit->LimitReached()) {
      return {};
    }
    const double retry_start = limit->GetElapsedTime();
    const double before = dtime;
    const int max_tries = level == 3 ? 4 : 1;
    int tries = 0;
    int total_repairs = 0;
    int winner = 0;
    while (tries < max_tries && !limit->LimitReached()) {
      int repairs = 0;
      work = 0;
      solution = SaturationColoring(matrix, seed, tries, level >= 2, limit,
                                    &work, &repairs);
      ++tries;
      total_repairs += repairs;
      charge(work);
      if (verified(solution)) {
        winner = tries;
        break;
      }
    }
    SOLVER_LOG(context->logger(), "[ColoringRetry] tries=", tries,
               " repairs=", total_repairs, " winner=", winner,
               " time=", limit->GetElapsedTime() - retry_start,
               " dtime=", dtime - before);
    if (winner == 0) return {};
    return solution;
  };
  auto result = attempt();
  SOLVER_LOG(context->logger(), "[ColoringPrimal] time=",
             limit->GetElapsedTime() - start, " dtime=", dtime,
             " verified=", !result.empty());
  if (reuse && result.empty()) {
    // CopyModel preserves the original variable indices. Add only redundant
    // rows here, before fixed variables can be removed. No graph, indices or
    // failed candidate survive the call. A negative scan is also final.
    context->coloring_cuts_processed = true;
    if (found && !limit->LimitReached()) {
      ApplyColoringCuts(context, matrix, cliques, limit->GetElapsedTime(), 0);
    }
  }
  return result;
}

ColoringCutStats AddColoringCuts(PresolveContext* context) {
  const SatParameters& p = context->params();
  const bool clique = p.add_coloring_clique_cuts();
  const bool odd = p.add_coloring_odd_cycle_cuts();
  const bool forced_only =
      p.add_coloring_forced_bound() && !p.add_coloring_lower_bound();
  const bool bound = p.add_coloring_lower_bound() || forced_only;
  ColoringCutStats stats;
  TimeLimit* limit = context->time_limit();
  if (context->coloring_cuts_processed || (!clique && !odd && !bound) ||
      !p.cp_model_presolve() ||
      p.max_presolve_iterations() == 0 || p.cp_model_pure_sat_presolve() ||
      p.cp_model_direct_solve() || context->lrat_proof_handler != nullptr ||
      context->WorkingModel().has_symmetry() || context->NumVariables() > 200000 ||
      context->NumConstraints() > 500000 || limit->LimitReached()) {
    return stats;
  }
  const double start = limit->GetElapsedTime();
  Matrix matrix;
  if (!FindActivations(*context, &matrix)) return stats;
  SOLVER_LOG(context->logger(), "[ColoringGraph] working");
  if (!RecoverGraph(context->WorkingModel(),
                    [&](int v) { return FreeBoolean(*context, v); },
                    p.add_coloring_forced_bound() && matrix.activation.size() == 2,
                    &matrix) ||
      limit->LimitReached()) {
    return stats;
  }
  int64_t work = 2LL * context->NumConstraints() + context->NumVariables();
  Groups cliques;
  if (clique || bound) {
    const int target = forced_only && !clique ? matrix.activation.size() : 0;
    cliques = FindCliques(matrix.adj, target, limit, &work);
  }
  return ApplyColoringCuts(context, matrix, cliques, start, work);
}

namespace {

ColoringCutStats ApplyColoringCuts(PresolveContext* context,
                                   const Matrix& matrix, const Groups& cliques,
                                   double start, int64_t work) {
  const SatParameters& p = context->params();
  const bool clique = p.add_coloring_clique_cuts();
  const bool odd = p.add_coloring_odd_cycle_cuts();
  const bool forced_only =
      p.add_coloring_forced_bound() && !p.add_coloring_lower_bound();
  const bool bound = p.add_coloring_lower_bound() || forced_only;
  ColoringCutStats stats;
  TimeLimit* limit = context->time_limit();
  const int m = matrix.activation.size();
  // RecoverGraph() witnessed at least one edge in every column. Summing
  // that edge across columns forces both activations when m == 2.
  if (p.add_coloring_forced_bound() && m == 2) stats.lower_bound = 2;
  int added_terms = 0;
  auto process = [&](const Groups& groups, bool is_clique, bool add_rows,
                     int* count) {
    for (const auto& group : groups) {
      if (limit->LimitReached()) break;
      const int size = group.size();
      const int k = is_clique ? 1 : size / 2;
      // Project the SAME group over all columns using its exactly-one rows:
      // |group| <= k * sum(y). The column rows need not be materialized.
      if (bound) {
        const int projected = (size + k - 1) / k;
        if (!forced_only || projected >= m) {
          stats.lower_bound = std::max(stats.lower_bound, projected);
        }
      }
      const int terms = (size + 1) * m;
      if (!add_rows || added_terms + terms > kMaxAddedTerms) continue;
      AddColumnRows(matrix, group, k, context);
      added_terms += terms;
      *count += m;
    }
  };
  if (clique || bound) {
    process(cliques, true, clique, &stats.clique_rows);
  }
  // Prefer clique rows when both families are requested. Any triangle
  // already proves the lower bound of three provided by an odd cycle.
  const bool need_odd_rows = odd && (!clique || cliques.empty());
  const bool need_odd_bound =
      bound && cliques.empty() && (!forced_only || m <= 3);
  if ((need_odd_rows || need_odd_bound) && !limit->LimitReached()) {
    process(FindOddCycles(matrix.adj, limit, &work), false, odd,
            &stats.odd_rows);
  }
  if (stats.lower_bound > 0) {
    auto* linear = context->AddConstraint()->mutable_linear();
    for (int y : matrix.activation) {
      linear->add_vars(y);
      linear->add_coeffs(1);
    }
    linear->add_domain(stats.lower_bound);
    linear->add_domain(std::max(m, stats.lower_bound));
    added_terms += m;
    context->UpdateRuleStats("coloring: activation lower bound");
  }
  if (stats.clique_rows) context->UpdateRuleStats("coloring: clique cuts");
  if (stats.odd_rows) context->UpdateRuleStats("coloring: odd cycle cuts");
  const double dtime = 1e-8 * (work + added_terms);
  limit->AdvanceDeterministicTime(dtime);
  SOLVER_LOG(context->logger(), "[ColoringCuts] clique=", stats.clique_rows,
             " odd=", stats.odd_rows, " bound=", stats.lower_bound,
             " time=", limit->GetElapsedTime() - start, " dtime=", dtime);
  return stats;
}

}  // namespace
}  // namespace operations_research::sat
