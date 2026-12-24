# Run after the normal LP instrumentation and the frozen candidate G patch.
include("${CMAKE_CURRENT_LIST_DIR}/../fallback.cmake")
function(satsuma_holdout)
  set(h "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
               "${h}/../runner.cc" "${h}/instrument.py")
  find_program(HOLDOUT_PYTHON python3 REQUIRED)
  execute_process(COMMAND "${HOLDOUT_PYTHON}" -B "${h}/instrument.py"
                          "${CMAKE_CURRENT_BINARY_DIR}"
                  COMMAND_ERROR_IS_FATAL ANY)
  add_executable(holdout_runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  target_include_directories(holdout_runner PRIVATE "${h}" "${h}/..")
  target_compile_definitions(holdout_runner PRIVATE NATIVE_LEX_ONLY)
  target_link_libraries(holdout_runner PRIVATE lex_converters)
  add_executable(holdout_lp "${h}/relax.cc")
  target_link_libraries(holdout_lp PRIVATE ortools)
endfunction()
cmake_language(DEFER CALL satsuma_holdout)
