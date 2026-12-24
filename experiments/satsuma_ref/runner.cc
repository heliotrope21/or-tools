#include "reference.h"

#include <sys/resource.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#else
#include <openssl/sha.h>
#endif

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <mutex>
#include <optional>
#include <sstream>
#include <string>
#include <utility>

#include "absl/log/check.h"
#include "absl/log/initialize.h"
#include "ortools/base/timer.h"
#include "ortools/flatzinc/cp_model_fz_solver.h"
#include "ortools/flatzinc/parser.h"
#include "ortools/linear_solver/linear_solver.pb.h"
#include "ortools/lp_data/mps_reader.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_solver.h"
#include "ortools/sat/cp_model_utils.h"
#include "ortools/sat/mp_model_wrapper.h"
#include "ortools/sat/synchronization.h"
#include "ortools/util/lazy_mutable_copy.h"
#include "ortools/util/mp_model_solution_checker.h"
#include "ortools/util/time_limit.h"

namespace operations_research {
MPSolutionResponse BenchMipInternal(
    LazyMutableCopy<MPModelRequest>, sat::Model*, sat::CpSolverResponse*,
    std::function<void(const MPSolution&)>);

namespace sat::satsuma_ref {
namespace {
using Clock = std::chrono::steady_clock;
double Elapsed(Clock::time_point start) {
  return std::chrono::duration<double>(Clock::now() - start).count();
}

std::string Digest(const CpModelProto& m) {
  const std::string bytes = m.SerializeAsString();
  unsigned char hash[32];
#ifdef __APPLE__
  CC_SHA256(bytes.data(), static_cast<CC_LONG>(bytes.size()), hash);
#else
  SHA256(reinterpret_cast<const unsigned char*>(bytes.data()), bytes.size(), hash);
#endif
  std::ostringstream out;
  for (auto byte : hash) out << std::hex << std::setw(2) << std::setfill('0') << int(byte);
  return out.str();
}

// Each process handles one input, one configuration and one seed.
SatParameters params;
Clock::time_point parsed;
std::string mode, sense, digest;
Stats stats;
Options options;
int vars = 0, cts = 0, builtin_gens = 0, workers = 0;
double parse_s, convert_s, ref_s, builtin_s, builtin_dt, native_s;
int native_lex = 0;
bool checked = false;
int stab_rounds = 0, stab_fixed = 0, matrix_count = 0, matrix_rows = 0;
int matrix_cols = 0, matrix_fixed = 0, matrix_axes = 0;
double structural_s = 0.0;
std::string rounds_detail;
std::optional<double> first_lp_bound, root_lp_s, gap_integral;
bool presolved_model_logged = false, preloaded = false;
std::mutex log_mutex;
void Log(const std::string& line) {
  std::lock_guard<std::mutex> lock(log_mutex);
  if (options.trace) std::cerr << line << "\n";
  double seconds, dt;
  int count;
  if (line.starts_with("Presolved ")) presolved_model_logged = true;
  if (line == "Preloading model.") preloaded = true;
  if (std::sscanf(line.c_str(), "[RowColumn] independent_axes=%d", &count) == 1) {
    matrix_axes = std::max(matrix_axes, count);
  }
  if (line.starts_with("[Structural]")) {
    int rounds, fixed, matrices, rows, cols, cells;
    CHECK_EQ(std::sscanf(line.c_str(),
                         "[Structural] rounds=%d fixed=%d matrices=%d rows=%d "
                         "cols=%d matrix_fixed=%d time=%lf",
                         &rounds, &fixed, &matrices, &rows, &cols, &cells,
                         &seconds), 7) << line;
    const auto pos = line.find(" detail=");
    CHECK_NE(pos, std::string::npos) << line;
    const auto detail = line.substr(pos + 8);
    if (detail != "-") {
      CHECK_EQ(detail.find_first_not_of("0123456789,"), std::string::npos)
          << line;
      if (!rounds_detail.empty()) rounds_detail += ",";
      rounds_detail += detail;
    }
    stab_rounds += rounds;
    stab_fixed += fixed;
    matrix_count += matrices;
    matrix_rows = std::max(matrix_rows, rows);
    matrix_cols = std::max(matrix_cols, cols);
    matrix_fixed += cells;
    structural_s += seconds;
  }
  double lp_bound;
  if (workers == 1 && sense != "sat" && !first_lp_bound &&
      std::sscanf(line.c_str(), "#RootLP %lfs %lf", &seconds, &lp_bound) == 2 &&
      std::isfinite(seconds) && std::isfinite(lp_bound)) {
    first_lp_bound = lp_bound;
    root_lp_s = seconds;  // LogMessage uses two decimal places.
  }
  if (std::sscanf(line.c_str(), "[AdaptiveLex] added=%d time=%lf",
                  &count, &seconds) == 2) {
    native_lex += count;
    native_s += seconds;
  }
  if (std::sscanf(line.c_str(), "[Symmetry] Symmetry computation done. time: %lf dtime: %lf",
                  &seconds, &dt) == 2) {
    builtin_s += seconds;
    builtin_dt += dt;
  }
  if (std::sscanf(line.c_str(), "[Symmetry] #generators: %d", &count) == 1) {
    builtin_gens += count;
  }
  if (std::sscanf(line.c_str(), "Setting number of workers to %d", &count) == 1) {
    workers = count;
  }
}

// SharedResponseManager serializes its status callbacks under its own lock.
// Use only the supplied data and the timer here. In particular, never query
// the manager from inside its callback or acquire the logger lock.
struct Progress {
  std::optional<int64_t> pre_vars, pre_cts;
  std::optional<double> first_solution_s, pdi_s;
  bool scaled = false;
  double area = 0.0, last_s = 0.0, gap = 1.0;

  void Advance(double now) {
    if (now <= last_s) return;
    area += (now - last_s) * gap;
    last_s = now;
  }

  void Record(const SolverStatusChangeInfo& info, const WallTimer* timer) {
    if (info.presolve_ended) {
      pre_vars = info.num_variables;
      pre_cts = info.num_constraints;
      return;
    }
    if (!info.new_best_solution && !info.new_lower_bound && !info.solved) return;
    const double now = timer->Get();
    if (info.new_best_solution && !first_solution_s) first_solution_s = now;
    if (sense == "sat") return;
    Advance(now);
    // new_lower_bound refers to CP-SAT's internal minimization problem.
    // The reported interval is already in the user's objective direction.
    // Floating objectives use CP-SAT's scaled objective for both endpoints.
    const double p = info.best_objective_value;
    const double d = sense == "max" ? info.cur_objective_value_ub
                                    : info.cur_objective_value_lb;
    if (!first_solution_s || !std::isfinite(p) || !std::isfinite(d)) {
      gap = 1.0;
    } else if (p == d) {
      gap = 0.0;
    } else if (std::signbit(p) != std::signbit(d)) {
      gap = 1.0;
    } else {
      gap = std::abs(p - d) / std::max(std::abs(p), std::abs(d));
    }
  }
};
Progress progress;

template <typename T>
void PrintMetric(const char* name, std::optional<T> value) {
  std::cout << ",\"" << name << "\":";
  if (value && std::isfinite(*value)) std::cout << *value;
  else std::cout << "null";
}
}  // namespace

CpSolverResponse Run(const CpModelProto& original, Model* model) {
  convert_s = Elapsed(parsed);
  // The experiment compares CpModel defaults, without the MiniZinc
  // competition's portfolio or FZN-specific presets.
  *model->GetOrCreate<SatParameters>() = params;
  CHECK_EQ(ValidateInputCpModel(params, original), "");
  vars = original.variables_size();
  cts = original.constraints_size();
  digest = Digest(original);
  if (original.has_objective()) {
    sense = original.objective().scaling_factor() < 0 ? "max" : "min";
  } else if (original.has_floating_point_objective()) {
    sense = original.floating_point_objective().maximize() ? "max" : "min";
  } else {
    sense = "sat";
  }

  const CpModelProto* input = &original;
#ifndef NATIVE_LEX_ONLY
  CpModelProto modified;
  if (mode == "Ref" || mode == "RefNoSym" || mode == "Lex" || mode == "Fix" ||
      mode == "Adaptive") {
    const auto start = Clock::now();
    if (mode == "Adaptive") {
      stats = Adaptive(original, params, modified, options.trace);
    } else {
      modified = original;
      stats = Apply(modified, params, mode != "Lex", mode != "Fix", options);
    }
    if (stats.lex || stats.fixes) {
      CHECK_EQ(ValidateInputCpModel(params, modified), "");
      input = &modified;
    }
    ref_s = Elapsed(start);
  }
#endif
  // In a wall-budget run charge preprocessing to the candidate. In the
  // deterministic suite, the CP work limit is identical and ref_s is extra.
  if (params.has_max_time_in_seconds()) {
    model->GetOrCreate<SatParameters>()->set_max_time_in_seconds(
        std::max(0.0, params.max_time_in_seconds() - ref_s));
  }
  progress.scaled = input->has_floating_point_objective();
  auto* timer = model->GetOrCreate<WallTimer>();
  model->GetOrCreate<SharedResponseManager>()->AddStatusChangeCallback(
      [timer](const SolverStatusChangeInfo& info) { progress.Record(info, timer); });
  auto response = SolveCpModel(*input, model);
  CHECK_NE(response.status(), MODEL_INVALID) << response.solution_info();
  if (response.status() == OPTIMAL || response.status() == FEASIBLE) {
    CHECK_EQ(response.solution_size(), input->variables_size());
    response.mutable_solution()->Truncate(vars);
    CHECK(SolutionIsFeasible(original, response.solution()));
    if (sense != "sat") {
      const double score = original.has_objective()
          ? ScaleObjectiveValue(original.objective(),
                ComputeInnerObjective(original.objective(), response.solution()))
          : ComputeFloatObjectiveValue(original.floating_point_objective(), response.solution());
      CHECK_LE(std::abs(score - response.objective_value()), 1e-7);
    }
    checked = true;
  }
  // The manager also sends an empty placeholder when presolve fails.
  // Preserve a real zero-size presolved model only if its stats were logged.
  if (!presolved_model_logged) {
    progress.pre_vars.reset();
    progress.pre_cts.reset();
  }
  if (!checked) progress.first_solution_s.reset();
  if (sense != "sat" && response.status() != INFEASIBLE) {
    if (preloaded) gap_integral = response.gap_integral();
    if (!checked || progress.first_solution_s) {
      progress.Advance(response.wall_time());
      progress.pdi_s = progress.area;
    }
  }
  return response;
}

int Main(int argc, char** argv) {
  absl::InitializeLog();
  CHECK_GE(argc, 7) << "input mode seed workers deterministic_limit wall_limit";
  for (int i = 7; i < argc; ++i) {
    const std::string arg(argv[i]);
    if (arg == "--trace") options.trace = true;
    else if (arg == "--reverse") options.reverse = true;
    else if (arg == "--swaps-only") options.swaps_only = true;
    else if (arg == "--star" || arg == "--chain") options.order = arg.substr(2);
    else if (arg == "--no-sym") params.set_symmetry_level(0);
    else if (arg == "--no-lp") params.set_linearization_level(0);
    else if (arg == "--presolve") params.set_stop_after_presolve(true);
    else if (arg.starts_with("--depth=")) options.depth = std::stoi(arg.substr(8));
    else CHECK(false) << arg;
  }
  CHECK_GE(options.depth, 1);
  CHECK_LE(options.depth, 64);
  const std::filesystem::path file(argv[1]);
  mode = argv[2];
  bool valid = mode == "Baseline" || mode == "NoSym" || mode == "Level4" ||
               mode == "NativeLex" || mode == "Hybrid" ||
               mode == "Stabilizer" || mode == "RowColumn" ||
               mode == "Combined" || mode == "Auto";
#ifndef NATIVE_LEX_ONLY
  valid |= mode == "Ref" || mode == "RefNoSym" || mode == "Fix" ||
           mode == "Lex" || mode == "Adaptive";
#endif
  CHECK(valid) << mode;
  if (mode == "Level4") params.set_symmetry_level(4);
  if (mode == "NativeLex") params.set_adaptive_lex(SatParameters::ADAPTIVE_LEX_FIRST);
  if (mode == "Hybrid") params.set_adaptive_lex(SatParameters::ADAPTIVE_LEX_AFTER_ORBIT);
  if (mode == "Stabilizer") params.set_structural_symmetry(SatParameters::STABILIZER_FIXING);
  if (mode == "RowColumn") params.set_structural_symmetry(SatParameters::ROW_COLUMN_FIXING);
  if (mode == "Combined") params.set_structural_symmetry(SatParameters::COMBINED_FIXING);
  if (mode == "Auto") {
    params.set_structural_symmetry(SatParameters::AUTO_FIXING);
    params.set_adaptive_lex(SatParameters::ADAPTIVE_LEX_AFTER_ORBIT);
  }
  CHECK(mode == "Lex" || (!options.swaps_only && !options.reverse &&
                          options.order == "original" && options.depth == 8));
  params.set_random_seed(std::stoi(argv[3]));
  workers = std::stoi(argv[4]);
  if (workers) params.set_num_workers(workers);
  const double dt = std::stod(argv[5]), wall = std::stod(argv[6]);
  if (dt > 0) params.set_max_deterministic_time(dt);
  if (wall > 0) params.set_max_time_in_seconds(wall);
  params.set_log_search_progress(true);
  params.set_log_to_stdout(false);
  if (mode == "NoSym" || mode == "RefNoSym") params.set_symmetry_level(0);

  Model model;
  auto* logger = model.GetOrCreate<SolverLogger>();
  logger->AddInfoLoggingCallback(Log);
  logger->SetLogToStdOut(false);
  CpSolverResponse response;
  const auto start = Clock::now();
  if (file.extension() == ".fzn") {
    fz::Model fz_model(file.stem().string());
    CHECK(fz::ParseFlatzincFile(file.string(), &fz_model));
    parsed = Clock::now();
    ProcessFloatingPointOVariablesAndObjective(&fz_model);
    SolverLogger quiet;
    fz::FlatzincSatParameters config;
    config.number_of_threads = 1;
    response = SolveFzWithCpModelProto(fz_model, config, params, &model, &quiet);
  } else {
    CHECK(file.extension() == ".mps");
    auto mp = glop::MpsFileToMPModelProto(file.string());
    CHECK(mp.ok()) << mp.status();
    parsed = Clock::now();
    MPModelRequest request;
    *request.mutable_model() = std::move(*mp);
    request.set_solver_type(MPModelRequest::SAT_INTEGER_PROGRAMMING);
    *model.GetOrCreate<SatParameters>() = params;
    const auto result = BenchMipInternal(request, &model, &response, nullptr);
    CHECK(!digest.empty()) << "No CP model: " << result.status() << " " << result.status_str();
    if (checked) {
      MPModelProtoWrapper original(std::move(*request.mutable_model()), logger);
      CheckerOptions options;
      options.constraint_tolerance = params.mip_wanted_precision();
      const auto solution = absl::MakeConstSpan(result.variable_value());
      auto ok = operations_research::SolutionIsFeasible(original, solution, options);
      CHECK(ok.ok() && *ok) << ok.status();
      auto cost = GetTightObjectiveBounds(original, solution);
      CHECK(cost.ok()) << cost.status();
      const double inner = response.objective_value() * original.objective_scaling();
      CHECK_GE(inner, cost->first - 1e-7);
      CHECK_LE(inner, cost->second + 1e-7);
    }
  }
  parse_s = std::chrono::duration<double>(parsed - start).count();
  CHECK(!digest.empty()) << response.solution_info();
  struct rusage usage;
  CHECK_EQ(getrusage(RUSAGE_SELF, &usage), 0);
#ifdef __APPLE__
  const double rss = usage.ru_maxrss / 1048576.0;
#else
  const double rss = usage.ru_maxrss / 1024.0;
#endif
  // UNKNOWN has no incumbent. A zero-initialized bound with no search
  // evidence is ambiguous; keep the raw value but omit it from comparisons.
  bool bound = sense != "sat" && response.status() != INFEASIBLE &&
               (checked || response.best_objective_bound() != 0 ||
                response.num_branches() > 0);
  std::cout << std::setprecision(17) << std::boolalpha
            << "{\"version\":\"" << CpSatSolverVersion()
            << "\",\"proto_sha256\":\"" << digest
            << "\",\"status\":\"" << CpSolverStatus_Name(response.status())
            << "\",\"sense\":\"" << sense << "\",\"objective\":";
  if (checked && sense != "sat") std::cout << response.objective_value();
  else std::cout << "null";
  std::cout << ",\"bound\":";
  if (bound) std::cout << response.best_objective_bound();
  else std::cout << "null";
  PrintMetric("first_solution_s", progress.first_solution_s);
  PrintMetric("first_lp_bound", first_lp_bound);
  PrintMetric("root_lp_s", root_lp_s);
  PrintMetric("gap_integral", gap_integral);
  PrintMetric("pdi_s", progress.pdi_s);
  PrintMetric("pre_vars", progress.pre_vars);
  PrintMetric("pre_cts", progress.pre_cts);
  const bool combined = mode == "Combined" || mode == "Auto";
  std::cout << ",\"raw_bound\":" << response.best_objective_bound()
            << ",\"pdi_scaled\":" << progress.scaled
            << ",\"stabilizer_mode\":" << (mode == "Stabilizer" || combined)
            << ",\"row_column_mode\":" << (mode == "RowColumn" || combined)
            << ",\"adaptive_mode\":" << (mode == "Auto")
            << ",\"stab_rounds\":" << stab_rounds
            << ",\"stab_fixed\":" << stab_fixed
            << ",\"matrix_count\":" << matrix_count
            << ",\"matrix_rows\":" << matrix_rows
            << ",\"matrix_cols\":" << matrix_cols
            << ",\"matrix_fixed\":" << matrix_fixed
            << ",\"matrix_axes\":" << matrix_axes
            << ",\"structural_s\":" << structural_s
            << ",\"rounds_detail\":\"" << rounds_detail << "\""
            << ",\"checked\":" << checked << ",\"vars\":" << vars
            << ",\"cts\":" << cts << ",\"parse_s\":" << parse_s
            << ",\"convert_s\":" << convert_s << ",\"ref_s\":" << ref_s
            << ",\"builtin_s\":" << builtin_s << ",\"builtin_dt\":" << builtin_dt
            << ",\"builtin_gens\":" << builtin_gens << ",\"workers\":" << workers
            << ",\"native_s\":" << native_s << ",\"native_lex\":" << native_lex
            << ",\"adaptive_lex\":" << params.adaptive_lex()
            << ",\"symmetry_level\":" << params.symmetry_level()
            << ",\"dtime\":" << response.deterministic_time()
            << ",\"solve_s\":" << response.wall_time()
            << ",\"conflicts\":" << response.num_conflicts()
            << ",\"lp_iterations\":" << response.num_lp_iterations()
            << ",\"booleans\":" << response.num_booleans()
            << ",\"min_support\":" << stats.min_support
            << ",\"max_support\":" << stats.max_support
            << ",\"moved\":" << stats.moved
            << ",\"moved_integer\":" << stats.moved_integer
            << ",\"swaps\":" << stats.swaps
            << ",\"block_swaps\":" << stats.block_swaps
            << ",\"block_moved\":" << stats.block_moved
            << ",\"chain\":" << stats.chain
            << ",\"reordered\":" << stats.reordered
            << ",\"branches\":" << response.num_branches()
            << ",\"rss_mib\":" << rss << ",\"gens\":" << stats.gens
            << ",\"lex\":" << stats.lex << ",\"aux\":" << stats.aux
            << ",\"fixes\":" << stats.fixes << ",\"pinned\":" << stats.pinned
            << ",\"nodes\":" << stats.nodes << ",\"limited\":" << stats.limited
            << ",\"skipped_rows\":" << stats.skipped_rows
            << ",\"detect_s\":" << stats.detect_s
            << ",\"reason\":\"" << stats.reason << "\"}\n";
  return 0;
}
}  // namespace sat::satsuma_ref
}  // namespace operations_research

int main(int argc, char** argv) {
  return operations_research::sat::satsuma_ref::Main(argc, argv);
}
