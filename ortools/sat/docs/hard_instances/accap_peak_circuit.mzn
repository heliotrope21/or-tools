include "accap_order_cycle_model.mzn";
include "circuit.mzn";

% The busiest moment fills the branch's counters, after adding a unit hole
% in the branch with one spare counter. Node 1 joins the end to the start.
array[int] of int: peak_flights = [f | f in active[peak_time]];
int: peak_flight_count = length(peak_flights);
set of int: PEAK_NODE = 1..(1 + peak_flight_count + extra_counters);
int: peak_width = demand_peak + extra_counters;
array[PEAK_NODE] of int: width =
    [0] ++ [cNum[f] | f in peak_flights] ++ [1 | j in 1..extra_counters];
array[PEAK_NODE] of var PEAK_NODE: next;
array[PEAK_NODE] of var 1..peak_width: begin_counter;

constraint circuit(next);
constraint begin_counter[1] = 1 /\ begin_counter[next[1]] = 1;
constraint forall(i in index_set(peak_flights))(
    begin_counter[i + 1] = yCoor[peak_flights[i]]
);
constraint forall(i in PEAK_NODE where i > 1)(
    begin_counter[i] + width[i] = begin_counter[next[i]] + peak_width * bool2int(next[i] = 1)
);
