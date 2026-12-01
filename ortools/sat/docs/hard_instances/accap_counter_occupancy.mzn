include "accap_counter_branch.mzn";

% Each Boolean is shared by every maximal active set containing this flight.
int: counters = demand_peak + extra_counters;
set of int: COUNTER = 1..counters;
int: minimum_occupancy_load;
set of int: OCCUPANCY_TIMES =
    {t | t in Maximal where sum(f in active[t])(cNum[f]) >= minimum_occupancy_load};
set of int: OCCUPANCY_FLIGHTS = {f | t in OCCUPANCY_TIMES, f in active[t]};
array[COUNTER, FLIGHT] of var bool: uses_counter = array2d(COUNTER, FLIGHT, [
    if f in OCCUPANCY_FLIGHTS then yCoor[f] <= i /\ i < yCoor[f] + cNum[f]
    else false endif | i in COUNTER, f in FLIGHT]);

constraint forall(t in OCCUPANCY_TIMES, i in COUNTER)(
    let {var int: use = sum(f in active[t])(bool2int(uses_counter[i,f]))} in
    if sum(f in active[t])(cNum[f]) = counters then use = 1 else use <= 1 endif
);

% Link the per-counter view to the airline band as well as the flight start.
constraint forall(a in AIRLINE, i in COUNTER)(
    exists(f in FA[a] intersect OCCUPANCY_FLIGHTS)(uses_counter[i,f]) ->
        (first_counter[a] <= i /\ i <= first_counter[a] + S[a])
);
