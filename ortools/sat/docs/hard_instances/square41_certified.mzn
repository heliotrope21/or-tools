include "square41_layout.mzn";

int: certified_lower;
array[Tiles] of int: hint_x;
array[Tiles] of int: hint_y;
array[Tiles] of int: hint_length;
constraint objective >= certified_lower;
solve :: warm_start(x ++ y ++ length, hint_x ++ hint_y ++ hint_length) minimize objective;
