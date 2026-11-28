enum TOWER;
enum HANDSET;
int: min_signal_strength;
array[TOWER] of int: capacity;
array[HANDSET] of int: demand;
array[HANDSET, TOWER] of float: distance;

set of int: POWER = 1..10;
array[POWER] of int: effective = [2*(p-1)*(p-1) | p in POWER];
array[HANDSET,TOWER] of float: attenuation_raw = array2d(HANDSET,TOWER,
    [10000.0/(distance[h,t]*distance[h,t]) | h in HANDSET,t in TOWER]);
array[HANDSET,TOWER] of int: attenuation = array2d(HANDSET,TOWER,
    [round(attenuation_raw[h,t]) | h in HANDSET,t in TOWER]);
array[HANDSET,TOWER] of int: minimum = array2d(HANDSET,TOWER,
    [min([p | p in POWER where effective[p]*attenuation_raw[h,t] >= min_signal_strength]
          ++ [11]) | h in HANDSET,t in TOWER]);
array[HANDSET] of set of TOWER: range = [{t | t in TOWER where minimum[h,t] <= 10} | h in HANDSET];
array[TOWER] of int: required = [max([1] ++
    [minimum[h,t] | h in HANDSET where range[h] = {t}]) | t in TOWER];

% The threshold accounts for the original least-index rule on equal signals.
array[0..162] of int: max_power_at_effective = array1d(0..162,
    [max(p in POWER where effective[p] <= limit)(p) | limit in 0..162]);
function int: max_other(HANDSET: h, TOWER: t, int: p, TOWER: u) =
    let { int: limit = attenuation[h,t]*effective[p] - bool2int(u < t);
          int: other = attenuation[h,u]; } in
    if limit < 0 then 0
    elseif other = 0 then 10
    else max_power_at_effective[min(162, limit div other)]
    endif;

array[HANDSET,TOWER] of int: min_winning = array2d(HANDSET,TOWER,
    [min([p | p in max(required[t],minimum[h,t])..10
          where forall(u in TOWER where u != t)(max_other(h,t,p,u) >= required[u])]
          ++ [11]) | h in HANDSET, t in TOWER]);
array[HANDSET] of set of TOWER: candidates =
    [{t | t in TOWER where min_winning[h,t] <= 10} | h in HANDSET];

array[TOWER] of var POWER: power;
array[HANDSET,TOWER] of var bool: attach;
constraint forall(t in TOWER)(power[t] >= required[t]);
constraint forall(h in HANDSET)(sum(t in candidates[h])(attach[h,t]) = 1);
constraint forall(h in HANDSET,t in TOWER where not (t in candidates[h]))(not attach[h,t]);
constraint forall(h in HANDSET,t in candidates[h])(
    attach[h,t] -> power[t] >= min_winning[h,t]
);
constraint forall(h in HANDSET,t in candidates[h],u in TOWER where u != t)(
    forall(p in min_winning[h,t]..10 where
          max_other(h,t,p,u) < 10 /\ (p = 10 \/ max_other(h,t,p,u) < max_other(h,t,min(p+1,10),u)))(
        not attach[h,t] \/ power[t] > p \/ power[u] <= max_other(h,t,p,u)
    )
);

array[TOWER] of var bool: good;
array[HANDSET,TOWER] of var bool: served;
constraint forall(h in HANDSET,t in TOWER)(
    served[h,t] = (attach[h,t] /\ good[t])
);
constraint forall(t in TOWER)(
    sum(h in HANDSET where t in candidates[h])(demand[h]*served[h,t]) <= capacity[t]
);

var 0..card(HANDSET): objective = sum(served);
solve maximize objective;
