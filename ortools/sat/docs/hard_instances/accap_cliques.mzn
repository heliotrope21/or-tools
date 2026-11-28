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
array[FLIGHT] of int: incumbent_y;

% Evaluate the verified original placement to derive a finite upper bound.
set of int: Starts = min(xCoor)..max(xCoor);
array[Starts] of set of FLIGHT: active =
    [{f | f in FLIGHT where xCoor[f] <= t /\ t < xCoor[f]+opDur[f]} | t in Starts];
set of int: Maximal = {t | t in Starts where
    not exists(u in Starts where u != t)(
        active[t] subset active[u] /\ (card(active[t]) < card(active[u]) \/ u < t))};
array[AIRLINE] of int: spread_lower = [
    max(
        max([0] ++ [(cNum[f]+cNum[g]-1) div 2 | f,g in FA[a] where f < g]),
        max([0] ++ [sum(f in active[t] intersect FA[a])(cNum[f])-1
                   | t in Starts where card(active[t] intersect FA[a]) > 1]))
    | a in AIRLINE];
int: demand_peak = max(t in Starts)(sum(f in active[t])(cNum[f]));
int: lower = demand_peak + sum(spread_lower);
int: upper = max(f in FLIGHT)(incumbent_y[f] + cNum[f]-1)
    + sum(a in AIRLINE)(max([0] ++
        [incumbent_y[f]+cNum[f]-1-incumbent_y[g] | f,g in FA[a] where f != g]));
constraint assert(min(incumbent_y) >= 1 /\
    forall(t in Maximal, f,g in active[t] where f < g)(
        incumbent_y[f]+cNum[f] <= incumbent_y[g] \/ incumbent_y[g]+cNum[g] <= incumbent_y[f]),
    "The cutoff requires a feasible incumbent");

int: slack = upper-lower;
var demand_peak..demand_peak+slack: D;
array[FLIGHT] of var 1..demand_peak+slack: yCoor;
array[AIRLINE] of var 1..demand_peak+slack: first_counter;
array[AIRLINE] of var 0..max(spread_lower)+slack: S;
var lower..upper: objective = D + sum(S);

constraint forall(f in FLIGHT)(yCoor[f]+cNum[f]-1 <= D);
constraint forall(t in Maximal)(disjunctive(
    [yCoor[f] | f in active[t]], [cNum[f] | f in active[t]]));
constraint forall(a in AIRLINE)(
    S[a] >= spread_lower[a] /\ S[a] <= spread_lower[a]+slack /\
    if spread_lower[a] >= max(f in FA[a])(cNum[f]-1) then
        forall(f in FA[a])(
            first_counter[a] <= yCoor[f] /\ yCoor[f]+cNum[f]-1 <= first_counter[a]+S[a])
    else
        forall(f,g in FA[a] where f != g)(yCoor[f]+cNum[f]-1-yCoor[g] <= S[a])
    endif
);
constraint min(yCoor) = 1;
constraint 2*yCoor[1]+cNum[1]-1 <= D+1;

solve :: warm_start(yCoor, incumbent_y) minimize objective;
