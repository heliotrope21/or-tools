"""Bound foxgeesecorn_19 by matching the cargo sent and received on both banks."""

import argparse
from hashlib import sha256
from pathlib import Path

import numpy as np

from reblock_prefix import linear_constraint


SOURCE_HASH = "6cea9562686b42345b2fa03da0f7b51165de93704975a8ec2485383d82a4f0fa"
POP = (36, 37, 40)
VALUE = (9, 10, 8)
CAPACITY = 6
WEIGHTS = ((9, 0, 0), (0, 10, 0), (0, 0, 8), (9, 10, 0), (9, 0, 8),
           (0, 10, 8), VALUE, (6, 7, 6), (3, 3, 2), (6, 8, 5))
INF = 1_000_000


def weighted(weights, coordinates):
    return sum(a * x for a, x in zip(weights, coordinates, strict=True))


def transition(loss, leaving, destinations, penalties, capacity):
    # Repeating a one-unit move with an idle option enumerates exactly the
    # nonnegative loads of at most capacity. Predation happens just once.
    for _ in range(capacity):
        old = loss
        loss = old.copy()
        for axis in range(3):
            lower = [slice(None)] * 3
            upper = lower.copy()
            lower[axis], upper[axis] = slice(None, -1), slice(1, None)
            if not leaving:
                lower, upper = upper, lower
            lower, upper = tuple(lower), tuple(upper)
            np.minimum(loss[lower], old[upper], out=loss[lower])
    if not leaving:
        return loss
    after = np.full(loss.shape, INF, dtype=loss.dtype)
    np.minimum.at(after.reshape(-1, loss.shape[-1]), destinations,
                  (loss + penalties).reshape(-1, loss.shape[-1]))
    return after


def bank_geometry(pop, weights, width):
    shape = tuple(x + 1 for x in pop)
    grid = np.indices(shape, dtype=np.int32)
    f, g, c = grid
    fox_corn = (f > 0) & (g == 0) & (c > 0)
    fox_wins = (g > 0) & (f > g)
    goose_wins = (f == 0) & (c > 0) & (g > c)
    eaten = (np.int32(fox_corn | fox_wins),
             np.where((f > 0) & (f <= g), f, np.int32(goose_wins)),
             np.where((f == 0) & (g > 0) & (g <= c), g, np.int32(fox_corn | goose_wins)))
    destinations = np.ravel_multi_index(tuple(grid - eaten), shape).ravel()
    penalties = np.stack([weighted(a, eaten) for a in weights], axis=-1)
    cells = np.ravel_multi_index(tuple(grid // width), tuple(x // width + 1 for x in pop)).ravel()
    return grid, destinations, penalties, cells


def cell_minima(data, cells, reachable):
    live = cells[reachable]
    ids, groups = np.unique(live, return_inverse=True)
    result = np.full((len(ids), data.shape[-1]), INF, dtype=np.int32)
    np.minimum.at(result, groups, data[reachable])
    return result


def write_model(path, west, east, cells, inventory, score, rounds):
    # min over a cell of a.stock + a.loss bounds the cargo that could cross.
    # Subtracting the eastern terminal score gives another valid support row.
    weights = len(WEIGHTS)
    west = west.reshape(-1, weights)
    east = east.reshape(-1, weights)
    west_min = cell_minima(west + inventory, cells, west[:, 0] < INF)
    east_data = np.column_stack((east + inventory, east + inventory - score[:, None], -score))
    east_min = cell_minima(east_data, cells, east[:, 0] < INF)
    rows = []
    for i, a in enumerate(WEIGHTS):
        for slope in (0, 1):
            rows.append((west_min[:, i], east_min[:, i + slope * weights], slope, weighted(a, POP)))
    rows.append((np.zeros(len(west_min), dtype=int), east_min[:, -1], 1, 0))
    write_cell_model(path, rounds, rows)


def write_cell_model(path, rounds, rows):
    w = list(range(len(rows[0][0])))
    e = list(range(len(w), len(w) + len(rows[0][1])))
    z = len(w) + len(e)
    lines = [f'name: "{path.stem}"']
    lines.extend(f'variables {{ name: "cell_{i}" domain: [0, 1] }}' for i in range(z))
    upper = min(weighted(VALUE, POP), rounds * CAPACITY * max(VALUE))
    lines.append(f'variables {{ name: "score" domain: [0, {upper}] }}')
    for group in (w, e):
        lines.append(f'constraints {{ exactly_one {{ literals: {group} }} }}')
    for i, (west, east, slope, rhs) in enumerate(rows):
        coefs = list(map(int, west)) + list(map(int, east))
        terms = {j: c for j, c in enumerate(coefs) if c}
        if slope:
            terms[z] = slope
        lines.append(linear_constraint(f'cargo_{i}', terms, sum(min(c, 0) for c in coefs), rhs))
    lines.append(f'objective {{ vars: [{z}] coeffs: [-1] scaling_factor: -1 }}')
    path.write_text('\n'.join(lines) + '\n')


def future_value(value, leaving, destinations, prices):
    """Backward value on one bank with signed prices for each unit of cargo."""
    if leaving:
        value = value.ravel()[destinations].reshape(value.shape)
    for _ in range(CAPACITY):
        previous = value
        value = previous.copy()
        for axis, price in enumerate(prices):
            lo = [slice(None)] * 3
            hi = lo.copy()
            lo[axis], hi[axis] = slice(1, None), slice(None, -1)
            if not leaving:
                lo, hi, price = hi, lo, -price
            lo, hi = tuple(lo), tuple(hi)
            np.maximum(value[lo], previous[hi] + price, out=value[lo])
    return value


def midpoint_models(output, prefix, west, east, cells, inventory, score, destinations):
    # For any common continuation, cargo prices cancel between the banks.
    # The sum of their independently attainable future payoffs bounds its score.
    shape = west.shape[:3]
    west = west.reshape(-1, len(WEIGHTS))
    east = east.reshape(-1, len(WEIGHTS))
    reachable_w = west[:, 0] < INF
    reachable_e = east[:, 0] < INF
    past_w, past_e = west + inventory, east + inventory
    minima_w = cell_minima(past_w, cells, reachable_w)
    minima_e = cell_minima(past_e, cells, reachable_e)
    base = [(minima_w[:, i], minima_e[:, i], 0, weighted(a, POP)) for i, a in enumerate(WEIGHTS)]
    for rounds in range(max(12, (prefix + 2) // 2), 19):
        rows = base.copy()
        for price in ((0, 0, 0), (3, 3, 2), (6, 7, 6), VALUE, (7, 6, 4)):
            vw, ve = np.zeros(shape, dtype=np.int32), score.reshape(shape)
            for trip in range(2 * rounds - 1, prefix, -1):
                outbound = bool(trip % 2)
                vw = future_value(vw, outbound, destinations, price)
                ve = future_value(ve, not outbound, destinations, price)
            # z <= Vw + Ve. Also add each nonnegative slack from the
            # prefix inventory equation before taking the cellwise maxima.
            vw, ve = vw.reshape(-1, 1), ve.reshape(-1, 1)
            lower_w = cell_minima(np.column_stack((-vw, past_w - vw)), cells, reachable_w)
            lower_e = cell_minima(np.column_stack((-ve, past_e - ve)), cells, reachable_e)
            for i, rhs in enumerate([0, *(weighted(a, POP) for a in WEIGHTS)]):
                rows.append((lower_w[:, i], lower_e[:, i], 1, rhs))
        write_cell_model(output / f'mid-{prefix}-{rounds}.pbtxt', rounds, rows)


def generate(source, output, cell_width, prefix=None):
    if sha256(source.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError('expected the selected foxgeesecorn_19 FlatZinc with its original parameters')
    output.mkdir(parents=True, exist_ok=True)
    grid, destinations, penalties, cells = bank_geometry(POP, WEIGHTS, cell_width)
    inventory = np.column_stack([weighted(a, grid).ravel() for a in WEIGHTS])
    score = weighted(VALUE, grid).ravel()
    east = np.full(penalties.shape, INF, dtype=np.int32)
    west = east.copy()
    east[0, 0, 0] = 0
    west[POP] = 0
    for trip in range(1, 36):
        outbound = bool(trip % 2)
        west = transition(west, outbound, destinations, penalties, CAPACITY)
        east = transition(east, not outbound, destinations, penalties, CAPACITY)
        if trip == prefix:
            midpoint_models(output, prefix, west, east, cells, inventory, score, destinations)
            return
        if prefix is None and outbound and trip >= 23:
            rounds = (trip + 1) // 2
            write_model(output / f'bank-{rounds}.pbtxt', west, east, cells, inventory, score, rounds)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--cell-width', type=int, default=4)
    parser.add_argument('--prefix', type=int, choices=range(1, 35), metavar='1..34',
                        help='Join prefix inventory and remaining-trip bounds after this crossing')
    args = parser.parse_args()
    if args.cell_width < 1:
        parser.error('cell width must be positive')
    generate(args.source, args.output, args.cell_width, args.prefix)
