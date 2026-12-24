# Extend the benchmark executable in the build tree only.
include("${CMAKE_CURRENT_LIST_DIR}/../holdout/holdout.cmake")
function(native_cuts_cli)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" original)
  string(REPLACE "if (arg == \"--strong\") strong = true;" [=[
    if (arg.starts_with("--color=")) {
      const int mask = std::stoi(arg.substr(8));
      CHECK_GE(mask, 0);
      CHECK_LE(mask, 7);
      params.set_add_coloring_clique_cuts(mask & 1);
      params.set_add_coloring_odd_cycle_cuts(mask & 2);
      params.set_add_coloring_lower_bound(mask & 4);
    }]=] extended "${original}")
  if(extended STREQUAL original)
    message(FATAL_ERROR "Runner argument parser changed")
  endif()
  file(WRITE "${runner}" "${extended}")
endfunction()
cmake_language(DEFER CALL native_cuts_cli)
