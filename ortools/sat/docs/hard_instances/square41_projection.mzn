include "square41_diffn.mzn";

% Every boundary of the board is covered exactly.
constraint sum(i in Tiles)(if x[i] = 0 then length[i] else 0 endif) = n;
constraint sum(i in Tiles)(if y[i] = 0 then length[i] else 0 endif) = n;
constraint sum(i in Tiles)(if x[i] + length[i] = n then length[i] else 0 endif) = n;
constraint sum(i in Tiles)(if y[i] + length[i] = n then length[i] else 0 endif) = n;

% Odd tiles are the only contributors to alternating stripe weights.
predicate stripe_balance(array[Tiles] of var int: start) =
    sum(i in Tiles)(
        if length[i] mod 2 = 1 then
            if start[i] mod 2 = 0 then length[i] else -length[i] endif
        else 0 endif
    ) = n;
constraint stripe_balance(x);
constraint stripe_balance(y);
constraint sum(i in Tiles)(
    if length[i] mod 2 = 1 then
        if (x[i] + y[i]) mod 2 = 0 then 1 else -1 endif
    else 0 endif
) = 1;

% Conservation of covered length at each internal cut.
constraint forall(cut in 1..n-1 where cut mod 4 = 1)(
    sum(i in Tiles)(if x[i] <= cut /\ cut < x[i]+length[i] then length[i] else 0 endif) = n /\
    sum(i in Tiles)(if y[i] <= cut /\ cut < y[i]+length[i] then length[i] else 0 endif) = n
);
