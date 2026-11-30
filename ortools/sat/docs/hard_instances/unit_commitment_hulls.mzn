int: time_horizon;
int: num_of_generators;
int: num_of_loads;
set of int: TIME = 1..time_horizon;
set of int: GEN = 1..num_of_generators;
set of int: LOAD = 1..num_of_loads;

array[GEN, TIME] of int: gen_max;
array[GEN, TIME] of int: gen_min;
array[GEN] of int: init_commitment;
array[LOAD, TIME] of int: demand;
array[GEN, TIME] of int: dispatch_cost;
array[GEN] of int: startup_cost;
array[GEN] of int: shutdown_cost;
array[LOAD] of int: shed_cost;
array[GEN] of int: max_ramp_rate;
array[GEN] of int: min_down;
array[GEN] of int: max_num_start;

constraint assert(forall(g in GEN)(init_commitment[g] in 0..1 /\ max_ramp_rate[g] >= 0 /\
    min_down[g] >= 0 /\ max_num_start[g] >= 0) /\
    forall(g in GEN,t in TIME)(gen_min[g,t] >= 0 /\ gen_max[g,t] >= 0) /\
    forall(l in LOAD,t in TIME)(demand[l,t] >= 0 /\ shed_cost[l] >= 0),
    "Expected nonnegative bounds and binary initial commitments");

% These units have contiguous period-wise dispatch domains and zero cost.
set of int: flexible = {g | g in GEN where startup_cost[g] = 0 /\ shutdown_cost[g] = 0 /\
    min_down[g] = 0 /\ max_num_start[g] >= time_horizon - 1 /\
    max_ramp_rate[g] >= max(t in TIME)(gen_max[g,t]) /\
    forall(t in TIME)(gen_min[g,t] in 0..1 /\ dispatch_cost[g,t] = 0)};
array[int] of int: original_unit = [g | g in GEN where not (g in flexible)];
set of int: MANAGED = index_set(original_unit);
int: max_output = max(g in GEN, t in TIME)(gen_max[g,t]);
array[TIME] of int: total_demand = [sum(l in LOAD)(demand[l,t]) | t in TIME];
set of int: price_levels = {shed_cost[l] | l in LOAD};
array[LOAD, TIME] of int: shed_cap = array2d(LOAD, TIME,
    [min(demand[l,t], max_output) | l in LOAD, t in TIME]);

array[MANAGED, TIME] of var bool: active;
array[MANAGED, TIME] of var bool: start;
array[MANAGED, TIME] of var bool: stop;
array[MANAGED, 2..time_horizon] of var bool: stays_on;
array[MANAGED, TIME] of var 0..max_output: generation;
array[TIME] of var 0..sum(g in flexible)(max(t in TIME)(gen_max[g,t])): flexible_output;
array[TIME] of var 0..max(total_demand): unserved;
array[TIME] of var 0..max(total_demand)*max(price_levels): shed_penalty;

constraint forall(u in MANAGED)(
    active[u,1] = (init_commitment[original_unit[u]] = 1) /\
    not start[u,1] /\ not stop[u,1]
);
constraint forall(u in MANAGED, t in TIME)(
    generation[u,t] >= gen_min[original_unit[u],t] * active[u,t] /\
    generation[u,t] <= gen_max[original_unit[u],t] * active[u,t]
);
constraint forall(u in MANAGED, t in 2..time_horizon)(
    let { int: g = original_unit[u]; int: ramp = max_ramp_rate[g];
          int: lp = gen_min[g,t-1]; int: hp = gen_max[g,t-1];
          int: lc = gen_min[g,t]; int: hc = gen_max[g,t];
          var int: prev = generation[u,t-1]; var int: curr = generation[u,t];
          var bool: up = start[u,t]; var bool: down = stop[u,t];
          var bool: on = stays_on[u,t]; } in
    bool2int(active[u,t-1]) = bool2int(on) + bool2int(down) /\
    bool2int(active[u,t]) = bool2int(on) + bool2int(up) /\
    bool2int(on) + bool2int(up) + bool2int(down) <= 1 /\
    curr - prev <= min(ramp, hc - lp) * on + hc * up - lp * down /\
    prev - curr <= min(ramp, hp - lc) * on + hp * down - lc * up /\
    prev <= min(hp, hc + ramp) * on + hp * down /\
    curr <= min(hc, hp + ramp) * on + hc * up /\
    prev >= max(lp, lc - ramp) * on + lp * down /\
    curr >= max(lc, lp - ramp) * on + lc * up
);

constraint forall(u in MANAGED, t in TIME)(
    bool2int(active[u,t]) +
        sum(j in max(1,t-min_down[original_unit[u]])..t)(bool2int(stop[u,j])) <= 1
);
constraint forall(u in MANAGED)(sum(t in TIME)(bool2int(start[u,t])) <= max_num_start[original_unit[u]]);

function bool: identical(int: g, int: h) =
    init_commitment[g] = init_commitment[h] /\ startup_cost[g] = startup_cost[h] /\
    shutdown_cost[g] = shutdown_cost[h] /\ max_ramp_rate[g] = max_ramp_rate[h] /\
    min_down[g] = min_down[h] /\ max_num_start[g] = max_num_start[h] /\
    forall(t in TIME)(gen_min[g,t] = gen_min[h,t] /\ gen_max[g,t] = gen_max[h,t] /\
                     dispatch_cost[g,t] = dispatch_cost[h,t]);
% With at most one start per unit, interchangeable schedules sort by start time.
constraint forall(u,v in MANAGED where u < v /\ max_num_start[original_unit[u]] <= 1 /\
    identical(original_unit[u], original_unit[v]) /\
    not exists(w in u+1..v-1)(identical(original_unit[u], original_unit[w])))(
    forall(t in TIME)(sum(j in 1..t)(bool2int(start[u,j])) >=
                      sum(j in 1..t)(bool2int(start[v,j])))
);

constraint forall(t in TIME)(
    flexible_output[t] >= (if t = 1 then sum(g in flexible)(init_commitment[g]*gen_min[g,1]) else 0 endif) /\
    flexible_output[t] <= sum(g in flexible)(
        gen_max[g,t] * (if t = 1 then init_commitment[g] else 1 endif)) /\
    sum(u in MANAGED)(generation[u,t]) + flexible_output[t] + unserved[t] = total_demand[t] /\
    unserved[t] <= sum(l in LOAD)(shed_cap[l,t])
);
constraint forall(t in TIME, price in price_levels)(
    shed_penalty[t] >= price * unserved[t] +
        sum(l in LOAD where shed_cost[l] < price)((shed_cost[l] - price) * shed_cap[l,t])
);

int: max_possible_obj = min(2147483646,
    sum(g in GEN,t in TIME)(dispatch_cost[g,t] * gen_max[g,t] + max(startup_cost[g], shutdown_cost[g])) +
    sum(l in LOAD,t in TIME)(shed_cost[l] * demand[l,t]));
var 0..max_possible_obj: objective = sum(u in MANAGED,t in TIME)(
    dispatch_cost[original_unit[u],t] * generation[u,t] +
    startup_cost[original_unit[u]] * start[u,t] + shutdown_cost[original_unit[u]] * stop[u,t]) +
    sum(shed_penalty);

array[int] of var int: dispatch = array1d(generation);
array[int] of var bool: commitment = array1d(active);
solve minimize objective;
output [show(dispatch), show(commitment), show(flexible_output), show(unserved), show(objective)];
