"""Independent checks against original rows for the two recognized MPS formats."""
from collections import Counter, defaultdict

from check_bip import _bins, _ceil


def verify_mps(path, r):
    assert path.name in ("bppc4-08.mps", "supportcase18.mps")
    rows, senses, rhs = defaultdict(dict), {}, {}
    boolean, fixed = set(), set()
    section = None
    for line in path.read_text().splitlines():
        items = line.split()
        if not items or line.startswith("*"):
            continue
        if not line.startswith(" "):
            section = items[0]
        elif section == "ROWS":
            op, name = items
            senses[name] = op
        elif section == "COLUMNS":
            if "'MARKER'" in items:
                continue
            x, row, value = items
            assert x not in rows[row]
            rows[row][x] = int(value)
        elif section == "RHS":
            _, row, value = items
            rhs[row] = int(value)
        elif section == "BOUNDS":
            tag, _, x, *value = items
            if tag == "FX":
                assert value == ["0"]
                fixed.add(x)
            else:
                assert tag == "BV" or (tag == "UP" and value == ["1"])
                boolean.add(x)
    assert set(senses.values()) == {"E", "L", "N"}
    obj, = [rows[k] for k in senses if senses[k] == "N"]
    paid = set(obj) - fixed
    assert set(obj.values()) == {1}
    items, caps = [], []
    owners = defaultdict(list)
    for k, op in senses.items():
        if op == "E":
            assert rhs[k] == 1 and set(rows[k].values()) == {1}
            for x in rows[k]:
                assert x in boolean and x not in paid
                owners[x].append(len(items))
            items.append(rows[k])
        if op == "L":
            assert rhs.get(k, 0) == 0
            caps.append(rows[k])
    weights = defaultdict(list)
    for j, row in enumerate(caps):
        for x, w in row.items():
            if x in paid:
                continue
            assert x in owners and w > 0
            weights[x].append((j, w))
    assert weights.keys() == owners.keys()
    data = r["pa_price"]
    if r["pa_kind"] == 4:
        z, = paid
        assert all(row[z] == -1 for row in caps)
        assert len(data) == len(caps) and min(data) >= 0 and sum(data) > 0
        assert all(len(v) == 1 for v in owners.values())
        # Each integer choice consumes integral resources. Even if z is
        # continuous its minimum for these choices is an integer peak.
        price = {x: sum(data[j] * w for j, w in usage) for x, usage in weights.items()}
        peak = {x: max(w for j, w in usage) for x, usage in weights.items()}
        basic = max(min(peak[x] for x in job) for job in items)
        total = sum(min(price[x] for x in job) for job in items)
        bound = max(basic, _ceil(total, sum(data)))
    else:
        assert r["pa_kind"] == 5 and paid <= boolean and len(items) == len(data)
        c = r["px_cap"]
        assert c > 0 and min(data) > 0
        control = []
        for row in caps:
            y, = paid.intersection(row)
            assert row[y] == -c
            control.append(y)
        assert len(set(control)) == len(control) == len(paid)
        for x, ids in owners.items():
            assert Counter(data[i] for i in ids) == Counter(w for j, w in weights[x])
        basic, bound = _ceil(sum(data), c), _bins(data, c)
    assert (basic, bound) == (r["pa_basic"], r["pa_bound"])
    assert not r["pa_early"] and r["pa_bounds"] and r["bound"] >= bound
    print(path.name, "verified", len(items), "jobs", len(caps), "resources", basic, bound)
