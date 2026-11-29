include "accap_filled_bands.mzn";

array[FLIGHT] of set of int: local_offset_supports;
array[int, 1..3] of int: forbidden_band_shifts;
array[AIRLINE] of var bool: tight = [S[a] = spread_lower[a] | a in AIRLINE];

constraint assert(
    forall(a in AIRLINE)(spread_lower[a] >= max(f in FA[a])(cNum[f]-1)),
    "The projected bands require valid single-flight widths"
);
constraint forall(a in AIRLINE)(
    first_counter[a] = min(f in FA[a])(yCoor[f]) /\
    (tight[a] -> forall(f in FA[a])(
        yCoor[f] - first_counter[a] in local_offset_supports[f]))
);
constraint forall(a,b in AIRLINE where a < b)(
    let {set of int: forbidden = {
        forbidden_band_shifts[i,3] | i in index_set_1of2(forbidden_band_shifts)
        where forbidden_band_shifts[i,1] = a /\ forbidden_band_shifts[i,2] = b
    }} in
    (tight[a] /\ tight[b]) -> not (first_counter[b] - first_counter[a] in forbidden)
);
