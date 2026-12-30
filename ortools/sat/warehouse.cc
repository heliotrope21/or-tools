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
#include <map>
#include <numeric>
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

constexpr int64_t kForbidden = std::numeric_limits<int64_t>::max();
constexpr int64_t kMaxCost = 100000000;
constexpr int kMaxJobs = 6000;
constexpr int kMaxSites = 200;

struct Budget {
  TimeLimit* limit;
  double dt = 0;
  int64_t remaining = 30000000;
  bool Charge(int64_t units) {
    if (units > remaining) return false;
    remaining -= units;
    dt += units * 1e-8;
    limit->AdvanceDeterministicTime(units * 1e-8);
    return !limit->LimitReached();
  }
};

struct Facility {
  int total = -1;
  int64_t scale = 1;
  int first = 0;
  std::vector<int> index;
  std::vector<int> target;
  std::vector<std::vector<int64_t>> costs;
  std::vector<int> count;
  std::vector<int> cap;
  std::vector<int> open;
  std::vector<int64_t> fee;
  std::vector<std::vector<int>> literal;
};

bool UnitVar(const LinearExpressionProto& expr) {
  return expr.vars_size() == 1 && expr.vars(0) >= 0 && expr.coeffs(0) == 1;
}

bool Boolean(const CpModelProto& model, int v) {
  if (v < 0) return false;
  const auto& d = model.variables(v).domain();
  return d.size() == 2 && d[0] == 0 && d[1] == 1;
}

bool Equality(const LinearConstraintProto& row, int64_t value) {
  return row.domain_size() == 2 && row.domain(0) == value &&
         row.domain(1) == value;
}

// Recognize the *constraints*, without relying on names or FZN annotations.
// The one-way channels lit(i,j) => x[i]=j prove at most one selection per
// job. Summing the exact count equations and sum(count)=n proves at least
// one per job. This also works if the reverse channels are absent.
bool Recognize(const CpModelProto& model, Budget* budget, Facility* a) {
  const auto& obj = model.objective();
  const int size = model.variables_size();
  if (size > 1200000 || model.constraints_size() > 4000000 ||
      obj.vars_size() != 1 || obj.vars(0) < 0 || obj.coeffs(0) <= 0 ||
      obj.coeffs(0) > 10000 || obj.integer_before_offset() != 0 ||
      obj.integer_after_offset() != 0 || obj.integer_scaling_factor() != 0) {
    return false;
  }
  a->total = obj.vars(0);
  a->scale = obj.coeffs(0);
  int m = 0;
  for (const auto& ct : model.constraints()) {
    if (!ct.has_element() || ct.enforcement_literal_size()) continue;
    const auto& e = ct.element();
    if (m == 0) m = e.exprs_size();
    if (m < 3 || m > kMaxSites || e.exprs_size() != m ||
        !UnitVar(e.linear_index()) || !UnitVar(e.linear_target()) ||
        e.linear_target().offset() != 0 || e.linear_index().offset() < -1 ||
        e.linear_index().offset() > 0 || a->index.size() >= kMaxJobs) {
      return false;
    }
    const int first = -e.linear_index().offset();
    if (!a->index.empty() && first != a->first) return false;
    a->first = first;
    a->index.push_back(e.linear_index().vars(0));
    a->target.push_back(e.linear_target().vars(0));
    auto& cost = a->costs.emplace_back();
    cost.reserve(m);
    for (const auto& expr : e.exprs()) {
      if (expr.vars_size() || expr.offset() < -kMaxCost ||
          expr.offset() > kMaxCost) return false;
      cost.push_back(expr.offset());
    }
  }
  const int n = a->index.size();
  if (n < 2 || size < n * m + 2 * n + m + 1 ||
      model.constraints_size() < n * m + n + m + 2 ||
      !budget->Charge(size + model.constraints_size() + n * m)) {
    return false;
  }

  std::vector<int> job(size, -1), target(size, -1), channel(size, -1);
  std::vector<bool> used(size);
  used[a->total] = true;
  for (int i = 0; i < n; ++i) {
    const int x = a->index[i];
    const int t = a->target[i];
    if (used[x] || used[t] || x == t) return false;
    used[x] = used[t] = true;
    job[x] = target[t] = i;
  }
  const LinearConstraintProto* objective = nullptr;
  std::vector<const LinearConstraintProto*> counts, covers, links;
  for (const auto& ct : model.constraints()) {
    if (!ct.has_linear()) continue;
    const auto& r = ct.linear();
    if (ct.enforcement_literal_size()) {
      if (ct.enforcement_literal_size() != 1 || r.vars_size() != 1 ||
          r.vars(0) < 0 || r.coeffs(0) != 1 || r.domain_size() != 2 ||
          r.domain(0) != r.domain(1)) continue;
      const int i = job[r.vars(0)];
      const int lit = ct.enforcement_literal(0);
      if (i < 0 || lit < 0 || r.domain(0) < a->first ||
          r.domain(0) >= m + a->first) continue;
      channel[lit] = i * m + (r.domain(0) - a->first);
      continue;
    }
    if (r.vars_size() == 2 && r.domain_size() == 2 && r.domain(1) == 0) {
      links.push_back(&r);
    }
    if (r.vars_size() == m && Equality(r, n)) covers.push_back(&r);
    if (r.vars_size() < n + 1 || r.vars_size() > n + m + 1 ||
        !Equality(r, 0)) continue;
    if (std::find(r.vars().begin(), r.vars().end(), a->total) != r.vars().end()) {
      if (objective != nullptr) return false;
      objective = &r;
    } else if (r.vars_size() == n + 1) {
      counts.push_back(&r);
    }
  }
  if (!objective || counts.size() != m || covers.empty()) return false;
  std::vector<int64_t> charge(size);
  for (int k = 0; k < objective->vars_size(); ++k) {
    const int v = objective->vars(k);
    const int64_t c = objective->coeffs(k);
    if (v < 0 || charge[v] != 0) return false;
    if (v == a->total) {
      if (c != -1) return false;
    } else if (target[v] >= 0) {
      if (c != 1) return false;
    } else if (used[v] || !Boolean(model, v) || c <= 0 || c > kMaxCost) {
      return false;
    }
    charge[v] = c;
  }
  for (const int v : a->target) {
    if (charge[v] != 1) return false;
  }
  const bool has_fees = objective->vars_size() == n + m + 1;
  if (!has_fees && objective->vars_size() != n + 1) return false;

  a->count.assign(m, -1);
  a->cap.assign(m, 0);
  a->open.assign(m, -1);
  a->fee.assign(m, 0);
  a->literal.assign(n, std::vector<int>(m, -1));
  std::vector<int> site(size, -1);
  for (const auto* r : counts) {
    int count = -1;
    int j = -1;
    for (int k = 0; k < r->vars_size(); ++k) {
      const int v = r->vars(k);
      if (v < 0 || used[v] || charge[v]) return false;
      used[v] = true;
      if (r->coeffs(k) == -1 && count < 0) {
        count = v;
        continue;
      }
      if (r->coeffs(k) != 1 || !Boolean(model, v) || channel[v] < 0) {
        return false;
      }
      const int i = channel[v] / m;
      if (j < 0) j = channel[v] % m;
      if (j != channel[v] % m || a->literal[i][j] >= 0) return false;
      a->literal[i][j] = v;
    }
    if (count < 0 || j < 0 || a->count[j] >= 0) return false;
    site[count] = j;
    a->count[j] = count;
    const auto& d = model.variables(count).domain();
    if (d[0] < 0 || d[d.size() - 1] < 1) return false;
    a->cap[j] = std::min<int64_t>(n, d[d.size() - 1]);
  }
  bool complete = false;
  for (const auto* row : covers) {
    std::vector<bool> seen(m);
    int distinct = 0;
    for (int k = 0; k < m; ++k) {
      const int v = row->vars(k);
      if (v < 0 || site[v] < 0 || seen[site[v]] || row->coeffs(k) != 1) break;
      seen[site[v]] = true;
      ++distinct;
    }
    if (distinct == m) complete = true;
  }
  if (!complete) return false;
  if (has_fees) {
    for (const auto* row : links) {
      for (int k = 0; k < 2; ++k) {
        const int v = row->vars(k);
        const int y = row->vars(1 - k);
        if (v < 0 || y < 0 || site[v] < 0 || charge[y] <= 0 ||
            used[y] || row->coeffs(k) != 1 || row->coeffs(1 - k) >= 0 ||
            row->coeffs(1 - k) < -kMaxCost) continue;
        const int j = site[v];
        if (a->open[j] >= 0) continue;
        used[y] = true;
        a->open[j] = y;
        a->cap[j] = std::min<int64_t>(a->cap[j], -row->coeffs(1 - k));
        a->fee[j] = charge[y];
      }
    }
    for (const int v : a->open) {
      if (v < 0) return false;
    }
  }
  return std::accumulate(a->cap.begin(), a->cap.end(), 0) >= n;
}

// Minimum charge for opening enough capacity to cover n assignments.
int64_t Cover(int n, const std::vector<int>& cap,
              const std::vector<int64_t>& fee) {
  std::vector<int64_t> dp(n + 1, kForbidden / 2);
  dp[0] = 0;
  for (int j = 0; j < cap.size(); ++j) {
    for (int k = n; k > 0; --k) {
      dp[k] = std::min(dp[k], fee[j] + dp[std::max(0, k - cap[j])]);
    }
  }
  return dp[n];
}

// Price job i at the cheapest shipment including a share of the opening
// fee. A facility can redeem at most cap[j] positive discounts, each no
// larger than floor(fee[j]/cap[j]). The nonnegative residual opening fees
// are still mandatory on a set of facilities covering all jobs.
int64_t SplitFees(const Facility& a) {
  const int m = a.cap.size();
  const int n = a.costs.size();
  std::vector<int64_t> price(n, kForbidden);
  for (int i = 0; i < n; ++i) {
    for (int j = 0; j < m; ++j) {
      price[i] = std::min(price[i], a.costs[i][j] + a.fee[j] / a.cap[j]);
    }
  }
  std::vector<int64_t> residual = a.fee;
  std::vector<int64_t> gain(n);
  for (int j = 0; j < m; ++j) {
    for (int i = 0; i < n; ++i) {
      gain[i] = std::max<int64_t>(0, price[i] - a.costs[i][j]);
    }
    if (a.cap[j] < n) {
      std::nth_element(gain.begin(), gain.begin() + a.cap[j], gain.end(),
                       std::greater<int64_t>());
    }
    residual[j] -= std::accumulate(gain.begin(), gain.begin() + a.cap[j],
                                   int64_t{0});
  }
  return std::accumulate(price.begin(), price.end(), int64_t{0}) +
         Cover(n, a.cap, residual);
}

struct Pricing {
  int rows = 0;
  int rounds = 0;
  int64_t common = 0;
  int64_t best = 0;
};

// For arbitrary job prices p, an open facility can save at most the sum
// of its cap[j] largest positive p[i] - c[i,j]. Subtract the excess of
// these savings over its opening cost. This bound drops side constraints,
// so only the pricing computation may identify jobs with equal cost rows.
// With n <= 6000, m <= 200 and unit costs <= 1e8 even the sum of all
// discounts in fixed-point units is below 8e18.
Pricing PriceJobs(const Facility& a, bool group, int64_t initial,
                  Budget* budget) {
  constexpr int64_t kScale = 32;
  constexpr int kShare = 1024;
  constexpr int kVisits = 2000000;
  const int n = a.costs.size();
  const int m = a.cap.size();
  Pricing stats{0, 0, initial, initial};
  std::vector<int> row;
  std::vector<int> weight;
  const auto less = [&](int i, int k) { return a.costs[i] < a.costs[k]; };
  std::map<int, int, decltype(less)> orbit(less);
  if (group && !budget->Charge(n * m)) return stats;
  for (int i = 0; i < n; ++i) {
    if (group) {
      auto [it, added] = orbit.emplace(i, row.size());
      if (!added) {
        ++weight[it->second];
        continue;
      }
    }
    row.push_back(i);
    weight.push_back(1);
  }
  const int h = row.size();
  stats.rows = h;
  const int common = std::min(64, kVisits / (n * m));
  const int rounds = std::min(64, kVisits / (h * m));
  std::vector<int64_t> price(h, kForbidden);
  for (int i = 0; i < h; ++i) {
    for (int j = 0; j < m; ++j) {
      price[i] = std::min(price[i], kScale * a.costs[row[i]][j] +
                                       kScale * a.fee[j] / a.cap[j]);
    }
  }
  std::vector<int> served(h);
  std::vector<std::pair<int64_t, int>> gains;
  gains.reserve(h);
  for (int t = 0; t < rounds; ++t) {
    if (!budget->Charge(4 * h * m)) break;
    int64_t score = 0;
    std::fill(served.begin(), served.end(), 0);
    for (int i = 0; i < h; ++i) score += price[i] * weight[i];
    for (int j = 0; j < m; ++j) {
      gains.clear();
      for (int i = 0; i < h; ++i) {
        const int64_t gain = price[i] - kScale * a.costs[row[i]][j];
        if (gain > 0) gains.emplace_back(gain, i);
      }
      std::sort(gains.begin(), gains.end(), std::greater<>());
      int left = a.cap[j];
      int64_t cost = kScale * a.fee[j];
      int end = 0;
      int last = 0;
      int share = kShare;
      while (end < gains.size() && left > 0) {
        last = end;
        int demand = 0;
        const int64_t gain = gains[last].first;
        while (end < gains.size() && gains[end].first == gain) {
          demand += weight[gains[end++].second];
        }
        const int used = std::min(left, demand);
        cost -= gain * used;
        left -= used;
        // Split service uniformly at a tie, so compressed and individual
        // jobs receive identical updates. Rounding affects only the next
        // price proposal, never the certificate.
        share = kShare * used / demand;
      }
      if (cost >= 0) continue;
      score += cost;
      for (int k = 0; k < end; ++k) {
        served[gains[k].second] += k < last ? kShare : share;
      }
    }
    const int64_t bound = score / kScale + (score % kScale > 0);
    stats.best = std::max(stats.best, bound);
    if (++stats.rounds <= common) stats.common = stats.best;
    const int step = std::max(1, 64 / (t + 2));
    for (int i = 0; i < h; ++i) {
      price[i] += step * (kShare - served[i]) / std::max(kShare, served[i]);
    }
  }
  return stats;
}

// These are automorphisms of the relaxation only. An extra constraint
// can distinguish otherwise identical facilities in the original model.
struct Symmetry {
  std::vector<int> representative;
  int groups = 0;
  int64_t masks_skipped = 0;
  int64_t slots_skipped = 0;
};

void FindOrbits(const Facility& a, Symmetry* sym) {
  const int m = a.cap.size();
  sym->representative.resize(m);
  std::vector<int> sizes(m);
  for (int j = 0; j < m; ++j) {
    int rep = j;
    for (int k = 0; k < j; ++k) {
      if (a.cap[j] != a.cap[k] || a.fee[j] != a.fee[k]) continue;
      if (std::all_of(a.costs.begin(), a.costs.end(),
                      [j, k](const auto& row) { return row[j] == row[k]; })) {
        rep = sym->representative[k];
        break;
      }
    }
    sym->representative[j] = rep;
    if (++sizes[rep] == 2) ++sym->groups;
  }
}

// Hungarian search over interchangeable unit slots. Column zero is the
// artificial root of each alternating tree. Never expose a partial matching.
int64_t MatchAssignments(const std::vector<std::vector<int64_t>>& costs,
                         const std::vector<int>& caps, Budget* budget,
                         Symmetry* sym, std::vector<int>* assignment) {
  int64_t remaining = 2000000;
  const auto spend = [&](int64_t units) {
    remaining -= units;
    return remaining >= 0 && budget->Charge(units);
  };
  if (costs.empty() || costs.size() > 160 || caps.empty() ||
      caps.size() > 2000000 || !spend(2 * caps.size())) {
    return kForbidden;
  }
  const int n = static_cast<int>(costs.size());
  const int m = static_cast<int>(caps.size());
  std::vector<int> owner(1, -1);
  for (int j = 0; j < m; ++j) {
    const int count = std::min(n, caps[j]);
    if (count < 0 || owner.size() + count > 1025) return kForbidden;
    owner.insert(owner.end(), count, j);
  }
  const int slots = static_cast<int>(owner.size()) - 1;
  if (slots < n) return kForbidden;
  std::vector<int64_t> u(n + 1), v(slots + 1);
  std::vector<int> mate(slots + 1), parent(slots + 1);
  std::vector<int> visible(slots);
  std::iota(visible.begin(), visible.end(), 1);
  for (int i = 1; i <= n; ++i) {
    if (costs[i - 1].size() != caps.size()) return kForbidden;
    if (!sym->representative.empty()) {
      // The pointwise stabilizer of matched slots can still permute all
      // unused copies. Their potentials are zero and one augmentation
      // consumes only one of them. Rebuild the orbit after augmenting.
      if (!spend(slots)) return kForbidden;
      visible.clear();
      std::vector<bool> free_seen(m);
      for (int s = 1; s <= slots; ++s) {
        if (!mate[s]) {
          const int rep = sym->representative[owner[s]];
          if (free_seen[rep]) continue;
          free_seen[rep] = true;
        }
        visible.push_back(s);
      }
    }
    mate[0] = i;
    int j = 0;
    std::vector<bool> seen(slots + 1);
    std::vector<int64_t> slack(slots + 1, kForbidden);
    do {
      if (!spend(2 * visible.size())) return kForbidden;
      sym->slots_skipped += slots - visible.size();
      seen[j] = true;
      const int row = mate[j];
      int next = -1;
      int64_t delta = kForbidden;
      for (const int s : visible) {
        if (seen[s]) continue;
        const int64_t c = costs[row - 1][owner[s]];
        if (c != kForbidden) {
          if (c < -100000000 || c > 100000000) return kForbidden;
          const int64_t reduced = c - u[row] - v[s];
          if (reduced < slack[s]) {
            slack[s] = reduced;
            parent[s] = j;
          }
        }
        // An earlier row may reach s even when this edge is absent.
        if (slack[s] < delta) {
          delta = slack[s];
          next = s;
        }
      }
      if (next < 0) return kForbidden;
      u[mate[0]] += delta;
      v[0] -= delta;
      for (const int s : visible) {
        if (seen[s]) {
          u[mate[s]] += delta;
          v[s] -= delta;
        } else if (slack[s] != kForbidden) {
          slack[s] -= delta;
        }
      }
      j = next;
    } while (mate[j] != 0);
    while (j != 0) {
      mate[j] = mate[parent[j]];
      j = parent[j];
    }
  }

  std::vector<int> chosen(n, -1);
  for (int s = 1; s <= slots; ++s) {
    if (mate[s] != 0) chosen[mate[s] - 1] = owner[s];
  }
  int64_t primal = 0;
  for (int i = 0; i < n; ++i) {
    if (chosen[i] < 0 || costs[i][chosen[i]] == kForbidden) return kForbidden;
    primal += costs[i][chosen[i]];
  }

  // For any job prices, each facility can realize at most the sum of its
  // largest capacity-many positive discounts. Recompute this certificate
  // from the original costs and capacities independently of slot potentials.
  u.erase(u.begin());
  int64_t dual = std::accumulate(u.begin(), u.end(), int64_t{0});
  std::vector<int64_t> gains;
  gains.reserve(n);
  for (int j = 0; j < m; ++j) {
    if (caps[j] == 0) continue;
    if (!spend(5 * n)) return kForbidden;
    gains.clear();
    int used = 0;
    for (int i = 0; i < n; ++i) {
      used += chosen[i] == j;
      const int64_t c = costs[i][j];
      if (c != kForbidden && u[i] > c) gains.push_back(u[i] - c);
    }
    if (used > caps[j]) return kForbidden;
    if (static_cast<int>(gains.size()) > caps[j]) {
      std::nth_element(gains.begin(), gains.begin() + caps[j], gains.end(),
                       std::greater<int64_t>());
      gains.resize(caps[j]);
    }
    dual -= std::accumulate(gains.begin(), gains.end(), int64_t{0});
  }
  if (primal != dual) return kForbidden;
  assignment->swap(chosen);
  return dual;
}

// Enumerate only complete opening sets with enough capacity. Order by a
// cheaper relaxation that ignores competition for the slots. An unfinished
// matching or list of subsets must never be used to prove optimality.
int64_t SolveSmall(const Facility& a, Budget* budget, Symmetry* sym, int* tried,
                   std::vector<int>* choice) {
  const int n = a.costs.size();
  const int m = a.cap.size();
  if (n > 160) return kForbidden;
  if (a.open[0] < 0) {
    ++*tried;
    return MatchAssignments(a.costs, a.cap, budget, sym, choice);
  }
  if (m > 30) return kForbidden;
  // One prefix per possible count within each orbit. The same cap of
  // 16384 states applies with or without the symmetry reduction.
  std::vector<std::vector<int>> groups(m);
  for (int j = 0; j < m; ++j) {
    const int rep = sym->representative.empty() ? j : sym->representative[j];
    groups[rep].push_back(j);
  }
  int states = 1;
  for (const auto& group : groups) {
    states *= 1 + group.size();
    if (states > 16384) return kForbidden;
  }
  sym->masks_skipped = (int64_t{1} << m) - states;
  std::vector<std::pair<int64_t, int>> masks;
  if (!budget->Charge(m * states)) return kForbidden;
  for (int state = 1; state < states; ++state) {
    int mask = 0;
    int code = state;
    for (const auto& group : groups) {
      const int radix = group.size() + 1;
      const int count = code % radix;
      code /= radix;
      for (int p = 0; p < count; ++p) mask |= 1 << group[p];
    }
    int slots = 0;
    int64_t lower = 0;
    for (int j = 0; j < m; ++j) {
      if (!(mask & (1 << j))) continue;
      slots += a.cap[j];
      lower += a.fee[j];
    }
    if (slots < n) continue;
    if (!budget->Charge(n * m)) return kForbidden;
    for (const auto& row : a.costs) {
      int64_t least = kForbidden;
      for (int j = 0; j < m; ++j) {
        if (mask & (1 << j)) least = std::min(least, row[j]);
      }
      lower += least;
    }
    masks.emplace_back(lower, mask);
  }
  std::sort(masks.begin(), masks.end());
  int64_t best = kForbidden;
  std::vector<int> selected;
  for (const auto& [lower, mask] : masks) {
    if (lower >= best) break;
    std::vector<int> cap(m);
    int64_t fee = 0;
    for (int j = 0; j < m; ++j) {
      if (!(mask & (1 << j))) continue;
      cap[j] = a.cap[j];
      fee += a.fee[j];
    }
    ++*tried;
    std::vector<int> x;
    const int64_t cost = MatchAssignments(a.costs, cap, budget, sym, &x);
    if (cost == kForbidden) return kForbidden;
    if (fee + cost < best) {
      best = fee + cost;
      selected = std::move(x);
    }
  }
  *choice = std::move(selected);
  return best;
}

std::vector<int64_t> Verify(const CpModelProto& model, const Facility& a,
                            const std::vector<int>& choice, int64_t value) {
  std::vector<int64_t> solution(model.variables_size(), 0);
  for (int v = 0; v < model.variables_size(); ++v) {
    solution[v] = model.variables(v).domain(0);
  }
  for (const int v : a.count) solution[v] = 0;
  for (int i = 0; i < choice.size(); ++i) {
    const int j = choice[i];
    solution[a.index[i]] = j + a.first;
    solution[a.target[i]] = a.costs[i][j];
    ++solution[a.count[j]];
    if (a.open[j] >= 0) solution[a.open[j]] = 1;
    for (int k = 0; k < a.cap.size(); ++k) {
      solution[a.literal[i][k]] = (j == k);
    }
  }
  solution[a.total] = value;
  if (ComputeInnerObjective(model.objective(), solution) != value * a.scale ||
      !SolutionIsFeasible(model, solution) ||
      !SolutionCanBeOptimal(model, solution)) return {};
  return solution;
}

}  // namespace

PackingCertificate ProbeWarehouse(const CpModelProto& model,
                                  PresolveContext* context) {
  PackingCertificate result;
  const auto& p = context->params();
  const bool bounds = p.use_warehouse_bounds();
  const bool solve = p.use_gcc_assignment();
  Budget budget{context->time_limit()};
  if ((!bounds && !solve) || budget.limit->LimitReached() ||
      (!bounds && model.variables_size() > 50000)) return result;
  const double start = budget.limit->GetElapsedTime();
  Facility a;
  if (!Recognize(model, &budget, &a) || budget.limit->LimitReached()) {
    return result;
  }
  const int n = a.costs.size();
  const int m = a.cap.size();
  int64_t basic = 0;
  for (const auto& row : a.costs) {
    basic += *std::min_element(row.begin(), row.end());
  }
  int64_t cover = basic;
  int64_t dual = basic;
  const bool reduce = p.use_gcc_symmetry() && p.symmetry_level() > 0;
  Pricing pricing;
  if (bounds) {
    if (!budget.Charge(6 * n * m)) return result;
    cover += Cover(n, a.cap, a.fee);
    dual = SplitFees(a);
    result.inner_bound = std::max(cover, dual) * a.scale;
    if (n > 160) {
      pricing = PriceJobs(a, reduce, std::max(cover, dual), &budget);
      result.inner_bound = pricing.best * a.scale;
    }
  }
  int tried = 0;
  int64_t exact = kForbidden;
  std::vector<int> choice;
  Symmetry sym;
  if (solve && !budget.limit->LimitReached()) {
    budget.remaining = std::min<int64_t>(budget.remaining, 8000000);
    if (reduce && n <= 160 &&
        budget.Charge(n * m * m / 2)) {
      FindOrbits(a, &sym);
    }
    exact = SolveSmall(a, &budget, &sym, &tried, &choice);
    if (exact != kForbidden) {
      if (bounds) result.inner_bound = exact * a.scale;
      if (budget.Charge(model.variables_size() + model.constraints_size())) {
        result.optimal_solution = Verify(model, a, choice, exact);
      }
    }
  }
  SOLVER_LOG(context->logger(), "[WarehousePricing] rows=", pricing.rows,
             " rounds=", pricing.rounds, " common=", pricing.common,
             " price=", pricing.best);
  SOLVER_LOG(context->logger(), "[WarehouseSymmetry] groups=", sym.groups,
             " masks=", sym.masks_skipped, " slots=", sym.slots_skipped);
  SOLVER_LOG(context->logger(), "[Warehouse] n=", n, " m=", m,
             " fees=", a.open[0] >= 0, " bounds=", bounds, " solve=", solve,
             " basic=", basic, " cover=", cover, " dual=", dual,
             " bound=", std::max(cover, dual), " tried=", tried,
             " complete=", exact != kForbidden,
             " exact=", exact == kForbidden ? 0 : exact,
             " early=", !result.optimal_solution.empty(),
             " time=", budget.limit->GetElapsedTime() - start,
             " dtime=", budget.dt, " choice=", absl::StrJoin(choice, ","));
  return result;
}

}  // namespace operations_research::sat
