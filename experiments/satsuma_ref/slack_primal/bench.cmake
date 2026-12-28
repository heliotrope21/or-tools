# Add the slack switch and count graph scans in the isolated measurement CLI.
include("${CMAKE_CURRENT_LIST_DIR}/../native_primal/bench.cmake")
function(slack_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" orig)
  string(REPLACE "CHECK_LE(mask, 31);" [=[CHECK_LE(mask, 63);
      params.set_use_coloring_primal_with_slack(mask & 32);]=] cli "${orig}")
  string(REPLACE "double primal_seconds = 0, primal_dt = 0;" [=[int graph_scans = 0;
double primal_seconds = 0, primal_dt = 0;]=] vars "${cli}")
  string(REPLACE [=[if (line.starts_with("[ColoringPrimal]"))]=]
                 [=[if (line.starts_with("[ColoringGraph]")) ++graph_scans;
  if (line.starts_with("[ColoringPrimal]"))]=] trace "${vars}")
  string(REPLACE [=[<< ",\"early\":"]=] [=[<< ",\"scans\":" << graph_scans
            << ",\"early\":"]=] output "${trace}")
  if(cli STREQUAL orig OR cli STREQUAL vars OR vars STREQUAL trace OR trace STREQUAL output)
    message(FATAL_ERROR "Unexpected holdout runner")
  endif()
  file(WRITE "${runner}" "${output}")
endfunction()
cmake_language(DEFER CALL slack_runner)
