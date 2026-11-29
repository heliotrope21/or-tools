include "accap_counter_branch.mzn";

int: cycle_counters;
int: repair_mode;
bool: has_repair;
set of int: small_repair;
array[int, 1..2] of int: reference_order;
set of int: ORDER = index_set_1of2(reference_order);
array[int] of set of int: order_cycles;
array[index_set(order_cycles)] of set of int: slack_cycle_airlines;

constraint assert(upper = lower + 2 /\ cycle_counters = demand_peak + extra_counters,
    "The cycle cuts require the verified two-point gap and matching counter count");
constraint assert(repair_mode in 0..2, "Expected an unrestricted, flight, or airline neighborhood");

array[ORDER] of var bool: kept = [
    yCoor[reference_order[k,1]] + cNum[reference_order[k,1]] <= yCoor[reference_order[k,2]]
    | k in ORDER];
constraint forall(k in index_set(order_cycles))(
    exists(i in order_cycles[k])(not kept[i]) \/
    exists(a in slack_cycle_airlines[k])(not tight[a])
);

% The optional neighborhood is a feasibility heuristic. The unrestricted
% model is used for bounding the original counter branch.
set of int: repair_flights = {reference_order[i,j] | i in small_repair, j in 1..2};
set of int: movable = if repair_mode = 2 then
    {f | a in AIRLINE where card(FA[a] intersect repair_flights) > 0, f in FA[a]}
else repair_flights endif;
constraint if repair_mode > 0 then
    assert(has_repair, "No orientation neighborhood was available") /\
    forall(i in ORDER where
        not (reference_order[i,1] in movable) /\ not (reference_order[i,2] in movable))
        (kept[i])
else true endif;
