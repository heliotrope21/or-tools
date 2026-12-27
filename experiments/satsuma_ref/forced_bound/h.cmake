# Extend only the isolated runner, with the same original model in every arm.
include("${CMAKE_CURRENT_LIST_DIR}/../native_cuts/cuts.cmake")
function(forced_bound_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" original)
  string(REPLACE "CHECK_LE(mask, 7);" [=[CHECK_LE(mask, 15);
      params.set_add_coloring_forced_bound(mask & 8);]=] extended "${original}")
  if(extended STREQUAL original)
    message(FATAL_ERROR "Unexpected coloring CLI")
  endif()
  file(WRITE "${runner}" "${extended}")
endfunction()
cmake_language(DEFER CALL forced_bound_runner)
