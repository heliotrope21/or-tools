include "accap_conditional_projected.mzn";

int: extra_counters;
constraint assert(extra_counters in 0..1, "Expected one of the two improvement branches");
constraint D = demand_peak + extra_counters;

% With no spare peak counter, each counter is used by exactly one flight.
int: peak_time = min(t in Maximal where sum(f in active[t])(cNum[f]) = demand_peak)(t);
constraint if extra_counters = 0 then
    forall(counter in 1..demand_peak)(
        sum(f in active[peak_time])(
            bool2int(yCoor[f] <= counter /\ counter < yCoor[f] + cNum[f])) = 1
    )
else true endif;
