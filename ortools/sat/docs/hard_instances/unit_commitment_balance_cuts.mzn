include "unit_commitment_hulls.mzn";

array[TIME] of int: flexible_min = [
    if t = 1 then sum(g in flexible)(init_commitment[g]*gen_min[g,t]) else 0 endif
    | t in TIME];
array[TIME] of int: flexible_max = [
    sum(g in flexible)(gen_max[g,t] * (if t = 1 then init_commitment[g] else 1 endif))
    | t in TIME];

% Project power balance and the per-unit generation interval onto commitment.
constraint forall(t in TIME)(
    sum(u in MANAGED)(gen_min[original_unit[u],t] * active[u,t]) + unserved[t]
        <= total_demand[t] - flexible_min[t] /\
    sum(u in MANAGED)(gen_max[original_unit[u],t] * active[u,t]) + unserved[t]
        >= total_demand[t] - flexible_max[t]
);

% If all units in a set generate at least floor_power when active, an
% integer cardinality bound follows from the remaining demand.
constraint forall(t in TIME,
    floor_power in {gen_min[original_unit[u],t] | u in MANAGED where gen_min[original_unit[u],t] > 0})(
    let { set of int: units = {u | u in MANAGED where gen_min[original_unit[u],t] >= floor_power};
          int: maximum = (total_demand[t] - flexible_min[t]) div floor_power; } in
    if maximum < card(units) then sum(u in units)(bool2int(active[u,t])) <= maximum else true endif
);
