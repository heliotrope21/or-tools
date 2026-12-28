# Extend only the measurement CLI. The heuristic lives in the native solver.
include("${CMAKE_CURRENT_LIST_DIR}/../forced_bound/h.cmake")
function(primal_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" original)
  string(REPLACE "CHECK_LE(mask, 15);" [=[CHECK_LE(mask, 31);
      params.set_use_coloring_primal_heuristic(mask & 16);]=] cli "${original}")
  string(REPLACE "void Log(const std::string& line) {" [=[
double primal_seconds = 0, primal_dt = 0;
void Log(const std::string& line) {
  if (line.starts_with("[ColoringPrimal]")) {
    CHECK_EQ(std::sscanf(line.c_str(), "[ColoringPrimal] time=%lf dtime=%lf",
                         &primal_seconds, &primal_dt), 2);
  }]=] trace "${cli}")
  string(REPLACE [=[<< ",\"adaptive_lex\":"]=] [=[<< ",\"early\":" << (response.solution_info() == "coloring_primal")
            << ",\"primal_s\":" << primal_seconds << ",\"primal_dt\":" << primal_dt
            << ",\"adaptive_lex\":"]=] output "${trace}")
  if(cli STREQUAL original OR trace STREQUAL cli OR output STREQUAL trace)
    message(FATAL_ERROR "Unexpected runner version")
  endif()
  file(WRITE "${runner}" "${output}")
endfunction()
cmake_language(DEFER CALL primal_runner)
