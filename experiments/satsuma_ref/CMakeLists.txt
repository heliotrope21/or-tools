if(NOT TARGET ortools)
  message(FATAL_ERROR "Configure from the repository root with inject.cmake")
endif()
# The native converters have no public export-to-CpModel API. Adapt build-tree
# copies at their unique solve sites. Refuse source drift instead of silently
# comparing a native solve with a run that missed the adapter.
function(adapt file before after)
  set(src "${PROJECT_SOURCE_DIR}/ortools/${file}.cc")
  set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${src}")
  file(READ "${src}" code)
  string(FIND "${code}" "${before}" pos)
  string(FIND "${code}" "${before}" last REVERSE)
  if(pos EQUAL -1 OR NOT pos EQUAL last)
    message(FATAL_ERROR "Unexpected solve site in ${src}")
  endif()
  string(REPLACE "${before}" "${after}" code "${code}")
  get_filename_component(name "${src}" NAME)
  if(NOT file STREQUAL "sat/linear_programming_constraint")
    string(PREPEND code "#include \"reference.h\"\n")
  endif()
  file(CONFIGURE OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/${name}"
       CONTENT "@code@" @ONLY)
endfunction()

# Instrument only this isolated benchmark build. Report the first relaxation
# if it is optimal at the root and represents the full global objective.
# A CP propagation event or a partial LP must not be reported as a root LP.
adapt(sat/linear_programming_constraint
      "lp_at_optimal_ = status.Is<glop::SolveStatus::Optimal>();"
      [=[lp_at_optimal_ = status.Is<glop::SolveStatus::Optimal>();
  if (num_solves_ == 1 && lp_at_optimal_ && objective_is_defined_ &&
      objective_definition_->objective_var == objective_cp_ &&
      trail_->CurrentDecisionLevel() == 0 && parameters_.num_workers() == 1) {
    shared_response_manager_->LogMessage(
        "RootLP", absl::StrFormat("%.17g", objective_definition_->ScaleObjective(
                                              simplex_.GetObjectiveValue())));
  }]=])
set_source_files_properties(
  "${PROJECT_SOURCE_DIR}/ortools/sat/linear_programming_constraint.cc"
  TARGET_DIRECTORY ortools_sat PROPERTIES HEADER_FILE_ONLY TRUE)
target_sources(ortools_sat PRIVATE
  "${CMAKE_CURRENT_BINARY_DIR}/linear_programming_constraint.cc")

adapt(flatzinc/cp_model_fz_solver "SolveCpModel(m.proto, sat_model)"
      "satsuma_ref::Run(m.proto, sat_model)")
adapt(linear_solver/proto_solver/sat_proto_solver "sat::SolveCpModel(cp_model, sat_model)"
      "sat::satsuma_ref::Run(cp_model, sat_model)")
# Avoid exporting a second definition of the library's MIP entry points.
set_source_files_properties("${CMAKE_CURRENT_BINARY_DIR}/sat_proto_solver.cc"
  PROPERTIES COMPILE_DEFINITIONS
  "SatSolveProtoInternal=BenchMipInternal;SatSolveProto=BenchMip;SatSolverVersion=BenchVersion")

add_library(lex_converters OBJECT
  "${CMAKE_CURRENT_BINARY_DIR}/sat_proto_solver.cc"
  "${CMAKE_CURRENT_BINARY_DIR}/cp_model_fz_solver.cc"
  "${PROJECT_SOURCE_DIR}/ortools/flatzinc/checker.cc"
  "${PROJECT_SOURCE_DIR}/ortools/flatzinc/model.cc"
  "${PROJECT_SOURCE_DIR}/ortools/flatzinc/parser.cc"
  "${PROJECT_SOURCE_DIR}/ortools/flatzinc/lexer.cc")
target_link_libraries(lex_converters PUBLIC ortools)
target_include_directories(lex_converters PUBLIC "${CMAKE_CURRENT_LIST_DIR}")
if(NOT APPLE)
  find_package(OpenSSL REQUIRED)
  target_link_libraries(lex_converters PUBLIC OpenSSL::Crypto)
endif()

add_executable(native_runner "${CMAKE_CURRENT_LIST_DIR}/runner.cc")
target_compile_definitions(native_runner PRIVATE NATIVE_LEX_ONLY)
target_link_libraries(native_runner PRIVATE lex_converters)

# Only the external comparison arm needs dejavu.
if(EXISTS "${DEJAVU_DIR}/dejavu.h")
  add_library(ref_strategy STATIC "${CMAKE_CURRENT_LIST_DIR}/reference.cc")
  target_link_libraries(ref_strategy PUBLIC ortools)
  target_include_directories(ref_strategy PUBLIC "${CMAKE_CURRENT_LIST_DIR}")
  target_include_directories(ref_strategy SYSTEM PRIVATE "${DEJAVU_DIR}")
  add_executable(ref_check "${CMAKE_CURRENT_LIST_DIR}/check.cc")
  target_link_libraries(ref_check PRIVATE ref_strategy)
  add_executable(ref_runner "${CMAKE_CURRENT_LIST_DIR}/runner.cc")
  target_link_libraries(ref_runner PRIVATE lex_converters ref_strategy)
endif()
