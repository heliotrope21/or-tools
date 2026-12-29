# The isolated runner adds two bits and preserves the original proto.
include("${CMAKE_CURRENT_LIST_DIR}/../coloring_chain/bench.cmake")
function(packing_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" orig)
  string(REPLACE "CHECK_LE(mask, 1023);" [=[CHECK_LE(mask, 4095);
      params.set_use_packing_symmetry(mask & 1024);
      params.set_use_packing_bounds(mask & 2048);]=] cli "${orig}")
  string(REPLACE "int graph_scans = 0;" [=[int graph_scans = 0;
int pa_kind = 0, pa_group = 0, pa_sym = 0, pa_bounds = 0, pa_match = 0;
int pa_nodes = 0, pa_skipped = 0, pa_early = 0;
long long pa_basic = 0, pa_bound = 0;
double pa_time = 0, pa_dt = 0;
std::string pa_price;]=] vars "${cli}")
  string(REPLACE [=[if (line.starts_with("[ColoringGraph]"))]=]
                 [=[if (line.starts_with("[PackingAssignment]")) {
    CHECK_EQ(pa_kind, 0);
    const std::string msg(line);
    CHECK_EQ(std::sscanf(msg.c_str(), "[PackingAssignment] kind=%d groups=%d sym=%d bounds=%d basic=%lld target=%lld match=%d nodes=%d skipped=%d early=%d time=%lf dtime=%lf",
                         &pa_kind, &pa_group, &pa_sym, &pa_bounds, &pa_basic, &pa_bound, &pa_match, &pa_nodes, &pa_skipped, &pa_early, &pa_time, &pa_dt), 12);
    const auto pos = msg.find(" prices=");
    CHECK_NE(pos, std::string::npos);
    pa_price = msg.substr(pos + 8);
  }
  if (line.starts_with("[ColoringGraph]"))]=] trace "${vars}")
  string(REPLACE [=[<< ",\"scans\":"]=] [=[<< ",\"pa_kind\":" << pa_kind << ",\"pa_group\":" << pa_group
            << ",\"pa_sym\":" << pa_sym << ",\"pa_bounds\":" << pa_bounds << ",\"pa_match\":" << pa_match
            << ",\"pa_basic\":" << pa_basic << ",\"pa_strong\":" << pa_bound << ",\"pa_bound\":" << pa_bound
            << ",\"pa_nodes\":" << pa_nodes << ",\"pa_skipped\":" << pa_skipped << ",\"pa_early\":" << pa_early
            << ",\"pa_time\":" << pa_time << ",\"pa_dt\":" << pa_dt << ",\"pa_price\":[" << pa_price << "]"
            << ",\"scans\":"]=] output "${trace}")
  if(cli STREQUAL orig OR cli STREQUAL vars OR vars STREQUAL trace OR trace STREQUAL output)
    message(FATAL_ERROR "Incompatible runner")
  endif()
  file(WRITE "${runner}" "${output}")
endfunction()
cmake_language(DEFER CALL packing_runner)
