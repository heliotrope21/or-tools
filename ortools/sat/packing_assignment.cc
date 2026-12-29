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
  int slack = -1;
  std::vector<bool> forbidden;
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
bool Recognize(const CpModelProto& model, Matrix* a, int num_slacks = 0) {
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
  const int extra = size - n * m - num_slacks;
  if (extra != 0 && extra != 1 && extra != m) return false;
  a->kind = extra == 0 ? kAssignment : extra == 1 ? kLoad : kBins;
  a->columns.resize(m);
  for (int j = 0; j < m; ++j) {
    Column& col = a->columns[j];
    const auto& row = *limits[j];
    if (row.vars_size() != n + (extra != 0)) return false;
    col.cell.assign(n, -1);
    col.forbidden.resize(n);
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

// Normalize a private relaxation. Dropping a side constraint is safe for a
// lower bound. Any candidate must still satisfy the complete original model.
bool RecognizeExtended(const CpModelProto& model, Matrix* a) {
  const int size = model.variables_size();
  if (size < 6 || size > (kMaxItems + 1) * kMaxColumns ||
      model.constraints_size() > 2 * size + kMaxItems + kMaxColumns ||
      !model.has_objective()) return false;
  std::vector<int> degree(size);
  std::vector<bool> paid(size), forbidden(size);
  for (const int v : model.objective().vars()) {
    if (v < 0) return false;
    paid[v] = true;
  }
  int64_t terms = 0;
  for (const auto& ct : model.constraints()) {
    if (ct.enforcement_literal_size() ||
        (!ct.has_linear() && !ct.has_exactly_one())) return false;
    const auto& vars = ct.has_linear() ? ct.linear().vars()
                                      : ct.exactly_one().literals();
    if ((terms += vars.size()) > 150000) return false;
    for (const int v : vars) {
      if (v < 0) return false;
      ++degree[v];
    }
  }

  CpModelProto core;
  *core.mutable_variables() = model.variables();
  *core.mutable_objective() = model.objective();
  std::vector<int> slack;
  int num_slacks = 0;
  const int64_t low = std::numeric_limits<int64_t>::min();
  for (const auto& ct : model.constraints()) {
    if (ct.has_exactly_one()) {
      *core.add_constraints() = ct;
      continue;
    }
    auto row = ct.linear();
    if (row.domain_size() != 2 || row.vars_size() == 0) return false;
    if ((row.domain(1) == kInfinity && row.domain(0) != low) ||
        (row.domain(0) == -1 && row.domain(1) == -1)) {
      const bool equality = row.domain(1) == -1;
      row.set_domain(1, -row.domain(0));
      row.set_domain(0, equality ? 1 : low);
      for (int64_t& c : *row.mutable_coeffs()) {
        if (c == low) return false;
        c = -c;
      }
    }
    if (row.domain(0) == low && row.domain(1) == 0) {
      if (row.vars_size() == 1 && row.coeffs(0) == 1 &&
          IsBoolean(model, row.vars(0))) {
        forbidden[row.vars(0)] = true;
        continue;
      }
      // A prefix of open bins can be imposed in either direction.
      if (row.vars_size() == 2 && paid[row.vars(0)] && paid[row.vars(1)] &&
          ((row.coeffs(0) == 1 && row.coeffs(1) == -1) ||
           (row.coeffs(0) == -1 && row.coeffs(1) == 1))) {
        continue;
      }
    }
    int unused = -1;
    if (row.domain(0) == row.domain(1)) {
      for (int t = 0; t < row.vars_size(); ++t) {
        const int v = row.vars(t);
        if (degree[v] != 1 || paid[v] || row.coeffs(t) != 1 ||
            model.variables(v).domain(0) != 0) continue;
        unused = v;
        ++num_slacks;
        row.mutable_vars()->SwapElements(t, row.vars_size() - 1);
        row.mutable_coeffs()->SwapElements(t, row.coeffs_size() - 1);
        row.mutable_vars()->RemoveLast();
        row.mutable_coeffs()->RemoveLast();
        row.set_domain(0, low);
        break;
      }
    }
    if (row.domain(0) == low && row.vars_size() != 2) slack.push_back(unused);
    *core.add_constraints()->mutable_linear() = std::move(row);
  }
  if (!Recognize(core, a, num_slacks) || slack.size() != a->m) return false;
  for (int j = 0; j < a->m; ++j) {
    Column& col = a->columns[j];
    col.slack = slack[j];
    for (int i = 0; i < a->n; ++i) {
      const int v = col.cell[i];
      col.forbidden[i] = forbidden[v];
      forbidden[v] = false;
    }
  }
  // Only assignment cells can be forbidden, never the bin activation.
  return std::find(forbidden.begin(), forbidden.end(), true) == forbidden.end();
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

// A Boolean variable can stand for several tied assignment cells. When it
// is true, each covered job must contribute its weight to some bin. Matching
// the two multisets per variable establishes this without recovering cell
// indices. Forgetting the ties is a relaxation, suitable only for bounds.
int64_t AliasedBinBound(const CpModelProto& model,
                        const std::vector<int>& controls, int64_t* basic,
                        std::vector<int64_t>* weights, int64_t* capacity) {
  const int size = model.variables_size();
  const int m = controls.size();
  const int n = model.constraints_size() - m;
  if (size > 50000 || m < 2 || m > 200 || n < 3 || n > 200) return 0;
  std::vector<bool> control(size, false), used(size, false);
  for (const int v : controls) {
    if (v < 0 || v >= size || control[v] || !IsBoolean(model, v)) return 0;
    control[v] = true;
  }

  std::vector<int> last(size, -1), owner(size, -1);
  std::vector<std::pair<int, int64_t>> cells, loads;
  int64_t terms = 0;
  int jobs = 0;
  int64_t cap = 0;
  bool aliased = false;
  for (int r = 0; r < model.constraints_size(); ++r) {
    const auto& ct = model.constraints(r);
    if (ct.enforcement_literal_size() != 0) return 0;
    const bool one = ct.has_exactly_one();
    const auto& row = ct.linear();
    if (!one && (!ct.has_linear() || row.domain_size() != 2)) return 0;
    const auto& vars = one ? ct.exactly_one().literals() : row.vars();
    terms += vars.size();
    if (vars.empty() || terms > 150000) return 0;
    const bool job = one || (row.domain(0) == row.domain(1) &&
                             (row.domain(0) == 1 || row.domain(0) == -1));
    if (job && (jobs >= n || vars.size() != m)) return 0;
    if (!job && row.domain(0) != 0 && row.domain(1) != 0) return 0;
    const bool forward = one || (job ? row.domain(0) == 1 : row.domain(1) == 0);
    const int sign = forward ? 1 : -1;
    bool has_control = false;
    for (int t = 0; t < vars.size(); ++t) {
      const int v = vars[t];
      if (v < 0 || v >= size || last[v] == r || !IsBoolean(model, v)) return 0;
      last[v] = r;
      const int64_t c = one ? 1 : row.coeffs(t);
      if (c < -kMaxTerm || c > kMaxTerm || c == 0) return 0;
      const int64_t w = sign * c;
      if (job) {
        if (control[v] || w != 1) return 0;
        aliased |= owner[v] != -1;
        owner[v] = owner[v] == -1 ? jobs : -2;
        cells.emplace_back(v, jobs);
      } else if (control[v]) {
        if (w >= 0 || has_control || used[v] || (cap && cap != -w)) return 0;
        cap = -w;
        has_control = true;
        used[v] = true;
      } else {
        if (w <= 0) return 0;
        loads.emplace_back(v, w);
      }
    }
    if (!job && !has_control) return 0;
    jobs += job;
  }
  if (!aliased || jobs != n || cells.size() != loads.size()) return 0;

  // Infer weights from cells that belong to only one job. Ambiguous jobs
  // without any such observation are deliberately left unsupported.
  std::vector<int64_t> inferred(n);
  for (const auto& [v, w] : loads) {
    if (owner[v] >= 0) inferred[owner[v]] = w;
  }
  for (auto& cell : cells) cell.second = inferred[cell.second];
  std::sort(cells.begin(), cells.end());
  std::sort(loads.begin(), loads.end());
  if (cells != loads) return 0;
  *capacity = cap;
  *weights = std::move(inferred);
  *basic = Ceil(std::accumulate(weights->begin(), weights->end(), int64_t{0}),
                cap);
  return RequiredBins(*weights, cap);
}

// One Boolean choice per job. A choice can consume several resources at
// once. Nonnegative prices q certify sum_i min_x q.w[x] <= z * sum(q).
// Return the best certificate in resource row order, before objective scaling.
int64_t ResourceBound(const CpModelProto& model, int z, Budget* budget,
                      int64_t* basic, std::vector<int64_t>* price) {
  constexpr int kMaxResources = 256;
  constexpr int kMaxTerms = 200000;
  const int n = model.variables_size();
  if (z < 0 || z >= n || n > 20000 ||
      model.constraints_size() > kMaxItems + kMaxResources) {
    return 0;
  }
  std::vector<std::vector<int>> jobs;
  std::vector<bool> covered(n);
  std::vector<std::vector<std::pair<int, int64_t>>> usage(n);
  std::vector<int64_t> peak(n);
  int resources = 0;
  int terms = 0;
  for (const auto& ct : model.constraints()) {
    if (ct.enforcement_literal_size() != 0 ||
        (!ct.has_linear() && !ct.has_exactly_one())) {
      return 0;
    }
    const auto& row = ct.linear();
    const auto& vars = ct.has_exactly_one() ? ct.exactly_one().literals()
                                            : row.vars();
    if (vars.empty() || vars.size() > kMaxTerms - terms) return 0;
    terms += vars.size();
    if (ct.has_linear() && row.domain_size() != 2) return 0;
    if (ct.has_exactly_one() || row.domain(0) == row.domain(1)) {
      if (jobs.size() >= kMaxItems) return 0;
      if (ct.has_linear()) {
        const int64_t rhs = row.domain(0);
        if (rhs != 1 && rhs != -1) return 0;
        for (const int64_t coeff : row.coeffs()) {
          if (coeff != rhs) return 0;
        }
      }
      for (const int v : vars) {
        if (v == z || !IsBoolean(model, v) || covered[v]) return 0;
        covered[v] = true;
      }
      jobs.emplace_back(vars.begin(), vars.end());
      continue;
    }
    if (resources >= kMaxResources || vars.size() < 2) return 0;
    const int sign = row.domain(1) == 0 ? 1 : -1;
    if (sign == -1 && row.domain(0) != 0) return 0;
    bool found_z = false;
    for (int i = 0; i < vars.size(); ++i) {
      const int v = vars[i];
      const int64_t c = row.coeffs(i);
      if (v == z) {
        if (found_z || c != -sign) return 0;
        found_z = true;
        continue;
      }
      if (v < 0 || c < -kMaxTerm || c > kMaxTerm || sign * c <= 0 ||
          (!usage[v].empty() && usage[v].back().first == resources)) {
        return 0;
      }
      usage[v].emplace_back(resources, sign * c);
      peak[v] = std::max(peak[v], sign * c);
    }
    if (!found_z) return 0;
    ++resources;
  }
  if (jobs.empty() || resources == 0) return 0;
  for (int v = 0; v < n; ++v) {
    if (v != z && (!covered[v] || usage[v].empty())) return 0;
  }
  int64_t largest = 0;
  for (const auto& job : jobs) {
    int64_t smallest = kInfinity;
    for (const int v : job) smallest = std::min(smallest, peak[v]);
    largest = std::max(largest, smallest);
  }
  // The cheapest choice supplies an integer subgradient. Break ties by
  // smallest increase in squared load, without changing the priced minimum.
  // At most 200 jobs contribute 1e6 per resource. Even after weighting by
  // prices <= 1e6 and adding 256 resource costs the sum fits in int64.
  std::vector<int64_t> q(resources, 1024);
  int64_t best = 0;
  int work = terms + n;
  if (!budget->Charge(work)) return 0;
  for (int t = 0; t < 64; ++t) {
    const int round = 2 * terms + resources;
    if ((work += round) > 1500000 || !budget->Charge(round)) break;
    std::vector<int64_t> load(resources);
    int64_t total = 0;
    for (const auto& job : jobs) {
      int choice = -1;
      int64_t cheapest = kInfinity;
      int64_t tie = kInfinity;
      for (const int v : job) {
        int64_t cost = 0;
        int64_t increase = 0;
        for (const auto& [r, w] : usage[v]) {
          cost += q[r] * w;
          increase += (2 * load[r] + w) * w;
        }
        if (cost < cheapest || (cost == cheapest && increase < tie)) {
          choice = v;
          cheapest = cost;
          tie = increase;
        }
      }
      total += cheapest;
      for (const auto& [r, w] : usage[choice]) load[r] += w;
    }
    const int64_t mass = std::accumulate(q.begin(), q.end(), int64_t{0});
    if (mass == 0) break;
    const int64_t bound = std::max(largest, Ceil(total, mass));
    if (bound > best) {
      best = bound;
      *basic = largest;
      *price = q;
    }
    const int64_t high = *std::max_element(load.begin(), load.end());
    if (high <= best) break;
    const int64_t mean = total / mass;
    const int64_t step = 4096 / (t + 2);
    for (int r = 0; r < resources; ++r) {
      const int64_t change = step * (load[r] - mean) / (high - mean);
      q[r] = std::clamp<int64_t>(q[r] + change, 0, 1000000);
    }
  }
  return best;
}

PackingCertificate RelaxedBound(const CpModelProto& model,
                                PresolveContext* context, Budget* budget,
                                double start) {
  const bool fp = model.has_floating_point_objective();
  const auto& raw = model.floating_point_objective();
  const auto& obj = model.objective();
  const auto& vars = fp ? raw.vars() : obj.vars();
  if (vars.empty() || vars.size() > 200 || model.variables_size() > 50000 ||
      model.constraints_size() > 456 || (fp && raw.maximize()) ||
      obj.integer_scaling_factor() != 0 || obj.integer_before_offset() != 0 ||
      obj.integer_after_offset() != 0) return {};
  const int64_t unit = fp ? 1 : obj.coeffs(0);
  if (unit <= 0 || unit > kMaxTerm) return {};
  for (int i = 0; i < vars.size(); ++i) {
    if (vars[i] < 0 || (fp ? raw.coeffs(i) != 1 : obj.coeffs(i) != unit)) {
      return {};
    }
  }
  int64_t basic = 0;
  int64_t cap = 0;
  std::vector<int64_t> data;
  const bool profile = vars.size() == 1;
  const int64_t bound = profile
      ? ResourceBound(model, vars[0], budget, &basic, &data)
      : AliasedBinBound(model, {vars.begin(), vars.end()}, &basic, &data, &cap);
  if (!bound || budget->limit->LimitReached()) return {};
  if (!profile && !budget->Charge(10 * model.variables_size() +
                                   data.size() * (data.size() + 16))) return {};
  SOLVER_LOG(context->logger(), "[PackingExtra] norm=1 tries=0 moves=0 "
             "repaired=0 rounds=0 slots=0 skip=0 cap=", cap);
  SOLVER_LOG(context->logger(), "[PackingAssignment] kind=", profile ? 4 : 5,
             " groups=0 sym=0 bounds=1 basic=", basic, " target=", bound,
             " match=0 nodes=0 skipped=0 early=0 time=",
             budget->limit->GetElapsedTime() - start,
             " dtime=", budget->dt, " prices=", absl::StrJoin(data, ","));
  return PackingCertificate{unit * bound, {}};
}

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

// Hungarian search over capacity slots. Retain finite slacks discovered
// through earlier rows even if the current row cannot use that slot.
std::vector<int> Match(const Matrix& a, const std::vector<int>& slots,
                       Budget* budget,
                       std::vector<int64_t>* prices) {
  const int n = a.n;
  const int m = slots.size();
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
        const Column& col = a.columns[slots[c - 1]];
        if (!col.forbidden[row - 1]) {
          const int64_t cost = col.cost[row - 1] - u[row] - v[c];
          if (cost < slack[c]) {
            slack[c] = cost;
            parent[c] = j;
          }
        }
        if (slack[c] < step) {
          step = slack[c];
          next = c;
        }
      }
      if (next == -1) return {};
      for (int c = 0; c <= m; ++c) {
        if (seen[c]) {
          u[mate[c]] += step;
          v[c] -= step;
        } else if (slack[c] != kInfinity) {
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
    if (mate[j] != 0) result[mate[j] - 1] = slots[j - 1];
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
    if (col.forbidden[i]) continue;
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
int64_t PriceBound(const Matrix& a, int max_rounds, int64_t basic,
                   Budget* budget, std::vector<int64_t>* best_price,
                   int* rounds) {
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
  for (int t = 0; t < max_rounds && (t + 1) * work <= 1500000; ++t) {
    if (!budget->Charge(work)) break;
    std::vector<int> count(a.n);
    int64_t score = std::accumulate(price.begin(), price.end(), int64_t{0});
    for (const Column& col : a.columns) {
      if (budget->limit->LimitReached()) return best;
      score -= PriceColumn(col, price, &count);
    }
    ++*rounds;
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
      if (col.forbidden[i] || col.weight[i] > space[j] ||
          col.cost[i] - minimum[i] > slack) {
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
      if (a.columns[j].forbidden[i] || a.columns[j].weight[i] > space[j]) {
        continue;
      }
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

// Work on complete trial assignments, allowing temporary overloads. Nothing
// from an unsuccessful trial is a constraint or a bound on the real model.
std::vector<int> RepairPacking(const Matrix& a, const std::vector<int>& order,
                               int64_t target, Budget* budget, int* attempts,
                               int* moves) {
  if ((a.kind != kBins && a.kind != kLoad) || target <= 0 ||
      (a.kind == kBins && target > a.m)) {
    return {};
  }
  const int m = a.kind == kBins ? static_cast<int>(target) : a.m;
  const int64_t cap = a.kind == kBins ? a.columns[0].capacity : target;
  const auto& w = a.columns[0].weight;
  if (w[order.front()] > cap ||
      std::accumulate(w.begin(), w.end(), int64_t{0}) > m * cap) {
    return {};
  }
  int work = 300000;
  auto spend = [&](int units) {
    work -= units;
    return work >= 0 && budget->Charge(units);
  };
  for (int seed = 0; seed < 4; ++seed) {
    const bool triples = seed >= 2;
    if (!spend(a.n * m * (triples ? 4 : 1))) break;
    ++*attempts;
    std::vector<int> dst(a.n, -1);
    std::vector<int64_t> space(m, cap);
    auto put = [&](int i, int j) {
      if (dst[i] >= 0) space[dst[i]] += w[i];
      dst[i] = j;
      space[j] -= w[i];
    };
    // Try filling bins around the heaviest or lightest remaining item. Two
    // pointers find the best fitting pair in the sorted list in linear time.
    if (triples) {
      std::vector<int> left;
      for (int j = 0; j < m; ++j) {
        left.clear();
        for (const int i : order) {
          if (dst[i] < 0) left.push_back(i);
        }
        if (left.empty()) break;
        int lo = 0;
        int hi = static_cast<int>(left.size()) - 1;
        put(seed == 2 ? left[lo++] : left[hi--], j);
        int first = -1;
        int second = -1;
        int64_t best = 0;
        while (lo <= hi) {
          const int x = left[lo];
          const int y = left[hi];
          if (w[x] <= space[j] && w[x] > best) {
            best = w[x];
            first = x;
            second = -1;
          }
          if (lo == hi) break;
          const int64_t sum = w[x] + w[y];
          if (sum > space[j]) {
            ++lo;
          } else {
            if (sum > best) {
              best = sum;
              first = x;
              second = y;
            }
            --hi;
          }
        }
        if (first >= 0) put(first, j);
        if (second >= 0) put(second, j);
      }
    }
    // Seed zero uses best fit, falling back to the least loaded bin when
    // none fits. Other trials balance all remaining jobs by descending size.
    for (const int i : order) {
      if (dst[i] >= 0) continue;
      int best = 0;
      int fit = -1;
      for (int j = 0; j < m; ++j) {
        if (space[j] > space[best]) best = j;
        if (space[j] >= w[i] && (fit < 0 || space[j] < space[fit])) fit = j;
      }
      put(i, seed == 0 && fit >= 0 ? fit : best);
    }
    for (int step = 0; step <= 48; ++step) {
      const int p = std::min_element(space.begin(), space.end()) - space.begin();
      if (space[p] >= 0) return dst;
      if (step == 48 || !spend(a.n + m)) break;
      std::vector<int> source;
      for (const int i : order) {
        if (dst[i] == p) source.push_back(i);
      }
      // Move one or two items out of p, optionally taking one back. Accept
      // only a strict decrease in the sum of positive overloads. Among equal
      // decreases prefer to eliminate the source overload completely.
      const int count = source.size();
      const int pairs = count <= 12 ? count * (count - 1) / 2 : 0;
      if (!spend((count + pairs) * (m + a.n))) break;
      int64_t gain = 0;
      int64_t excess = -space[p];
      int x = -1, y = -1, back = -1, dest = -1;
      for (int h = 0; h < count; ++h) {
        for (int k = h; k < (pairs ? count : h + 1); ++k) {
          const int64_t out = w[source[h]] + (h == k ? 0 : w[source[k]]);
          for (int t = 0; t < m + a.n; ++t) {
            const int r = t < m ? -1 : order[t - m];
            const int q = r < 0 ? t : dst[r];
            if (space[q] <= 0) continue;
            const int64_t delta = out - (r < 0 ? 0 : w[r]);
            const int64_t remaining = std::max<int64_t>(0, -space[p] - delta);
            const int64_t improvement =
                -space[p] - remaining - std::max<int64_t>(0, delta - space[q]);
            if (improvement <= 0 || improvement < gain ||
                (improvement == gain && remaining >= excess)) {
              continue;
            }
            gain = improvement;
            excess = remaining;
            x = source[h];
            y = h == k ? -1 : source[k];
            back = r;
            dest = q;
          }
        }
      }
      if (x < 0) break;
      put(x, dest);
      if (y >= 0) put(y, dest);
      if (back >= 0) put(back, p);
      ++*moves;
    }
  }
  return {};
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
  const bool extended = p.use_packing_extended_recognition();
  bool normalized = false;
  if (!Recognize(model, &a)) {
    if (!extended) return result;
    a = Matrix();
    if (!RecognizeExtended(model, &a)) {
      if (bounds) return RelaxedBound(model, context, &budget, start);
      return result;
    }
    normalized = true;
  }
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
          col.cost == other.cost && col.forbidden == other.forbidden) {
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
    minimum.assign(n, kInfinity);
    for (const Column& col : a.columns) {
      for (int i = 0; i < n; ++i) {
        if (!col.forbidden[i]) minimum[i] = std::min(minimum[i], col.cost[i]);
      }
    }
    if (std::find(minimum.begin(), minimum.end(), kInfinity) != minimum.end()) {
      return result;
    }
    basic = std::accumulate(minimum.begin(), minimum.end(), int64_t{0});
  }
  int64_t target = basic;
  bool match = false;
  int slots = 0;
  int rounds = 0;
  bool cheap = false;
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
      const bool adaptive = p.use_adaptive_assignment_bounds();
      // Uniform consumption per agent gives an exact number of slots.
      // Limit expansion even for very large capacities.
      std::vector<int> owner;
      for (int j = 0; j < m; ++j) {
        const Column& col = a.columns[j];
        const int64_t w = col.weight.front();
        const int count = std::min<int64_t>(n, col.capacity / w);
        if ((!adaptive && (col.capacity != 1 || w != 1)) ||
            !std::all_of(col.weight.begin(), col.weight.end(),
                         [w](int64_t v) { return v == w; }) ||
            owner.size() + count > 256) {
          owner.clear();
          break;
        }
        owner.insert(owner.end(), count, j);
      }
      if (owner.size() >= n) {
        slots = owner.size();
        chosen = Match(a, owner, &budget, &prices);
        match = !chosen.empty();
      }
      if (adaptive && match) {
        // Bound each column's discount by the best k positive gains.
        int64_t score = std::accumulate(prices.begin(), prices.end(), int64_t{0});
        budget.Charge(10 * n * m);
        for (const Column& col : a.columns) {
          std::vector<int64_t> gain;
          for (int i = 0; i < n; ++i) {
            if (!col.forbidden[i] && prices[i] > col.cost[i]) {
              gain.push_back(prices[i] - col.cost[i]);
            }
          }
          std::sort(gain.begin(), gain.end(), std::greater<int64_t>());
          const int k = std::min<int64_t>(gain.size(), col.capacity / col.weight[0]);
          score -= std::accumulate(gain.begin(), gain.begin() + k, int64_t{0});
        }
        target = std::max(basic, score);
      } else {
        int limit = match ? 1 : 32;
        if (adaptive) {
          std::vector<int64_t> load(m);
          for (int i = 0; i < n; ++i) {
            for (int j = 0; j < m; ++j) {
              if (!a.columns[j].forbidden[i] &&
                  a.columns[j].cost[i] == minimum[i]) {
                load[j] += a.columns[j].weight[i];
                break;
              }
            }
          }
          int overloaded = 0;
          for (int j = 0; j < m; ++j) {
            overloaded += load[j] > a.columns[j].capacity;
          }
          // Row minima are simultaneously attainable without contention.
          // In other cases spend more rounds on broader bottlenecks.
          cheap = overloaded == 0;
          limit = cheap ? 0 : std::min(32, 4 + 4 * overloaded);
          budget.Charge(n * m);
        }
        target = PriceBound(a, limit, basic, &budget, &prices, &rounds);
      }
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
      if (col.slack >= 0) values[col.slack] -= col.weight[i];
    }
    for (const Column& col : a.columns) {
      if (col.slack < 0) continue;
      if (a.kind == kLoad) {
        values[col.slack] += target;
      } else if (a.kind == kAssignment || values[col.control]) {
        values[col.slack] += col.capacity;
      }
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
  int tries = 0;
  int moves = 0;
  bool repaired = false;
  if (bounds && p.use_packing_repair() && result.optimal_solution.empty() &&
      !budget.limit->LimitReached()) {
    repaired = verify(RepairPacking(a, order, target, &budget, &tries, &moves));
  }
  SOLVER_LOG(context->logger(), "[PackingExtra] norm=", normalized,
             " tries=", tries, " moves=", moves, " repaired=", repaired,
             " rounds=", rounds, " slots=", slots, " skip=", cheap, " cap=0");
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
