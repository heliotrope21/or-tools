include "train.mzn";

% The endpoint stations have no incoming passengers.
constraint assert(passengerFlow[1] = 0 /\ passengerFlow[m] = 0,
                  "The endpoint sigma values are eliminated only at zero flow");
constraint forall(i in 1..n, j in {1,m})(
    sigmaLower[i,j] = 0 /\ sigmaUpper[i,j] = 0
);

function int: extra_travel(int: i, int: j) =
    if i = delayTrain /\ j = destinationWhenDelayed /\ j > 1
         /\ delayTime < scheduledDeparture[i,j-1] + distance[j-1]
    then delayDuration else 0 endif;

% Fix the earliest arrival consistent with travel and a cleared platform.
constraint forall(i in 1..n, j in 2..m)(
    arrival[i,j] = max([departure[i,j-1]+distance[j-1]+extra_travel(i,j)]
        ++ [departure[i-1,j]+2 | _ in 1..1 where i > 1 /\ j < m])
);

array[1..n, 1..m-1] of var 0..(capacity+19) div 20: board_time;
constraint forall(i in 1..n)(
    board_time[i,1] = (collect[i,1]+49) div 50
);
constraint forall(i in 1..n, j in 2..m-1)(
    if load[i,j-1] <= capacity-100 then
        board_time[i,j] = (collect[i,j]+49) div 50
    else
        board_time[i,j] = (collect[i,j]+19) div 20
    endif
);

% With fixed collected passengers and boarding cutoffs, any feasible delayed
% departure can move back to the strongest applicable lower bound. In the
% equality branch of the boarding policy its original time is the cutoff.
constraint forall(i in 1..n, j in 1..m-1)(
    departure[i,j] = max([scheduledDeparture[i,j], sigmaUpper[i,j],
                          arrival[i,j]+board_time[i,j]]
        ++ [departure[i-1,j]+1 | _ in 1..1 where i > 1 /\ j = 1]
        ++ [delayTime+delayDuration | _ in 1..1 where i = delayTrain /\ j = destinationWhenDelayed])
);

% An explicit passenger conservation equation helps the relaxation.
constraint sum(i in 1..n)(load[i,m]) =
    sum(j in 2..m-1)((scheduledDeparture[n,j]-passengerStart[j])*passengerFlow[j]);
