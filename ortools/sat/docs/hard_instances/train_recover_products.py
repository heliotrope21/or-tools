"""Validate and recover the five bounded integer products in traininstance2."""

import argparse
from collections import defaultdict
from pathlib import Path

from csched008_reformulate import read_mps


def recover_coefficients(source):
    senses, rows, rhs, bounds, integers = read_mps(source)
    incidence = defaultdict(list)
    for row, terms in rows.items():
        for var, coeff in terms.items():
            if coeff:
                incidence[var].append(row)
    objective, = (v for v, a in rows["OBJ"].items() if a)
    assert rows["OBJ"][objective] == 1 and rhs["OBJ"] == 0
    objective_row, = (r for r in incidence[objective] if r != "OBJ")
    assert senses[objective_row] == "E" and rhs[objective_row] == 0
    assert dict(rows[objective_row]) == {v: -1 if v == objective else 1
                                         for v in rows[objective_row]}
    products = sorted(rows[objective_row].keys() - {objective})
    assert len(products) == 5

    removed_vars = set()
    removed_rows = set()

    def match(var, sense, value, terms):
        row, = (r for r in incidence[var]
                if senses[r] == sense and rhs[r] == value and dict(rows[r]) == terms)
        removed_rows.add(row)

    def integer_alias(continuous):
        aliases = [r for r in incidence[continuous] if senses[r] == "E" and rhs[r] == 0
                   and rows[r][continuous] == -1 and len(rows[r]) == 2]
        row, = aliases
        integer, = rows[row].keys() - {continuous}
        assert integer in integers and rows[row][integer] == 1
        assert bounds[integer] == bounds[continuous]
        removed_vars.add(continuous)
        removed_rows.add(row)
        return integer

    recovered = {}
    for product in products:
        alias_row, = (r for r in incidence[product] if r != objective_row)
        p, = rows[alias_row].keys() - {product}
        assert integer_alias(p) == product
        maximum = bounds[product]["UP"]
        assert bounds[product] == {"UP": 570000}
        selectors = {}
        scaled = {}
        forward = [r for r in incidence[p] if senses[r] == "L" and rows[r][p] == 1]
        assert len(forward) == 501
        first_factor = None
        for row in forward:
            assert rhs[row] == 0 and len(rows[row]) in (2, 3)
            guard, = (v for v, a in rows[row].items() if a == -maximum)
            assert guard not in integers and bounds[guard] == {"UP": 1}
            guard_int = integer_alias(guard)
            complement_row, = (r for r in incidence[guard_int] if senses[r] == "E" and rhs[r] == -1)
            selected, = rows[complement_row].keys() - {guard_int}
            assert dict(rows[complement_row]) == {selected: -1, guard_int: -1}
            assert selected in integers and bounds[selected] == {"UP": 1}
            removed_vars.update((selected, guard_int))
            removed_rows.update((row, complement_row))
            if len(rows[row]) == 2:
                j = 0
            else:
                value, = rows[row].keys() - {p, guard}
                assert rows[row][value] == -1
                ub = bounds[value]["UP"]
                j, remainder = divmod(ub, 1140)
                assert not remainder and j > 0 and bounds[value] == {"UP": ub}
                match(value, "L", 0, {value: 1, p: -1, guard: -ub})
                scaled[j] = integer_alias(value)
                if j == 1:
                    first_factor = scaled[j]
            assert j not in selectors
            selectors[j] = selected
        assert first_factor is not None and bounds[first_factor] == {"UP": 1140}
        assert selectors.keys() == set(range(501))
        # Selector j enforces product = j * first_factor. Both original
        # inequalities are vacuous when its complementary guard is true.
        for j, var in scaled.items():
            if j > 1:
                match(var, "E", 0, {first_factor: j, var: -1})
                removed_vars.add(var)
        match(selectors[0], "E", 1, {v: 1 for v in selectors.values()})
        load_coeffs = {v: j for j, v in selectors.items() if j}
        load_row, = (r for r in incidence[selectors[1]] if senses[r] == "E"
                     and rhs[r] == 0 and len(rows[r]) == 501)
        load, = rows[load_row].keys() - load_coeffs.keys()
        assert dict(rows[load_row]) == {load: -1, **load_coeffs}
        assert bounds[load] == {"UP": 500} and load in integers
        removed_rows.add(load_row)
        recovered[product] = (first_factor, load)
    assert all(set(incidence[v]) <= removed_rows for v in removed_vars)
    assert bounds.keys() - integers <= removed_vars
    assert set(rows) == set(senses)
    return senses, rows, rhs, bounds, removed_rows, removed_vars, recovered, objective


def write_model(source, destination):
    senses, rows, rhs, bounds, skip_rows, skip_vars, products, objective = recover_coefficients(source)

    def name(var):
        return "v_" + var.removeprefix("X_INTRODUCED_").removesuffix("_")
    with destination.open("w", encoding="ascii") as out:
        for var in sorted(bounds.keys() - skip_vars):
            bound = bounds[var]
            if "FX" in bound:
                print(f"int: {name(var)} = {bound['FX']};", file=out)
            else:
                print(f"var {bound.get('LO', 0)}..{bound['UP']}: {name(var)};", file=out)
        for row in (r for r in rows if r not in skip_rows and senses[r] != "N"):
            expr = " + ".join(f"({a})*{name(v)}" for v, a in rows[row].items() if a)
            op = {"E": "=", "L": "<=", "G": ">="}[senses[row]]
            print(f"constraint {expr} {op} {rhs[row]};", file=out)
        for p, (x, y) in products.items():
            print(f"constraint {name(p)} = {name(x)} * {name(y)};", file=out)
        print(f"solve minimize {name(objective)};", file=out)
    print("Recovered", products)
    print("Removed", len(skip_vars), "auxiliaries and", len(skip_rows), "rows")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mps", type=Path)
    parser.add_argument("minizinc", type=Path)
    args = parser.parse_args()
    write_model(args.mps, args.minizinc)


if __name__ == "__main__":
    main()
