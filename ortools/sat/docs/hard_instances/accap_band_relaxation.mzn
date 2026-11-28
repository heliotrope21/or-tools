include "disjunctive.mzn";

int: flights;
int: times;
int: airlines;
set of int: FLIGHT = 1..flights;
set of int: AIRLINE = 1..airlines;
array[FLIGHT] of int: xCoor;
array[FLIGHT] of int: opDur;
array[FLIGHT] of int: cNum;
array[AIRLINE] of set of FLIGHT: FA;
set of int: Starts = min(xCoor)..max(xCoor);
array[Starts] of set of FLIGHT: active =
    [{f | f in FLIGHT where xCoor[f] <= t /\ t < xCoor[f]+opDur[f]} | t in Starts];
array[AIRLINE] of int: width = [
    max(max([1] ++ [(cNum[f]+cNum[g]+1) div 2 | f,g in FA[a] where f < g]),
        max(t in Starts)(sum(f in active[t] intersect FA[a])(cNum[f])))
    | a in AIRLINE];
int: demand_peak = max(t in Starts)(sum(f in active[t])(cNum[f]));
int: peak_time = min(t in Starts where sum(f in active[t])(cNum[f]) = demand_peak)(t);
int: radius;
set of int: selected = {f | f in FLIGHT where exists(t in Starts where abs(t - peak_time) <= radius)(f in active[t])};
array[FLIGHT] of set of int: local_offset_supports;
array[int, 1..3] of int: forbidden_band_shifts;
set of int: possible_shifts = 1-demand_peak..demand_peak-1;

array[AIRLINE] of var 1..demand_peak: first_counter;
array[FLIGHT] of var 1..demand_peak: y;
constraint forall(a in AIRLINE)(
    first_counter[a] + width[a] - 1 <= demand_peak /\
    forall(f in FA[a] intersect selected)(
        y[f] - first_counter[a] in local_offset_supports[f])
);
constraint forall(a,b in AIRLINE where a < b)(
    let { set of int: rejected = { forbidden_band_shifts[i, 3] |
        i in index_set_1of2(forbidden_band_shifts)
        where forbidden_band_shifts[i, 1] = a /\ forbidden_band_shifts[i, 2] = b} } in
    first_counter[b] - first_counter[a] in (possible_shifts diff rejected)
);
constraint forall(t in Starts where card(active[t] intersect selected) > 1)(
    disjunctive([y[f] | f in active[t] intersect selected],
                [cNum[f] | f in active[t] intersect selected])
);
constraint forall(counter in 1..demand_peak)(
    sum(f in active[peak_time])(
        bool2int(y[f] <= counter /\ counter < y[f]+cNum[f])) = 1
);
constraint 2 * y[min(active[peak_time])] + cNum[min(active[peak_time])] - 1 <= demand_peak+1;
solve satisfy;
