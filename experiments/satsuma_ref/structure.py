"""Check the structural claims for the three diagnostic MPS files only."""
from collections import Counter
from itertools import product

from adaptive_bench import COD, NOIP
from run import DATA


def matrix(name):
    """These fixed MPS files have one term per line and one integer section."""
    kinds, rows, rhs, lower, upper = {}, {}, {}, {}, {}
    integer = False
    for line in (DATA / name).read_text().splitlines():
        if not line or line.startswith(("*", "NAME")):
            continue
        fields = line.split()
        if not line.startswith(" "):
            section = fields[0]
        elif section == "ROWS":
            kind, row = fields
            kinds[row], rows[row] = kind, {}
        elif section == "COLUMNS":
            var, row, value = fields
            if row == "'MARKER'":
                integer = value == "'INTORG'"
                continue
            assert integer and var not in rows[row]
            rows[row][var] = int(value)
        elif section == "RHS":
            _, row, value = fields
            rhs[row] = int(value)
        else:
            assert section == "BOUNDS"
            kind, _, var, value = fields
            {"UP": upper, "LO": lower}[kind][var] = int(value)
    assert {x for row in rows.values() for x in row} == set(upper)
    domains = {x: (lower.get(x, 0), hi) for x, hi in upper.items()}
    return domains, [(kinds[r], rhs.get(r, 0), terms) for r, terms in rows.items()]


def packing():
    domains, rows = matrix(COD)
    assert len(domains) == 1024 and set(domains.values()) == {(0, 1)}
    assert rows.pop(0) == ("N", 0, dict.fromkeys(domains, -1))
    assert len(rows) == len({frozenset(r) for _, _, r in rows}) == 1024
    conflicts = {x: set() for x in domains}
    degree = Counter()
    for kind, rhs, terms in rows:
        assert (kind, rhs, len(terms), set(terms.values())) == ("L", 1, 56, {1})
        degree.update(terms.keys())
        for x in terms:
            conflicts[x].update(terms)
    assert set(degree.values()) == {56}
    assert {len(v) - 1 for v in conflicts.values()} == {385}
    print(COD, "1024 regular packing rows, degree 56, conflict degree 385,"
          " 197120 edges, LP =", -1024 / 56)


def blocks(name):
    domains, rows = matrix(name)
    assert rows.pop(0) == ("N", 0, {})
    assert len(rows) == 2547 and len(domains) == 2232
    assert sum(map(lambda row: len(row[2]), rows)) == 13590
    assert sum(len(r) == 1 for _, _, r in rows) == 9
    groups = range(1, 10)
    P, Q, covered = {i: set() for i in groups}, {i: {} for i in groups}, set()
    for x, bounds in domains.items():
        assert bounds == {"d": (-4, 4), "c": (-1, 1), "ind": (0, 1)}[x.split("#")[0]]
    for kind, rhs, terms in rows:
        if rhs == 1:
            q = int(next(iter(terms)).split("#")[2])
            assert kind == "G" and terms == {f"ind#{i}#{q}": 1 for i in groups}
            covered.add(q)
            continue
        i = int(next(iter(terms)).split("#")[1])
        assert terms.pop(f"d#{i}") == -1
        point = tuple(terms.pop(f"c#{i}#{j}", 0) for j in range(1, 5))
        if kind == "L":
            assert rhs == 0 and not terms
            P[i].add(point)
        else:
            q = int(next(iter(terms)).split("#")[2])
            assert (kind, rhs, terms) == ("G", -8, {f"ind#{i}#{q}": -9})
            Q[i][q] = point
    assert len(P[1]) == 13 and (0, 0, 0, 0) in P[1]
    assert len(covered) == len(set(Q[1].values())) == 243
    assert all(P[i] == P[1] and Q[i] == Q[1] and Q[i].keys() == covered for i in groups)
    points, outside = P[1], set(Q[1].values())
    # The Boolean points outside P each force a particular separator somewhere
    # among the nine blocks. Enumerate all possible local integer keys.
    force = {q: [] for q in outside if set(q) <= {0, 1}}
    for c in product((-1, 0, 1), repeat=4):
        def dot(p):
            return sum(x*y for x, y in zip(c, p))
        for d in range(max(map(dot, points)), 5):
            if min(map(dot, outside)) < d - 8:
                continue
            for q, keys in force.items():
                if dot(q) > d:
                    keys.append((d, *c))
    assert len(force) == 3 and all(len(keys) == 1 for keys in force.values())
    print(name, "9 identical blocks, 243 covering rows, forced (d,c) =", sorted(force.values()))
    return points, outside


if __name__ == "__main__":
    packing()
    for left, right in zip(blocks(NOIP[0]), blocks(NOIP[1])):
        assert {(1-a, b, d, c) for a, b, c, d in left} == right
    print("Verified reflection and coordinate swap on P and Q.")
