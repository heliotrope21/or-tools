include "accap_cliques.mzn";

% If the active flights of an airline exactly fill its permitted counter
% range, overlapping flights of other airlines must avoid the whole range.
constraint forall(t in Maximal, a in AIRLINE where
    spread_lower[a] >= max(f in FA[a])(cNum[f]-1) /\
    sum(f in active[t] intersect FA[a])(cNum[f]) = spread_lower[a]+1)(
    S[a] = spread_lower[a] -> forall(g in active[t] diff FA[a])(
        yCoor[g]+cNum[g] <= first_counter[a] \/
        yCoor[g] >= first_counter[a]+spread_lower[a]+1)
);
constraint objective < upper;
