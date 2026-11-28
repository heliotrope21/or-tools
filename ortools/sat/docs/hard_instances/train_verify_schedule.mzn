include "traininstance2_recovered.mzn";
array[1..5, 1..4] of var int: departure = [|0, v_1, v_2, v_3 | v_5, v_6, v_7, v_8 | v_10, v_11, v_12, v_13 | v_15, v_16, v_17, v_18 | v_20, v_21, v_22, v_23|];
array[1..5, 1..5] of var int: arrival = [|0, v_26, v_27, v_28, v_29 | 0, v_31, v_32, v_33, v_34 | 0, v_36, v_37, v_38, v_39 | 0, v_41, v_42, v_43, v_44 | 0, v_46, v_47, v_48, v_49|];
array[0..5, 2..4] of var int: cutoff = array2d(0..5, 2..4, [0, 6, 14, v_56, v_57, v_58, v_61, v_62, v_63, v_66, v_67, v_68, v_71, v_72, v_73, 48, 56, 64]);
array[1..5] of var int: total = [v_128, v_133, v_138, v_143, v_148];
array[2..4] of int: last_passenger = array1d(2..4, [48,56,64]);
array[2..4] of int: first_dep = array1d(2..4, [8,16,24]);
array[1..5,2..4] of var int: collected =
    array2d(1..5,2..4,[cutoff[i,j]-cutoff[i-1,j] | i in 1..5, j in 2..4]);
array[1..5,2..4] of var int: load =
    array2d(1..5,2..4,[sum(k in 2..j)(collected[i,k]) | i in 1..5, j in 2..4]);

% Look for a feasible MPS schedule that violates a premise of the enumeration.
constraint exists(i in 1..5)(
    departure[i,1] < 10*(i-1) \/
    total[i] != 10*load[i,4] \/
    load[i,4] > 50 \/
    exists(j in 2..5)(arrival[i,j] < departure[i,j-1]+5) \/
    exists(j in 2..4)(
        cutoff[i,j] > last_passenger[j] \/ collected[i,j] < 0 \/
        departure[i,j] < first_dep[j]+10*(i-1) \/
        departure[i,j] < arrival[i,j] \/
        departure[i,j] < cutoff[i,j] \/
        (if sum(k in 2..j-1)(collected[i,k]) <= 40 then
            collected[i,j] > 5*(departure[i,j]-arrival[i,j])
         else collected[i,j] > 2*(departure[i,j]-arrival[i,j]) endif) \/
        (collected[i,j] > 0 /\ cutoff[i,j] < last_passenger[j] /\ load[i,j] < 50 /\ departure[i,j] != cutoff[i,j])
    )
) \/ exists(i in 2..5,j in 2..4)(arrival[i,j] < departure[i-1,j]+2);
