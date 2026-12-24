// Generate prices by LP separation, then certify the quantized prices by
// solving each 0/1 knapsack again with integer arithmetic.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <numeric>
#include <vector>

#include "absl/log/initialize.h"
#include "absl/numeric/int128.h"
#include "ortools/glop/lp_solver.h"
#include "ortools/glop/parameters.pb.h"
#include "ortools/lp_data/lp_data.h"
#include "ortools/lp_data/lp_types.h"

namespace {
namespace glop = operations_research::glop;
constexpr int64_t kScale = 10000;

struct Bin {
  int capacity;
  std::vector<int> weight, profit;
};

template <typename T>
T Price(const Bin& bin, const std::vector<T>& values,
        std::vector<int>* pattern = nullptr) {
  const int width = bin.capacity + 1;
  std::vector<T> best(width, 0);
  // Keep decisions by item and capacity. A predecessor indexed by capacity
  // alone can be overwritten by a later item, corrupting the reconstructed set.
  std::vector<char> take(pattern ? width * values.size() : 0, 0);
  for (int i = 0; i < values.size(); ++i) {
    if (values[i] <= 0) continue;
    const int w = bin.weight[i];
    for (int c = bin.capacity; c >= w; --c) {
      const T candidate = best[c - w] + values[i];
      if (candidate <= best[c]) continue;
      best[c] = candidate;
      if (pattern) take[i * width + c] = 1;
    }
  }
  if (pattern) {
    pattern->clear();
    int c = bin.capacity;
    for (int i = static_cast<int>(values.size()) - 1; i >= 0; --i) {
      if (!take[i * width + c]) continue;
      pattern->push_back(i);
      c -= bin.weight[i];
    }
  }
  return best.back();
}

void Print(const std::vector<int64_t>& v) {
  std::cout << '[';
  for (int i = 0; i < v.size(); ++i) std::cout << (i ? "," : "") << v[i];
  std::cout << ']';
}

bool Run(std::istream& in) {
  const auto start = std::chrono::steady_clock::now();
  int n, m;
  if (!(in >> n >> m) || n <= 0 || n > 120 || m < 0) return false;
  const bool packing = m == 0;
  std::vector<Bin> bins(std::max(1, m));
  for (Bin& b : bins) {
    if (!(in >> b.capacity) || b.capacity < 0 || b.capacity > 1000) return false;
    b.weight.resize(n);
    for (int& w : b.weight) {
      if (!(in >> w) || w < 0 || (packing && w > b.capacity)) return false;
    }
    if (!packing) {
      b.profit.resize(n);
      for (int& p : b.profit) {
        if (!(in >> p)) return false;
      }
    }
  }
  in >> std::ws;
  if (!in.eof() || in.bad()) return false;

  glop::LinearProgram lp;
  lp.SetMaximizationProblem(packing);
  for (int i = 0; i < n + m; ++i) {
    const auto col = lp.CreateNewVariable();
    lp.SetObjectiveCoefficient(col, 1);
    if (packing) {
      lp.SetVariableBounds(col, 0, 1);
    } else if (i < n) {
      lp.SetVariableBounds(col, -1000, 1000);
    } else {
      lp.SetVariableBounds(col, 0, glop::kInfinity);
    }
  }

  std::vector<int64_t> prices(n, packing ? kScale : 0), limits(bins.size());
  std::vector<int64_t> saved, saved_limits, integer_values(n);
  absl::int128 best_score = 0;
  auto certify = [&]() {
    absl::int128 score =
        std::accumulate(prices.begin(), prices.end(), int64_t{0});
    for (int j = 0; j < bins.size(); ++j) {
      for (int i = 0; i < n; ++i) {
        integer_values[i] = packing ? prices[i]
                                    : kScale * bins[j].profit[i] - prices[i];
      }
      limits[j] = Price(bins[j], integer_values);
      if (!packing) score += limits[j];
    }
    if (packing && limits[0] == 0) return;
    if (!saved.empty() &&
        (packing ? score * saved_limits[0] <= best_score * limits[0]
                 : score >= best_score)) {
      return;
    }
    saved = prices;
    saved_limits = limits;
    best_score = score;
  };
  // Always retain a valid certificate, even if an LP solve is imprecise.
  certify();
  if (packing) {
    // Include volume as a candidate, with its denominator reduced to the
    // largest attainable integer pack weight by the same pricing DP.
    for (int i = 0; i < n; ++i) prices[i] = bins[0].weight[i];
    certify();
  }
  glop::LPSolver solver;
  glop::GlopParameters params;
  params.set_use_dual_simplex(true);
  params.set_log_to_stdout(false);
  solver.SetParameters(params);
  std::vector<double> values(n);
  std::vector<int> pattern;
  int rounds = 0;
  while (rounds < 180) {
    lp.CleanUp();
    const auto status = solver.Solve(lp);
    if (!status.Is<glop::SolveStatus::Optimal>()) break;
    ++rounds;
    const auto& x = solver.variable_values();
    if (!std::all_of(x.begin(), x.end(),
                     [](double v) { return std::isfinite(v); })) break;
    for (int i = 0; i < n; ++i) {
      const double a = std::clamp(x[glop::ColIndex(i)], packing ? 0.0 : -1000.0,
                                  packing ? 1.0 : 1000.0);
      prices[i] = std::llround(kScale * a);
    }
    certify();
    bool added = false;
    for (int j = 0; j < bins.size(); ++j) {
      const Bin& b = bins[j];
      for (int i = 0; i < n; ++i) {
        const double a = x[glop::ColIndex(i)];
        values[i] = packing ? a : b.profit[i] - a;
      }
      const double rhs = packing ? 1 : x[glop::ColIndex(n + j)];
      if (Price(b, values, &pattern) <= rhs + 1e-7) continue;
      const auto row = lp.CreateNewConstraint();
      int64_t profit = 0;
      for (int i : pattern) {
        lp.SetCoefficient(row, glop::ColIndex(i), 1);
        if (!packing) profit += b.profit[i];
      }
      if (packing) {
        lp.SetConstraintBounds(row, -glop::kInfinity, 1);
      } else {
        lp.SetCoefficient(row, glop::ColIndex(n + j), 1);
        lp.SetConstraintBounds(row, profit, glop::kInfinity);
      }
      added = true;
    }
    if (!added) break;
  }
  const std::chrono::duration<double> elapsed =
      std::chrono::steady_clock::now() - start;
  std::cout << "{\"prices\":";
  Print(saved);
  std::cout << ",\"limits\":";
  Print(saved_limits);
  std::cout << ",\"scale\":" << kScale << ",\"rounds\":" << rounds
            << ",\"seconds\":" << elapsed.count() << "}\n";
  return true;
}
}  // namespace

int main(int argc, char** argv) {
  absl::InitializeLog();
  if (argc != 2) return 2;
  std::ifstream in(argv[1]);
  if (!in || !Run(in)) {
    std::cerr << "Cannot read pricing model " << argv[1] << '\n';
    return 1;
  }
  return 0;
}
