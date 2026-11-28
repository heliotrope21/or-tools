include "accap_peak_tiling.mzn";

array[FLIGHT] of set of int: local_offset_supports;
array[int, 1..3] of int: forbidden_band_shifts;
constraint forall(f in FLIGHT)(local_counter[f] in local_offset_supports[f]);
constraint forall(i in index_set_1of2(forbidden_band_shifts))(
    first_counter[forbidden_band_shifts[i, 2]]
      - first_counter[forbidden_band_shifts[i, 1]] != forbidden_band_shifts[i, 3]
);
