include "accap_order_cycle_model.mzn";

int: band_radius;
set of int: band_focus;
bool: restrict_to_window;

constraint assert(band_radius >= 0 /\ band_focus subset AIRLINE /\ card(band_focus) > 0,
    "Expected a nonnegative radius and a nonempty set of airlines");

array[AIRLINE] of var bool: stays_in_window = [
    abs(first_counter[a] - min(f in FA[a])(incumbent_y[f])) <= band_radius
    | a in AIRLINE];

% Try the window first. Use its complement only after proving the window infeasible.
constraint if restrict_to_window then
    forall(a in band_focus)(stays_in_window[a])
else
    exists(a in band_focus)(not stays_in_window[a])
endif;
