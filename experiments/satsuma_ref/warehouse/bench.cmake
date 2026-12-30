# Instrument just the experimental runner. Keep the original CP model intact.
include("${CMAKE_CURRENT_LIST_DIR}/../packing_expand/bench.cmake")
function(warehouse_runner)
  set(runner "${CMAKE_CURRENT_BINARY_DIR}/holdout_runner.cc")
  file(READ "${runner}" old)
  string(REPLACE "CHECK_LE(mask, 32767);" [=[CHECK_LE(mask, 262143);
      params.set_use_gcc_symmetry(mask & 131072);
      params.set_use_warehouse_bounds(mask & 32768);
      params.set_use_gcc_assignment(mask & 65536);]=] cli "${old}")
  string(REPLACE "std::string pa_price;" [=[std::string pa_price;
int wh_n = 0, wh_m = 0, wh_fees = 0, wh_bounds = 0, wh_solve = 0;
int wh_tried = 0, wh_complete = 0, wh_early = 0;
long long wh_basic = 0, wh_cover = 0, wh_dual = 0, wh_bound = 0, wh_exact = 0;
double wh_time = 0, wh_dt = 0;
std::string wh_choice;]=] vars "${cli}")
  string(REPLACE "std::string wh_choice;" [=[std::string wh_choice;
int wh_groups = 0, wh_rows = 0, wh_rounds = 0;
long long wh_common = 0, wh_price = 0;
long long wh_masks = 0, wh_slots = 0;]=] vars "${vars}")
  string(REPLACE [=[if (line.starts_with("[PackingExtra]"))]=]
                 [=[if (line.starts_with("[WarehousePricing]")) {
    CHECK_EQ(std::sscanf(std::string(line).c_str(), "[WarehousePricing] rows=%d rounds=%d common=%lld price=%lld", &wh_rows, &wh_rounds, &wh_common, &wh_price), 4);
  }
  if (line.starts_with("[WarehouseSymmetry]")) {
    CHECK_EQ(std::sscanf(std::string(line).c_str(), "[WarehouseSymmetry] groups=%d masks=%lld slots=%lld", &wh_groups, &wh_masks, &wh_slots), 3);
  }
  if (line.starts_with("[Warehouse]")) {
    CHECK_EQ(wh_n, 0);
    std::string msg(line);
    CHECK_EQ(std::sscanf(msg.c_str(), "[Warehouse] n=%d m=%d fees=%d bounds=%d solve=%d basic=%lld cover=%lld dual=%lld bound=%lld tried=%d complete=%d exact=%lld early=%d time=%lf dtime=%lf",
                           &wh_n, &wh_m, &wh_fees, &wh_bounds, &wh_solve, &wh_basic, &wh_cover,
                           &wh_dual, &wh_bound, &wh_tried, &wh_complete, &wh_exact, &wh_early,
                           &wh_time, &wh_dt), 15);
    const auto pos = msg.find(" choice=");
    CHECK_NE(pos, std::string::npos);
    wh_choice = msg.substr(pos + 8);
  }
  if (line.starts_with("[PackingExtra]"))]=] trace "${vars}")
  string(REPLACE [=[<< ",\"px_norm\":"]=] [=[<< ",\"wh_n\":" << wh_n << ",\"wh_m\":" << wh_m
          << ",\"wh_groups\":" << wh_groups << ",\"wh_masks\":" << wh_masks << ",\"wh_slots\":" << wh_slots
          << ",\"wh_rows\":" << wh_rows << ",\"wh_rounds\":" << wh_rounds << ",\"wh_common\":" << wh_common << ",\"wh_price\":" << wh_price
          << ",\"wh_fees\":" << wh_fees << ",\"wh_bounds\":" << wh_bounds << ",\"wh_solve\":" << wh_solve
          << ",\"wh_basic\":" << wh_basic << ",\"wh_cover\":" << wh_cover << ",\"wh_dual\":" << wh_dual
          << ",\"wh_bound\":" << wh_bound << ",\"wh_tried\":" << wh_tried << ",\"wh_complete\":" << wh_complete
          << ",\"wh_exact\":" << wh_exact << ",\"wh_early\":" << wh_early << ",\"wh_time\":" << wh_time
          << ",\"wh_dt\":" << wh_dt << ",\"wh_choice\":[" << wh_choice << "]"
          << ",\"px_norm\":"]=] output "${trace}")
  string(REPLACE [=[response = SolveFzWithCpModelProto(fz_model, config, params, &model, &quiet);]=]
                 [=[response = SolveFzWithCpModelProto(fz_model, config, params, &model, &quiet);
    if (checked && vars < 10000) {
      std::cerr << "WITNESS";
      for (int i = 0; i < response.solution_size(); ++i) {
        if (response.solution(i)) std::cerr << " " << i << "=" << response.solution(i);
      }
      std::cerr << "\n";
    }]=] final "${output}")
  if(cli STREQUAL old OR cli STREQUAL vars OR vars STREQUAL trace OR trace STREQUAL output OR final STREQUAL output)
    message(FATAL_ERROR "Unexpected runner format")
  endif()
  file(WRITE "${runner}" "${final}")
endfunction()
cmake_language(DEFER CALL warehouse_runner)
