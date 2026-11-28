% Based on the FBD1 design model, Copyright 2025 Andrew Gill.
% Permission is hereby granted, free of charge, to any person obtaining a copy
% of this software and associated documentation files (the "Software"), to deal
% in the Software without restriction, including without limitation the rights
% to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
% of the Software, and to permit persons to whom the Software is furnished to do
% so, subject to the following conditions:
% The above copyright notice and this permission notice shall be included in
% all copies or substantial portions of the Software.
% THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
% IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
% FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
% AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
% LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
% OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
% SOFTWARE.

include "alldifferent.mzn";

int: k;
int: maxn = 5 + k^3;
set of int: Factors = 1..k;
int: pairs = k*(k+1) div 2;

array[Factors] of var 1..maxn div 2: n;
var 1..maxn+1: n_star;
var int: N = 2*n[k] + n_star;

array[int] of var int: differences =
    n ++ [n[j]-n[i] | i,j in Factors where i < j];
array[int] of var int: sums =
    [2*n[i] | i in Factors] ++ [n[j]+n[i] | i,j in Factors where i < j];
array[int] of var int: representatives = [min(s, N-s) | s in sums];

constraint forall(i in 1..k-1)(n[i] < n[i+1]);
constraint forall(i in Factors)(n[i] >= i);
constraint n_star <= 2*n[k]+1;
constraint n[k] >= pairs;
% Each sum and its reflection need a distinct pair, away from the midpoint.
% Differences already lie below the midpoint, so they each consume a pair too.
constraint N >= 4*pairs+1;
constraint forall(x in representatives)(2*x < N);
constraint alldifferent(differences ++ representatives);
constraint forall(i,j in Factors where i < j)(
    n[j] != 2*n[i] /\ n[j] != 3*n[i]
);

solve minimize N;
