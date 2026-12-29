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

#include "ortools/sat/packing_assignment.h"

#include <algorithm>
#include <cstdint>
#include <functional>
#include <limits>
#include <numeric>
#include <set>
#include <tuple>
#include <utility>
#include <vector>

#include "absl/strings/str_join.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_utils.h"
#include "ortools/sat/sat_parameters.pb.h"
#include "ortools/util/logging.h"
#include "ortools/util/time_limit.h"

namespace operations_research::sat {
namespace {

// Keep products, costs, dual prices and all subset sums well within int64.
constexpr int kMaxItems = 200;
constexpr int kMaxColumns = 100;
constexpr int64_t kMaxTerm = 1000000;
constexpr int64_t kInfinity = std::numeric_limits<int64_t>::max();
enum Kind { kBins = 1, kLoad = 2, kAssignment = 3 };

struct Column {
  int control = -1;
  int64_t capacity = 0;
  std::vector<int> cell;
  std::vector<int64_t> weight;
  std::vector<int64_t> cost;
};

struct Matrix {
  int n = 0;
  int m = 0;
  Kind kind = kBins;
  int64_t unit = 1;
  std::vector<Column> columns;
};

bool IsBoolean(const CpModelProto& model, int v) {
  if (v < 0) return false;
  const auto& d = model.variables(v).domain();
  return d.size() == 2 && d[0] == 0 && d[1] == 1;
}

// Require disjoint covers, a bijection from each cover to the columns, and
// account for every variable and row. In particular, equal capacities alone
// do not make two agents interchangeable.
bool Recognize(const CpModelProto& model, Matrix* a) {
  const int size = model.variables_size();
  const auto& obj = model.objective();
  if (size < 6 || size > (kMaxItems + 1) * kMaxColumns ||
      model.constraints_size() > size + kMaxItems + kMaxColumns ||
      !model.has_objective() || obj.vars_size() == 0 ||
      obj.integer_scaling_factor() != 0 || obj.integer_before_offset() != 0 ||
      obj.integer_after_offset() != 0) {
    return false;
  }
  std::vector<int64_t> cost(size);
  for (int i = 0; i < obj.vars_size(); ++i) {
    const int v = obj.vars(i);
    const int64_t c = obj.coeffs(i);
    if (c == 0) continue;
    if (v < 0 || c < -kMaxTerm || c > kMaxTerm || cost[v] != 0) {
      return false;
    }
    cost[v] = c;
  }
  std::vector<int> item(size, -1), column(size, -1);
  std::vector<const LinearConstraintProto*> limits, links;
  for (const auto& ct : model.constraints()) {
    if (ct.enforcement_literal_size() || (!ct.has_exactly_one() &&
                                          !ct.has_linear())) {
      return false;
    }
    const auto& row = ct.linear();
    if (ct.has_linear()) {
      if (row.domain_size() != 2) return false;
      if (row.domain(0) == std::numeric_limits<int64_t>::min()) {
        if (row.vars_size() == 2) {
          links.push_back(&row);
        } else {
          limits.push_back(&row);
        }
        continue;
      }
      if (row.domain(0) != 1 || row.domain(1) != 1) return false;
      for (const int64_t c : row.coeffs()) {
        if (c != 1) return false;
      }
    }
    const auto& vars = ct.has_exactly_one() ? ct.exactly_one().literals()
                                            : row.vars();
    if (a->n == 0) a->m = vars.size();
    if (a->m < 2 || a->m > kMaxColumns || a->m != vars.size() ||
        a->n >= kMaxItems) {
      return false;
    }
    for (const int v : vars) {
      if (!IsBoolean(model, v) || item[v] != -1) return false;
      item[v] = a->n;
    }
    ++a->n;
  }
  const int n = a->n;
  const int m = a->m;
  if (n < 3 || limits.size() != m) return false;
  const int extra = size - n * m;
  if (extra != 0 && extra != 1 && extra != m) return false;
  a->kind = extra == 0 ? kAssignment : extra == 1 ? kLoad : kBins;
  a->columns.resize(m);
  for (int j = 0; j < m; ++j) {
    Column& col = a->columns[j];
    const auto& row = *limits[j];
    if (row.vars_size() != n + (extra != 0)) return false;
    col.cell.assign(n, -1);
    col.weight.resize(n);
    col.cost.resize(n);
    for (int t = 0; t < row.vars_size(); ++t) {
      const int v = row.vars(t);
      const int64_t w = row.coeffs(t);
      if (v < 0 || w < -kMaxTerm || w > kMaxTerm) return false;
      const int i = item[v];
      if (i < 0) {
        if (!extra || col.control != -1 || w >= 0 || row.domain(1) != 0 ||
            cost[v] <= 0) {
          return false;
        }
        if (a->kind == kBins) {
          if (column[v] != -1 || !IsBoolean(model, v)) return false;
          column[v] = j;
          col.capacity = -w;
        } else if (w != -1 || model.variables(v).domain(0) < 0) {
          return false;
        }
        if (j == 0) a->unit = cost[v];
        if (cost[v] != a->unit) return false;
        col.control = v;
      } else {
        if (w <= 0 || column[v] != -1 || col.cell[i] != -1 ||
            (extra && cost[v] != 0)) {
          return false;
        }
        column[v] = j;
        col.cell[i] = v;
        col.weight[i] = w;
        col.cost[i] = cost[v];
      }
    }
    if (!extra) {
      col.capacity = row.domain(1);
      if (col.capacity <= 0 || col.capacity > kMaxTerm) return false;
    } else if (col.control == -1 || col.weight != a->columns[0].weight ||
               col.capacity != a->columns[0].capacity) {
      return false;
    }
  }
  // Positive integral weights already imply x[i,j] <= y[j], even if the
  // redundant links were supplied only for some cells.
  for (const auto* link : links) {
    if (a->kind != kBins || link->domain(1) != 0) return false;
    const int i = link->coeffs(0) == 1 ? 0 : 1;
    const int x = link->vars(i);
    if (x < 0 || item[x] < 0 || column[x] < 0 || link->coeffs(i) != 1 ||
        link->coeffs(1 - i) != -1 ||
        link->vars(1 - i) != a->columns[column[x]].control) {
      return false;
    }
  }
  return true;
}

int64_t Ceil(int64_t x, int64_t y) { return (x + y - 1) / y; }

// The transformed sum in any feasible bin is at most capacity. An item
// above C-t excludes every other item of weight >= t. An increase can occur
// only when an item first crosses C-t, so try just these thresholds.
int64_t RequiredBins(const std::vector<int64_t>& w, int64_t capacity) {
  int64_t lower = Ceil(std::accumulate(w.begin(), w.end(), int64_t{0}), capacity);
  for (const int64_t heavy : w) {
    const int64_t t = capacity - heavy + 1;
    if (t < 1 || t > capacity / 2) continue;
    int64_t total = 0;
    for (const int64_t v : w) {
      if (v >= t) total += v > capacity - t ? capacity : v;
    }
    lower = std::max(lower, Ceil(total, capacity));
  }
  for (int k = 1; k <= 16 && k <= w.size(); ++k) {
    int64_t count = 0;
    for (const int64_t v : w) count += (k + 1) * v > capacity;
    lower = std::max(lower, Ceil(count, k));
  }
  return lower;
}

struct Budget {
  TimeLimit* limit;
  double dt = 0;
  bool Charge(int64_t work) {
    dt += work * 1e-8;
    limit->AdvanceDeterministicTime(work * 1e-8);
    return !limit->LimitReached();
  }
};

int64_t LoadBound(std::vector<int64_t> weights, int m, int64_t lower,
                  Budget* budget) {
  const int n = weights.size();
  std::sort(weights.begin(), weights.end(), std::greater<int64_t>());
  for (int k = 1; k * m < n; ++k) {
    const auto end = weights.begin() + k * m + 1;
    lower = std::max(lower, std::accumulate(end - (k + 1), end, int64_t{0}));
  }
  int64_t upper = std::accumulate(weights.begin(), weights.end(), int64_t{0});
  while (lower < upper && budget->Charge(n * (n + 16))) {
    const int64_t mid = lower + (upper - lower) / 2;
    // A failed necessary condition excludes every capacity <= mid. Passing
    // it only narrows the probe interval, never certifies feasibility.
    if (RequiredBins(weights, mid) > m) {
      lower = mid + 1;
    } else {
      upper = mid;
    }
  }
  return lower;
}

// Rectangular unit-capacity case. Hungarian potentials also certify the
// bound: sum(u) - sum_j max(0, max_i(u[i] - cost[i,j])).
std::vector<int> Match(const Matrix& a, Budget* budget,
                       std::vector<int64_t>* prices) {
  const int n = a.n;
  const int m = a.m;
  std::vector<int64_t> u(n + 1), v(m + 1);
  std::vector<int> mate(m + 1), parent(m + 1);
  for (int i = 1; i <= n; ++i) {
    mate[0] = i;
    int j = 0;
    std::vector<bool> seen(m + 1);
    std::vector<int64_t> slack(m + 1, kInfinity);
    do {
      if (!budget->Charge(2 * m)) return {};
      seen[j] = true;
      const int row = mate[j];
      int next = -1;
      int64_t step = kInfinity;
      for (int c = 1; c <= m; ++c) {
        if (seen[c]) continue;
        const int64_t cost = a.columns[c - 1].cost[row - 1] - u[row] - v[c];
        if (cost < slack[c]) {
          slack[c] = cost;
          parent[c] = j;
        }
        if (slack[c] < step) {
          step = slack[c];
          next = c;
        }
      }
      for (int c = 0; c <= m; ++c) {
        if (seen[c]) {
          u[mate[c]] += step;
          v[c] -= step;
        } else {
          slack[c] -= step;
        }
      }
      j = next;
    } while (mate[j] != 0);
    while (j != 0) {
      mate[j] = mate[parent[j]];
      j = parent[j];
    }
  }
  std::vector<int> result(n, -1);
  for (int j = 1; j <= m; ++j) {
    if (mate[j] != 0) result[mate[j] - 1] = j - 1;
  }
  prices->assign(u.begin() + 1, u.end());
  return result;
}

// Maximize the positive reduced prices over one column. Descending capacity
// enforces 0/1 use. Store each layer's decisions for subgradient updates.
int64_t PriceColumn(const Column& col, const std::vector<int64_t>& price,
                    std::vector<int>* multiplicity) {
  const int width = static_cast<int>(col.capacity) + 1;
  std::vector<int64_t> dp(width);
  std::vector<bool> taken(width * price.size());
  for (int i = 0; i < price.size(); ++i) {
    const int64_t gain = price[i] - col.cost[i];
    if (gain <= 0) continue;
    const int w = col.weight[i];
    for (int c = width - 1; c >= w; --c) {
      if (dp[c] >= dp[c - w] + gain) continue;
      dp[c] = dp[c - w] + gain;
      taken[i * width + c] = true;
    }
  }
  int c = width - 1;
  for (int i = static_cast<int>(price.size()) - 1; i >= 0; --i) {
    if (!taken[i * width + c]) continue;
    ++(*multiplicity)[i];
    c -= col.weight[i];
  }
  return dp.back();
}

// For any prices p, sum(p) minus the sum of column knapsack maxima is a
// lower bound, since every job is assigned once. Only complete integer
// rounds can improve it. The price update need not converge.
int64_t PriceBound(const Matrix& a, bool match, int64_t basic, Budget* budget,
                   std::vector<int64_t>* best_price) {
  int64_t work = 0;
  int64_t spread = 1;
  for (const Column& col : a.columns) {
    work += a.n * (col.capacity + 1);
    for (int i = 0; i < a.n; ++i) {
      spread = std::max(spread, col.cost[i] - (*best_price)[i]);
    }
  }
  int64_t best = basic;
  auto price = *best_price;
  for (int t = 0; t < (match ? 1 : 32) && (t + 1) * work <= 1500000; ++t) {
    if (!budget->Charge(work)) break;
    std::vector<int> count(a.n);
    int64_t score = std::accumulate(price.begin(), price.end(), int64_t{0});
    for (const Column& col : a.columns) {
      if (budget->limit->LimitReached()) return best;
      score -= PriceColumn(col, price, &count);
    }
    if (score >= best) {
      best = score;
      *best_price = price;
    }
    const int64_t step = std::max<int64_t>(1, spread / (4 + t));
    for (int i = 0; i < a.n; ++i) price[i] += step * (1 - count[i]);
  }
  return best;
}

struct AssignmentSearch {
  const Matrix& a;
  const std::vector<int>& classes;
  const std::vector<int>& order;
  const std::vector<int64_t>& minimum;
  Budget* budget;
  int nodes = 0;
  int skipped = 0;
  std::vector<int64_t> space;
  std::vector<int> assigned;

  // Each unused column in a class is equivalent, so this enforces first
  // use in column order. Once used, two columns with equal remaining space
  // still have identical suffix problems. This second reduction would not
  // be valid as a global fixing on the original assignment variables.
  bool Visit(int depth, int64_t slack) {
    if (depth == a.n) return slack == 0;
    if (nodes >= 1024 || !budget->Charge(2 * a.m)) return false;
    ++nodes;
    const int i = order[depth];
    std::set<std::pair<int, int64_t>> seen;
    std::vector<std::tuple<int64_t, int64_t, int>> choices;
    for (int j = 0; j < a.m; ++j) {
      const Column& col = a.columns[j];
      if (col.weight[i] > space[j] || col.cost[i] - minimum[i] > slack) {
        continue;
      }
      if (!seen.emplace(classes[j], space[j]).second) {
        ++skipped;
        continue;
      }
      choices.emplace_back(col.cost[i], space[j] - col.weight[i], j);
    }
    std::sort(choices.begin(), choices.end());
    for (auto [cost, remaining, j] : choices) {
      assigned[i] = j;
      space[j] = remaining;
      if (Visit(depth + 1, slack - (cost - minimum[i]))) return true;
      space[j] += a.columns[j].weight[i];
      if (nodes >= 1024 || budget->limit->LimitReached()) return false;
    }
    return false;
  }
};

std::vector<int64_t> Capacities(const Matrix& a, int64_t target) {
  std::vector<int64_t> space;
  for (int j = 0; j < a.m; ++j) {
    const int64_t cap = a.kind == kLoad ? target : a.columns[j].capacity;
    space.push_back(a.kind == kBins && j >= target ? 0 : cap);
  }
  return space;
}

std::vector<int> Greedy(const Matrix& a, const std::vector<int>& order,
                        int64_t target, bool best_fit) {
  auto space = Capacities(a, target);
  std::vector<int> chosen(a.n, -1);
  for (const int i : order) {
    int best = -1;
    for (int j = 0; j < a.m; ++j) {
      if (a.columns[j].weight[i] > space[j]) continue;
      if (best < 0 ||
          (a.kind == kLoad && space[j] > space[best]) ||
          (a.kind == kBins && best_fit && space[j] < space[best]) ||
          (a.kind == kAssignment &&
           a.columns[j].cost[i] < a.columns[best].cost[i])) {
        best = j;
      }
    }
    if (best < 0) return {};
    chosen[i] = best;
    space[best] -= a.columns[best].weight[i];
  }
  return chosen;
}

}  // namespace

PackingCertificate ProbePackingAssignment(const CpModelProto& model,
                                           PresolveContext* context) {
  PackingCertificate result;
  const auto& p = context->params();
  const bool bounds = p.use_packing_bounds();
  const bool symmetry = p.use_packing_symmetry() && p.symmetry_level() > 0;
  Budget budget{context->time_limit()};
  if ((!bounds && !symmetry) || budget.limit->LimitReached()) return result;
  const double start = budget.limit->GetElapsedTime();
  Matrix a;
  if (!Recognize(model, &a)) return result;
  const int n = a.n;
  const int m = a.m;
  const auto& first = a.columns.front();
  std::vector<int> classes(m), group_size(m);
  int groups = 0;
  for (int j = 0; j < m; ++j) {
    classes[j] = j;
    const Column& col = a.columns[j];
    for (int h = 0; h < j; ++h) {
      const Column& other = a.columns[h];
      if (col.capacity == other.capacity && col.weight == other.weight &&
          col.cost == other.cost) {
        classes[j] = classes[h];
        break;
      }
    }
    if (++group_size[classes[j]] == 2) ++groups;
  }
  const bool canonical = symmetry && groups > 0;
  if (!canonical && !bounds) return result;
  const int64_t total = std::accumulate(first.weight.begin(), first.weight.end(),
                                        int64_t{0});
  std::vector<int64_t> minimum(n, 0);
  int64_t basic = 0;
  if (a.kind == kBins) {
    basic = Ceil(total, first.capacity);
  } else if (a.kind == kLoad) {
    basic = std::max(Ceil(total, m),
                     *std::max_element(first.weight.begin(), first.weight.end()));
  } else {
    minimum = first.cost;
    for (const Column& col : a.columns) {
      for (int i = 0; i < n; ++i) minimum[i] = std::min(minimum[i], col.cost[i]);
    }
    basic = std::accumulate(minimum.begin(), minimum.end(), int64_t{0});
  }
  int64_t target = basic;
  bool match = false;
  std::vector<int64_t> prices;
  std::vector<int> chosen;
  budget.Charge(4 * n * m + model.constraints_size());
  if (bounds && !budget.limit->LimitReached()) {
    if (a.kind == kBins) {
      target = RequiredBins(first.weight, first.capacity);
      budget.Charge(n * (n + 16));
    } else if (a.kind == kLoad) {
      target = LoadBound(first.weight, m, basic, &budget);
    } else {
      prices = minimum;
      if (n <= m && std::all_of(a.columns.begin(), a.columns.end(),
                                [](const Column& c) {
          return c.capacity == 1 &&
                 std::all_of(c.weight.begin(), c.weight.end(),
                             [](int64_t w) { return w == 1; });
        })) {
        chosen = Match(a, &budget, &prices);
        match = !chosen.empty();
      }
      target = PriceBound(a, match, basic, &budget, &prices);
    }
  }
  // Do not emit a partial price vector or a partially tested load bound.
  if (budget.limit->LimitReached()) return result;
  if (bounds) result.inner_bound = target * a.unit;
  std::vector<int> order(n);
  std::iota(order.begin(), order.end(), 0);
  std::stable_sort(order.begin(), order.end(), [&](int i, int h) {
    return first.weight[i] > first.weight[h];
  });
  auto verify = [&](const std::vector<int>& x) {
    if (x.empty() || budget.limit->LimitReached()) return false;
    std::vector<int64_t> values(model.variables_size(), 0);
    if (a.kind == kLoad) values[first.control] = target;
    for (int i = 0; i < n; ++i) {
      const Column& col = a.columns[x[i]];
      values[col.cell[i]] = 1;
      if (a.kind == kBins) values[col.control] = 1;
    }
    if (ComputeInnerObjective(model.objective(), values) != target * a.unit) {
      return false;
    }
    const bool valid = SolutionIsFeasible(model, values) &&
                       SolutionCanBeOptimal(model, values);
    if (!budget.Charge(model.constraints_size() + values.size()) || !valid) {
      return false;
    }
    result.optimal_solution = std::move(values);
    return true;
  };
  if (bounds && budget.Charge(n * m)) {
    if (chosen.empty()) chosen = Greedy(a, order, target, false);
    if (!verify(chosen) && a.kind == kBins && budget.Charge(n * m)) {
      verify(Greedy(a, order, target, true));
    }
  }
  AssignmentSearch search{a, classes, order, minimum, &budget, 0, 0,
                          Capacities(a, target), std::vector<int>(n, -1)};
  if (canonical && result.optimal_solution.empty() &&
      !budget.limit->LimitReached()) {
    if (search.Visit(0, a.kind == kAssignment ? target - basic : 0)) {
      verify(search.assigned);
    }
  }
  SOLVER_LOG(context->logger(), "[PackingAssignment] kind=", static_cast<int>(a.kind),
             " groups=", groups, " sym=", canonical, " bounds=", bounds,
             " basic=", basic, " target=", target, " match=", match,
             " nodes=", search.nodes, " skipped=", search.skipped,
             " early=", !result.optimal_solution.empty(),
             " time=", budget.limit->GetElapsedTime() - start,
             " dtime=", budget.dt, " prices=", absl::StrJoin(prices, ","));
  return result;
}

}  // namespace operations_research::sat
