// Independent continuous relaxations of the original and strengthened BIP.
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <string>
#include <vector>

#include "absl/log/initialize.h"
#include "ortools/glop/lp_solver.h"
#include "ortools/glop/parameters.pb.h"
#include "ortools/lp_data/lp_data.h"
#include "ortools/lp_data/lp_types.h"

namespace {
namespace glop = operations_research::glop;

// Avoid silent rounding of integer data when constructing the double LP.
bool ReadInteger(std::istream& in, int64_t& value) {
  constexpr int64_t limit = int64_t{1} << 53;
  return (in >> value) && value >= -limit && value <= limit;
}

bool AppendRows(std::istream& in, int n, int count, glop::LinearProgram& lp) {
  std::vector<int> seen(n, -1);
  for (int i = 0; i < count; ++i) {
    char op;
    int64_t rhs;
    int terms;
    if (!(in >> op) || (op != 'L' && op != 'G' && op != 'E') ||
        !ReadInteger(in, rhs) || !(in >> terms) || terms < 0 || terms > n) {
      return false;
    }
    const auto row = lp.CreateNewConstraint();
    lp.SetConstraintBounds(row, op == 'L' ? -glop::kInfinity : rhs,
                           op == 'G' ? glop::kInfinity : rhs);
    for (int t = 0; t < terms; ++t) {
      int j;
      int64_t coeff;
      if (!(in >> j) || j < 0 || j >= n || seen[j] == i ||
          !ReadInteger(in, coeff)) {
        return false;
      }
      seen[j] = i;
      if (coeff != 0) lp.SetCoefficient(row, glop::ColIndex(j), coeff);
    }
  }
  lp.CleanUp();
  return true;
}

struct Result {
  std::string status;
  bool optimal;
  double value;
  double seconds;
  int iterations;
};

Result Solve(const glop::LinearProgram& lp) {
  // A fresh solver per relaxation prevents the second solve reusing a basis.
  glop::LPSolver solver;
  glop::GlopParameters params;
  params.set_use_dual_simplex(true);
  params.set_max_time_in_seconds(30.0);
  params.set_solution_feasibility_tolerance(1e-7);
  params.set_log_to_stdout(false);
  solver.SetParameters(params);
  const auto start = std::chrono::steady_clock::now();
  const auto status = solver.Solve(lp);
  const double seconds = std::chrono::duration<double>(
                             std::chrono::steady_clock::now() - start)
                             .count();
  const bool optimal = status.Is<glop::SolveStatus::Optimal>();
  const double value = optimal ? solver.GetObjectiveValue() : 0.0;
  return {glop::GetProblemStatusString(status.problem_status()),
          optimal && std::isfinite(value), value, seconds,
          solver.GetNumberOfSimplexIterations()};
}

void Print(const char* prefix, const Result& result) {
  std::cout << '"' << prefix << "_lp\":";
  if (result.optimal) {
    std::cout << result.value;
  } else {
    std::cout << "null";
  }
  std::cout << ",\"" << prefix << "_optimal\":" << result.optimal
            << ",\"" << prefix << "_status\":\"" << result.status << '"'
            << ",\"" << prefix << "_s\":" << result.seconds
            << ",\"" << prefix << "_iterations\":" << result.iterations;
}

bool Run(std::istream& in) {
  int n, base_rows, extra_rows;
  if (!(in >> n >> base_rows >> extra_rows) || n < 0 || base_rows < 0 ||
      extra_rows < 0 || base_rows > std::numeric_limits<int>::max() - extra_rows) {
    return false;
  }
  glop::LinearProgram lp;
  lp.SetMaximizationProblem(false);
  for (int j = 0; j < n; ++j) {
    int64_t ub;
    if (!ReadInteger(in, ub) || ub < 0) return false;
    const auto col = lp.CreateNewVariable();
    lp.SetVariableBounds(col, 0.0, ub);
  }
  for (int j = 0; j < n; ++j) {
    int64_t coeff;
    if (!ReadInteger(in, coeff)) return false;
    lp.SetObjectiveCoefficient(glop::ColIndex(j), coeff);
  }
  if (!AppendRows(in, n, base_rows, lp)) return false;
  const Result base = Solve(lp);
  if (!AppendRows(in, n, extra_rows, lp)) return false;
  in >> std::ws;
  if (!in.eof() || in.bad()) return false;
  const Result strong = Solve(lp);
  std::cout << std::setprecision(std::numeric_limits<double>::max_digits10)
            << std::boolalpha << '{';
  Print("base", base);
  std::cout << ',';
  Print("strong", strong);
  std::cout << "}\n";
  return true;
}
}  // namespace

int main(int argc, char** argv) {
  absl::InitializeLog();
  if (argc != 2) {
    std::cerr << "Usage: relax input.bip\n";
    return 2;
  }
  std::ifstream in(argv[1]);
  if (!in || !Run(in)) {
    std::cerr << "Cannot read BIP model " << argv[1] << '\n';
    return 1;
  }
  return 0;
}
