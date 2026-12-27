include("${CMAKE_CURRENT_LIST_DIR}/h.cmake")
function(forced_primal)
  set(src "${PROJECT_SOURCE_DIR}/ortools/sat/coloring_cuts.cc")
  set(out "${CMAKE_CURRENT_BINARY_DIR}/coloring_primal.cc")
  set(script "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/instrument.py")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${src}" "${script}")
  find_program(COLOR_PYTHON python3 REQUIRED)
  execute_process(COMMAND "${COLOR_PYTHON}" -B "${script}" "${src}" "${out}"
                  COMMAND_ERROR_IS_FATAL ANY)
  set_source_files_properties("${src}" TARGET_DIRECTORY ortools_sat
                              PROPERTIES HEADER_FILE_ONLY TRUE)
  target_sources(ortools_sat PRIVATE "${out}")
endfunction()
cmake_language(DEFER CALL forced_primal)
