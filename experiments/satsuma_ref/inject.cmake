# Loaded only with -DCMAKE_PROJECT_ortools_INCLUDE=<absolute path>/inject.cmake.
# Defer until the upstream targets (and their transitive dependencies) exist.
function(satsuma_targets)
  include("${CMAKE_CURRENT_FUNCTION_LIST_DIR}/CMakeLists.txt")
endfunction()
cmake_language(DEFER CALL satsuma_targets)
