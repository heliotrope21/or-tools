int: n;
array[1..5] of int: value;
array[1..5] of int: limit;
set of int: Board = 1..n;
set of int: Pieces = 1..4;
int: Knight = 1;
int: Bishop = 2;
int: Rook = 3;
int: Queen = 4;
array[Board, Board, Pieces] of var bool: place;
array[Board, Board] of var bool: occupied;
array[Board, Board] of var bool: rq;
array[Board, Board] of var bool: bq;
array[1..5] of var 0..n*n: cnt;

constraint forall(r,c in Board)(
    sum(p in Pieces)(place[r,c,p]) = bool2int(occupied[r,c]) /\
    rq[r,c] = (place[r,c,Rook] \/ place[r,c,Queen]) /\
    bq[r,c] = (place[r,c,Bishop] \/ place[r,c,Queen])
);
constraint forall(p in Pieces)(
    cnt[p] = sum(r,c in Board)(place[r,c,p]) /\ cnt[p] <= limit[p]
);
constraint cnt[5] = n*n - sum(p in Pieces)(cnt[p]);
constraint cnt[Knight] <= (n*n+1) div 2;

% Each occupied cell excludes every other slider on the same line.
predicate attack_line(array[int] of var bool: o, array[int] of var bool: a) =
    forall(i in index_set(o))(
        bool2int(o[i]) + sum(j in index_set(a) where i != j)(a[j]) <= 1
    );

constraint forall(r in Board)(
    attack_line([occupied[r,c] | c in Board], [rq[r,c] | c in Board])
);
constraint forall(c in Board)(
    attack_line([occupied[r,c] | r in Board], [rq[r,c] | r in Board])
);
constraint forall(d in 3..2*n-1)(
    attack_line([occupied[r,d-r] | r in Board where d-r in Board],
                [bq[r,d-r] | r in Board where d-r in Board])
);
constraint forall(d in -n+2..n-2)(
    attack_line([occupied[r,r+d] | r in Board where r+d in Board],
                [bq[r,r+d] | r in Board where r+d in Board])
);
constraint forall(r,c in Board, i,j in {-2,-1,1,2}
                  where abs(i)+abs(j)=3 /\ r+i in Board /\ c+j in Board)(
    place[r,c,Knight] -> not occupied[r+i,c+j]
);

% Every rook or queen reserves a separate row and column.
var 0..n: axial_sliders = cnt[Rook] + cnt[Queen];
constraint cnt[Bishop] + cnt[Queen] <= 2*n-1;
constraint cnt[Knight] + cnt[Bishop] <=
    array1d(0..n, [(n-s)*(n-s) | s in 0..n])[axial_sliders];
constraint if value[Queen] <= value[Bishop]
           then cnt[Queen] > 0 -> cnt[Bishop] = limit[Bishop] endif;
constraint if value[Queen] <= value[Rook]
           then cnt[Queen] > 0 -> cnt[Rook] = limit[Rook] endif;
var int: objective = sum(p in 1..5)(cnt[p]*value[p]);
solve maximize objective;
