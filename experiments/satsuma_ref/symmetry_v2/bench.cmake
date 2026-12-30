# The solver uses the normal CP-SAT sources, without the legacy G overlay.
include("${CMAKE_CURRENT_LIST_DIR}/../inject.cmake")
function(symmetry_v2_runner)
  set(input "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../runner.cc")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${input}")
  file(READ "${input}" base)
  string(REPLACE [=[if (arg == "--trace")]=] [=[if (arg.starts_with("--color=")) {
      const int mask = std::stoi(arg.substr(8));
      CHECK_GE(mask, 0);
      CHECK_LE(mask, 10);
      CHECK_NE(mask & 3, 3);
      if (mask & 1) params.set_adaptive_lex(SatParameters::ADAPTIVE_LEX_AFTER_ORBIT);
      if (mask & 2) params.set_adaptive_lex(SatParameters::ADAPTIVE_LEX_V2);
      if (mask & 4) params.set_structural_symmetry(SatParameters::AUTO_FIXING);
      if (mask & 8) params.set_structural_symmetry(SatParameters::AUTO_FIXING_V2);
    } else if (arg == "--trace")]=] cli "${base}")
  string(REPLACE [=[<< ",\"adaptive_lex\":" << params.adaptive_lex()]=] [=[<< ",\"adaptive_lex\":" << params.adaptive_lex()
            << ",\"structural_symmetry\":" << params.structural_symmetry()
            << ",\"random_seed\":" << params.random_seed()]=] code "${cli}")
  string(REPLACE "CHECK(valid) << mode;" [=[CHECK(valid) << mode;
  params.set_log_symmetry_diagnostics(options.trace);]=] final "${code}")
  if(cli STREQUAL base OR code STREQUAL cli OR final STREQUAL code)
    message(FATAL_ERROR "Unexpected native runner format")
  endif()
  set(src "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(WRITE "${src}" "${final}")
  add_executable(holdout_runner "${src}")
  target_include_directories(holdout_runner PRIVATE "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/..")
  target_compile_definitions(holdout_runner PRIVATE NATIVE_LEX_ONLY)
  target_link_libraries(holdout_runner PRIVATE lex_converters)
endfunction()
cmake_language(DEFER CALL symmetry_v2_runner)
