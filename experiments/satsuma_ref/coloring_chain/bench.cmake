# Instrument the experiment runner only. Bits 8 and 9 are independent.
include("${CMAKE_CURRENT_LIST_DIR}/../coloring_retry/bench.cmake")
function(chain_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" orig)
  string(REPLACE "CHECK_LE(mask, 255);" [=[CHECK_LE(mask, 1023);
      params.set_use_coloring_kempe(mask & 256);
      params.set_add_coloring_search_bound(mask & 512);]=] cli "${orig}")
  string(REPLACE "retry_level(mask >> 6);" "retry_level((mask >> 6) & 3);" mode "${cli}")
  string(REPLACE "int graph_scans = 0;" [=[int graph_scans = 0;
int ktries = 0, kswaps = 0, kwinner = 0;
int initial = 0, lower = 0, nodes = 0, found = 0;
double ktime = 0, kdt = 0, btime = 0, bdt = 0;]=] vars "${mode}")
  string(REPLACE [=[if (line.starts_with("[ColoringGraph]"))]=]
                 [=[if (line.starts_with("[ColoringKempe]")) {
    CHECK_EQ(std::sscanf(line.c_str(), "[ColoringKempe] tries=%d swaps=%d winner=%d time=%lf dtime=%lf",
                         &ktries, &kswaps, &kwinner, &ktime, &kdt), 5);
  }
  if (line.starts_with("[ColoringBound]")) {
    CHECK_EQ(std::sscanf(line.c_str(), "[ColoringBound] seed=%d lower=%d nodes=%d found=%d time=%lf dtime=%lf",
                         &initial, &lower, &nodes, &found, &btime, &bdt), 6);
  }
  if (line.starts_with("[ColoringGraph]"))]=] trace "${vars}")
  string(REPLACE [=[<< ",\"scans\":"]=] [=[<< ",\"ktries\":" << ktries << ",\"kswaps\":" << kswaps
            << ",\"kwinner\":" << kwinner << ",\"ktime\":" << ktime << ",\"kdt\":" << kdt
            << ",\"initial\":" << initial << ",\"lower\":" << lower << ",\"bound_nodes\":" << nodes
            << ",\"found\":" << found << ",\"btime\":" << btime << ",\"bdt\":" << bdt
            << ",\"scans\":"]=] output "${trace}")
  if(cli STREQUAL orig OR mode STREQUAL cli OR mode STREQUAL vars OR vars STREQUAL trace OR trace STREQUAL output)
    message(FATAL_ERROR "Incompatible runner")
  endif()
  file(WRITE "${runner}" "${output}")
endfunction()
cmake_language(DEFER CALL chain_runner)
