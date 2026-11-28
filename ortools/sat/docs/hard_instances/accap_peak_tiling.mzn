include "accap_cliques.mzn";

% Test the global lower bound. Every airline must attain its individual
% minimum spread, and the peak time uses every available counter.
constraint objective = lower;
array[FLIGHT] of var 0..max(spread_lower): local_counter;
constraint forall(a in AIRLINE)(
    first_counter[a] = min(f in FA[a])(yCoor[f]) /\
    forall(f in FA[a])(
        yCoor[f] = first_counter[a] + local_counter[f] /\
        local_counter[f] + cNum[f] <= spread_lower[a]+1)
);

int: peak_time = min(t in Maximal where sum(f in active[t])(cNum[f]) = demand_peak)(t);
constraint forall(counter in 1..demand_peak)(
    sum(f in active[peak_time])(
        bool2int(yCoor[f] <= counter /\ counter < yCoor[f]+cNum[f])) = 1
);

% At an airline's own peak, the active flights occupy the entire band.
constraint forall(t in Maximal, a in AIRLINE where
    sum(f in active[t] intersect FA[a])(cNum[f]) = spread_lower[a]+1)(
    forall(g in active[t] diff FA[a])(
        yCoor[g]+cNum[g] <= first_counter[a] \/
        yCoor[g] >= first_counter[a]+spread_lower[a]+1)
);
