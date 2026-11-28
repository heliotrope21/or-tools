include "diffn_nonstrict.mzn";
include "cumulative.mzn";

int: n = 41;
int: max_side = 37;
% A verified construction using two Euclidean rectangle tilings uses 18 tiles.
int: max_tiles = 18;
set of int: Tiles = 1..max_tiles;
array[Tiles] of var 0..n-1: x;
array[Tiles] of var 0..n-1: y;
array[Tiles] of var 0..max_side: length;
var 1..max_tiles: objective = sum(i in Tiles)(length[i] > 0);

constraint forall(i in Tiles)(
    x[i] + length[i] <= n /\ y[i] + length[i] <= n /\
    (length[i] = 0 -> x[i] = 0 /\ y[i] = 0)
);
constraint forall(i in 1..max_tiles-1)(
    length[i] >= length[i+1] /\
    (length[i] = length[i+1] -> n*x[i] + y[i] <= n*x[i+1] + y[i+1])
);
constraint 2*x[1] + length[1] <= n;
constraint diffn_nonstrict(x, y, length, length);
constraint cumulative(x, length, length, n);
constraint cumulative(y, length, length, n);
constraint sum(i in Tiles)(
    array1d(0..max_side, [s*s | s in 0..max_side])[length[i]]
) = n*n;

solve minimize objective;
