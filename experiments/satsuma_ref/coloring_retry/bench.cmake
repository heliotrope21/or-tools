# Experiment-only CLI and counters. The actual heuristic is in CP-SAT.
include("${CMAKE_CURRENT_LIST_DIR}/../slack_primal/bench.cmake")
function(retry_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" orig)
  string(REPLACE "CHECK_LE(mask, 63);" [=[CHECK_LE(mask, 255);
      params.set_coloring_primal_retry_level(mask >> 6);]=] cli "${orig}")
  string(REPLACE "int graph_scans = 0;" [=[int graph_scans = 0;
int retries = 0, repairs = 0, winning_start = 0;
double retry_dt = 0, retry_s = 0;]=] vars "${cli}")
  string(REPLACE [=[if (line.starts_with("[ColoringGraph]"))]=]
                 [=[if (line.starts_with("[ColoringRetry]")) {
    CHECK_EQ(std::sscanf(line.c_str(), "[ColoringRetry] tries=%d repairs=%d winner=%d time=%lf dtime=%lf",
                         &retries, &repairs, &winning_start, &retry_s, &retry_dt), 5);
  }
  if (line.starts_with("[ColoringGraph]"))]=] trace "${vars}")
  string(REPLACE [=[<< ",\"scans\":"]=] [=[<< ",\"tries\":" << retries << ",\"repairs\":" << repairs
            << ",\"winner\":" << winning_start << ",\"retry_dt\":" << retry_dt
            << ",\"retry_s\":" << retry_s << ",\"scans\":"]=] output "${trace}")
  if(cli STREQUAL orig OR cli STREQUAL vars OR vars STREQUAL trace OR trace STREQUAL output)
    message(FATAL_ERROR "Incompatible runner")
  endif()
  file(WRITE "${runner}" "${output}")
endfunction()
cmake_language(DEFER CALL retry_runner)
