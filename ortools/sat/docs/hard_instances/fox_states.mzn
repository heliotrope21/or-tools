int: f;
int: g;
int: c;
int: k;
int: t;
int: pf;
int: pg;
int: pc;

set of int: Species = 1..3;
set of int: Trips = 1..t;
array[Species] of int: population = [f, g, c];
array[Species] of int: value = [pf, pg, pc];
array[0..t, Species] of var 0..max(population): east;
array[0..t, Species] of var 0..max(population): west;
array[Trips, Species] of var 0..k: load;
array[Trips] of var bool: active;
var 0..sum(s in Species)(population[s]*value[s]): objective;

predicate evolve(array[Species] of var int: before,
                 array[Species] of var int: after,
                 var bool: moving) =
    let {
        var int: f0 = before[1];
        var int: g0 = before[2];
        var int: c0 = before[3];
        var bool: fox_only = moving /\ f0 > 0 /\ g0 = 0 /\ c0 > 0;
        var bool: fox_dominates = moving /\ g0 > 0 /\ f0 > g0;
        var bool: fox_eats = moving /\ f0 > 0 /\ f0 <= g0;
        var bool: goose_dominates = moving /\ f0 = 0 /\ c0 > 0 /\ g0 > c0;
        var bool: goose_eats = moving /\ f0 = 0 /\ g0 > 0 /\ g0 <= c0;
    } in
        forall(s in Species)(before[s] >= 0) /\
        after[1] = f0 - bool2int(fox_only) - bool2int(fox_dominates) /\
        (fox_eats -> after[2] = g0 - f0) /\
        (not fox_eats -> after[2] = g0 - bool2int(goose_dominates)) /\
        (goose_eats -> after[3] = c0 - g0) /\
        (not goose_eats -> after[3] = c0 - bool2int(fox_only) - bool2int(goose_dominates));

constraint forall(s in Species)(east[0,s] = 0 /\ west[0,s] = population[s]);
constraint forall(i in 2..t)(active[i] -> active[i-1]);
% A final east-to-west crossing only decreases the objective.
constraint forall(i in Trips where i mod 2 = 0)(
    if i < t then active[i] = active[i+1] else not active[i] endif
);

constraint forall(i in Trips)(
    sum(s in Species)(load[i,s]) <= k*bool2int(active[i]) /\
    if i mod 2 = 1 then
        evolve([west[i-1,s] - load[i,s] | s in Species],
               [west[i,s] | s in Species], active[i]) /\
        forall(s in Species)(east[i,s] = east[i-1,s] + load[i,s])
    else
        evolve([east[i-1,s] - load[i,s] | s in Species],
               [east[i,s] | s in Species], active[i]) /\
        forall(s in Species)(west[i,s] = west[i-1,s] + load[i,s])
    endif
);

constraint forall(i in Trips, s in Species)(
    east[i,s] + west[i,s] <= east[i-1,s] + west[i-1,s]
);
constraint objective = sum(s in Species)(value[s] * east[t,s]);

% A survivor can be delivered only if it is already east or fits on a future
% outbound crossing. Add each of the fractional knapsack upper bounds.
constraint forall(i in 0..t, weight in {0, pf, pg, pc})(
    objective <= sum(s in Species)(value[s]*east[i,s])
                 + ((t+1) div 2 - (i+1) div 2)*k*weight
                 + sum(s in Species)(max(0, value[s]-weight)*west[i,s])
);

solve maximize objective;
