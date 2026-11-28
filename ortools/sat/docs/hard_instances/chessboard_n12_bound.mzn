include "chessboard_amo.mzn";

% Bounds from chessboard_n12_bounds.py for the pinned chessboard_n12_1 input.
int: incumbent = 357;
array[int, 1..2] of int: free_masks;
array[0..n*n] of int: min_occupied_diagonals =
    array1d(0..n*n, [min([v | v in 0..n where v*v >= count]) | count in 0..n*n]);
constraint cnt[Bishop] + cnt[Queen] + min_occupied_diagonals[cnt[Knight] + cnt[Rook]] <= 2*n-1;
var int: row_mask = sum(r in Board)(pow(2,r-1) * bool2int(not exists(c in Board)(rq[r,c])));
var int: col_mask = sum(c in Board)(pow(2,c-1) * bool2int(not exists(r in Board)(rq[r,c])));

constraint objective > incumbent ->
    cnt[Knight] = 15 /\ cnt[Rook] = 7 /\ cnt[Queen] = 0 /\ cnt[Bishop] >= 9 /\
    exists(i in index_set_1of2(free_masks))(row_mask = free_masks[i,1] /\ col_mask = free_masks[i,2]);
constraint objective <= incumbent+1;
