# Optional experiment G. Overlay just the alternative selection logic in a
# build-directory copy. The six reference arms keep their original sources.
include("${CMAKE_CURRENT_LIST_DIR}/inject.cmake")
function(satsuma_fallback)
  set(src "${PROJECT_SOURCE_DIR}/ortools/sat/cp_model_symmetries.cc")
  set(delta "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/fallback.patch")
  set(output "${CMAKE_CURRENT_BINARY_DIR}/symmetries_with_fallback.cc")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${src}" "${delta}")
  find_program(PATCH_EXECUTABLE patch REQUIRED)
  execute_process(COMMAND "${PATCH_EXECUTABLE}" -s -f -F 0 -o "${output}" "${src}" "${delta}"
                  COMMAND_ERROR_IS_FATAL ANY)
  set_source_files_properties("${src}" TARGET_DIRECTORY ortools_sat
                              PROPERTIES HEADER_FILE_ONLY TRUE)
  target_sources(ortools_sat PRIVATE "${output}")
endfunction()
cmake_language(DEFER CALL satsuma_fallback)
