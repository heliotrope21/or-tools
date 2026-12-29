# Extend the isolated runner. No change to the solver input or defaults.
include("${CMAKE_CURRENT_LIST_DIR}/../packing_assignment/bench.cmake")
function(expanded_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" original)
  string(REPLACE "CHECK_LE(mask, 4095);" [=[CHECK_LE(mask, 32767);
      params.set_use_packing_extended_recognition(mask & 4096);
      params.set_use_packing_repair(mask & 8192);
      params.set_use_adaptive_assignment_bounds(mask & 16384);]=] cli "${original}")
  string(REPLACE "std::string pa_price;" [=[std::string pa_price;
int px_norm = 0, px_tries = 0, px_moves = 0, px_repaired = 0;
int px_rounds = 0, px_slots = 0, px_skip = 0;
long long px_cap = 0;]=] vars "${cli}")
  string(REPLACE [=[if (line.starts_with("[PackingAssignment]"))]=]
                 [=[if (line.starts_with("[PackingExtra]")) {
    CHECK_EQ(std::sscanf(std::string(line).c_str(), "[PackingExtra] norm=%d tries=%d moves=%d repaired=%d rounds=%d slots=%d skip=%d cap=%lld",
                        &px_norm, &px_tries, &px_moves, &px_repaired,
                        &px_rounds, &px_slots, &px_skip, &px_cap), 8);
  }
  if (line.starts_with("[PackingAssignment]"))]=] trace "${vars}")
  string(REPLACE [=[<< ",\"pa_kind\":"]=] [=[<< ",\"px_norm\":" << px_norm << ",\"px_tries\":" << px_tries
            << ",\"px_moves\":" << px_moves << ",\"px_repaired\":" << px_repaired
            << ",\"px_rounds\":" << px_rounds << ",\"px_slots\":" << px_slots
            << ",\"px_skip\":" << px_skip << ",\"px_cap\":" << px_cap
            << ",\"pa_kind\":"]=] output "${trace}")
  if(cli STREQUAL original OR cli STREQUAL vars OR vars STREQUAL trace OR trace STREQUAL output)
    message(FATAL_ERROR "Incompatible packing runner")
  endif()
  file(WRITE "${runner}" "${output}")
endfunction()
cmake_language(DEFER CALL expanded_runner)
