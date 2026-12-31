# Reuse the same native runner and converters as the symmetry 2.0 screen.
include("${CMAKE_CURRENT_LIST_DIR}/../symmetry_v2/bench.cmake")
function(enable_lex_v3)
  set(src "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${src}" base)
  string(REPLACE "CHECK_LE(mask, 10);" [=[CHECK_LE(mask, 40);
      if (mask & 16) {
        CHECK_EQ(mask & 7, 0);
        params.set_adaptive_lex(SatParameters::ADAPTIVE_LEX_V3);
      }
      if (mask & 32) {
        CHECK_EQ(mask & 23, 0);
        params.set_adaptive_lex(SatParameters::ADAPTIVE_LEX_V3_WITH_OBJECTIVE);
      }]=] code "${base}")
  if(code STREQUAL base)
    message(FATAL_ERROR "Unexpected symmetry runner")
  endif()
  file(WRITE "${src}" "${code}")
endfunction()
cmake_language(DEFER CALL enable_lex_v3)
