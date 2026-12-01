"""Project reachable prefixes and leave the final crossings to CP-SAT."""

import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re

import numpy as np

from fox_bank_projection import CAPACITY, POP, SOURCE_HASH, VALUE, bank_geometry, future_value, weighted
from fox_route import banks_after, score_route
from reblock_prefix import linear_constraint


def cargo():
    return np.asarray([v for v in product(range(CAPACITY + 1), repeat=3) if sum(v) <= CAPACITY])


def guides(grid, destinations, trips):
    """Independent maximum signed cargo payoffs for the remaining crossings."""
    shape = grid.shape[1:]
    guides = []
    for prices in ((6, 7, 6), (3, 3, 2), (7, 6, 4), (0, 0, 0), VALUE):
        w, e = [None] * (trips + 1), [None] * (trips + 1)
        w[-1] = np.zeros(shape, dtype=np.int16)
        e[-1] = weighted(VALUE, grid).astype(np.int16)
        for t in reversed(range(trips)):
            w[t] = future_value(w[t + 1], t % 2 == 0, destinations, prices)
            e[t] = future_value(e[t + 1], t % 2 == 1, destinations, prices)
        guides.append(([v.ravel() for v in w], [v.ravel() for v in e]))
    return guides


def possible_score(guidance, time, w, e):
    return np.minimum.reduce([vw[time][w] + ve[time][e] for vw, ve in guidance])


def prefix_states(grid, destinations, guidance, stop, cutoff, folder):
    shape = grid.shape[1:]
    size = int(np.prod(shape))
    xyz = grid.reshape(3, size).T
    loads = cargo()
    shifts = loads @ np.array([shape[1] * shape[2], shape[2], 1])
    current = np.array([(size - 1) * size], dtype=np.int64)
    np.save(folder / 'layer-0.npy', current)
    for t in range(1, stop + 1):
        chunks = []
        for first in range(0, len(current), 3000):
            w, e = np.divmod(current[first:first + 3000], size)
            dep, rec = (w, e) if t % 2 else (e, w)
            allowed = np.ones((len(w), len(loads)), dtype=bool)
            for i, cap in enumerate(POP):
                allowed &= (xyz[dep, i, None] >= loads[:, i]) & (xyz[rec, i, None] + loads[:, i] <= cap)
            parent, load = np.nonzero(allowed)
            left = destinations[dep[parent] - shifts[load]]
            arrived = rec[parent] + shifts[load]
            keys = np.unique(left * size + arrived if t % 2 else arrived * size + left)
            w, e = np.divmod(keys, size)
            chunks.append(keys[possible_score(guidance, t, w, e) >= cutoff])
        current = np.unique(np.concatenate(chunks)) if chunks else np.array([], dtype=np.int64)
        np.save(folder / f'layer-{t}.npy', current)
        if not len(current):
            break
    return current


class SuffixModel:
    def __init__(self):
        self.variables = []
        self.constraints = []

    def var(self, name, low, high):
        index = len(self.variables)
        self.variables.append(f'variables {{ name: "{name}" domain: [{low}, {high}] }}')
        return index

    def row(self, name, terms, low, high, guard=None):
        self.constraints.append(linear_constraint(name, terms, low, high, guard))

    def stock(self, name):
        return [self.var(f'{name}_{i}', 0, n) for i, n in enumerate(POP)]

    def evolve(self, before, after, t):
        f, g, c = before
        # (conditions, losses). Each loss is either a constant or one of the
        # original counts. Multiple pure-species guards may describe an empty bank.
        cases = [
            ([({g: 1}, 1, POP[1]), ({f: 1, g: -1}, 1, POP[0])], (1, 0, 0)),
            ([({f: 1}, 1, POP[0]), ({g: 1, f: -1}, 0, POP[1])], (0, 'f', 0)),
            ([({f: 1}, 1, POP[0]), ({g: 1}, 0, 0), ({c: 1}, 1, POP[2])], (1, 0, 1)),
            ([({f: 1}, 0, 0), ({c: 1}, 1, POP[2]), ({g: 1, c: -1}, 1, POP[1])], (0, 1, 1)),
            ([({f: 1}, 0, 0), ({g: 1}, 1, POP[1]), ({c: 1, g: -1}, 0, POP[2])], (0, 0, 'g'))]
        for a, b in ((f, g), (f, c), (g, c)):
            cases.append(([({a: 1, b: 1}, 0, 0)], (0, 0, 0)))
        guards = []
        for i, (conditions, losses) in enumerate(cases):
            tag = f'predation_{t}_{i}'
            guard = self.var(tag, 0, 1)
            guards.append(guard)
            for terms, low, high in conditions:
                self.row(tag, terms, low, high, guard)
            for old, new, loss in zip(before, after, losses, strict=True):
                terms = {old: 1, new: -1}
                if isinstance(loss, str):
                    terms[{'f': f, 'g': g}[loss]] = -1
                    loss = 0
                self.row(tag, terms, loss, loss, guard)
        self.constraints.append(f'constraints {{ exactly_one {{ literals: {guards} }} }}')

    def step(self, dep, rec, t, last):
        left, arrived, eaten = self.stock(f'before_loss_{t}'), self.stock(f'arrived_{t}'), self.stock(f'after_loss_{t}')
        load = [self.var(f'cargo_{t}_{i}', 0, CAPACITY) for i in range(3)]
        self.row(f'capacity_{t}', dict.fromkeys(load, 1), 0, CAPACITY)
        for i, x in enumerate(load):
            self.row(f'depart_{t}', {dep[i]: 1, x: -1, left[i]: -1}, 0, 0)
            self.row(f'arrive_{t}', {rec[i]: 1, x: 1, arrived[i]: -1}, 0, 0)
        if t == last:
            # Only the receiving bank is scored. In descending value order,
            # either all stock of this species is shipped, or earlier goods
            # plus this species already fill the boat.
            occupied = {}
            for i in sorted(range(3), key=VALUE.__getitem__, reverse=True):
                occupied[load[i]] = 1
                full = self.var(f'final_capacity_{i}', 0, 1)
                self.row('boat_full', occupied, CAPACITY, CAPACITY, full)
                self.row('species_exhausted', {left[i]: 1}, 0, 0, -full - 1)
        self.evolve(left, eaten, t)
        return eaten, arrived


def write_suffix(path, states, grid, stop, trips, cutoff, guidance):
    if not len(states):
        path.write_text('constraints { bool_or {} }\n')
        return
    model = SuffixModel()
    west, east = model.stock('initial_west'), model.stock('initial_east')
    size = grid[0].size
    w, e = np.divmod(states, size)
    bounds = possible_score(guidance, stop, w, e)
    upper = int(bounds.max())
    score = model.var('score', cutoff, upper)
    # Equal western states share an eastern support domain. Equal domains can
    # share a selector. Include the conditional score bound as a coarse band.
    shape = grid.shape[1:]
    strides = [shape[1] * shape[2], shape[2], 1]
    wi, ei = model.var('west_id', 0, size - 1), model.var('east_id', 0, size - 1)
    for ids, stock in ((wi, west), (ei, east)):
        model.row('stock_id', {**dict(zip(stock, strides, strict=True)), ids: -1}, 0, 0)
    band = (bounds.astype(np.int64) + 3) // 4
    band_count = (upper + 3) // 4 + 1
    group_key = w * band_count + band
    order = np.lexsort((e, group_key))
    group_key, e = group_key[order], e[order]
    starts = np.r_[0, np.flatnonzero(np.diff(group_key)) + 1, len(group_key)]
    groups = {}
    for a, b in zip(starts[:-1], starts[1:], strict=True):
        west_id, bracket = divmod(int(group_key[a]), band_count)
        groups.setdefault((bracket, tuple(map(int, e[a:b]))), []).append(west_id)

    def support(var, values, guard):
        ranges = []
        for value in values:
            if ranges and value == ranges[-1] + 1:
                ranges[-1] = value
            else:
                ranges.extend((value, value))
        model.constraints.append(f'constraints {{ enforcement_literal: {guard} '
                                 f'linear {{ vars: [{var}] coeffs: [1] domain: {ranges} }} }}')

    branches = []
    minima = [[] for _ in range(6)]
    maxima = [[] for _ in range(6)]
    objective_bounds = []
    for (bracket, east_ids), west_ids in groups.items():
        choice = model.var(f'prefix_{len(branches)}', 0, 1)
        branches.append(choice)
        support(wi, west_ids, choice)
        support(ei, east_ids, choice)
        objective_bounds.append(min(4 * bracket, upper))
        for k, ids in enumerate((west_ids, east_ids)):
            for i, coordinates in enumerate(np.unravel_index(ids, shape)):
                minima[3 * k + i].append(int(coordinates.min()))
                maxima[3 * k + i].append(int(coordinates.max()))
    model.constraints.append(f'constraints {{ exactly_one {{ literals: {branches} }} }}')
    for var, lows, highs in zip(west + east, minima, maxima, strict=True):
        low_terms = {b: -v for b, v in zip(branches, lows, strict=True) if v}
        high_terms = {b: -v for b, v in zip(branches, highs, strict=True) if v}
        model.row('stock_min', {**low_terms, var: 1}, 0, max(POP))
        model.row('stock_max', {**high_terms, var: 1}, -max(POP), 0)
    terms = {b: -u for b, u in zip(branches, objective_bounds, strict=True)}
    model.row('remaining_value', {**terms, score: 1}, -weighted(VALUE, POP), 0)
    for t in range(stop + 1, trips + 1):
        if t % 2:
            west, east = model.step(west, east, t, trips)
        else:
            east, west = model.step(east, west, t, trips)
        for i, cap in enumerate(POP):
            model.row('surviving_stock', {west[i]: 1, east[i]: 1}, 0, cap)
        outbound_left = (trips + 1) // 2 - (t + 1) // 2
        for price in (0, *VALUE):
            # Fractional knapsack bound on remaining deliveries to this bank.
            terms = {score: 1, **{v: -a for v, a in zip(east, VALUE, strict=True)}}
            for i, v in enumerate(west):
                premium = max(0, VALUE[i] - price)
                if premium:
                    terms[v] = -premium
            model.row('remaining_deliveries', terms, -2 * weighted(VALUE, POP),
                      outbound_left * CAPACITY * price)
    model.row('final_value', {**dict(zip(east, VALUE, strict=True)), score: -1}, 0, 0)
    objective = f'objective {{ vars: [{score}] coeffs: [-1] scaling_factor: -1 }}'
    path.write_text('\n'.join(model.variables + model.constraints + [objective]) + '\n')
    print(f'{len(states)} viable prefixes, {len(groups)} support groups, suffix upper {bounds.max()}', flush=True)


def add_hint(model, states, stop, trips, cutoff, route):
    loads = json.loads(route.read_text())
    _, score = score_route(loads)
    if len(loads) != trips or score < cutoff:
        raise ValueError('the reference must meet the cutoff at this horizon')
    west, east = banks_after(loads[:stop])
    shape = tuple(cap + 1 for cap in POP)
    w = int(np.ravel_multi_index(west, shape))
    e = int(np.ravel_multi_index(east, shape))
    key = w * int(np.prod(shape)) + e
    if key not in states:
        raise ValueError('a feasible reference prefix was lost')
    text = model.read_text()
    indices = {v: i for i, v in enumerate(re.findall(r'^variables \{ name: "([^"]+)"', text, re.M))}
    hint = {indices['west_id']: w, indices['east_id']: e, indices['score']: score}
    for bank, stock in (('west', west), ('east', east)):
        hint.update({indices[f'initial_{bank}_{i}']: x for i, x in enumerate(stock)})
    for t in range(stop + 1, trips + 1):
        hint.update({indices[f'cargo_{t}_{i}']: x for i, x in enumerate(loads[t-1])})
    model.write_text(text + f'solution_hint {{ vars: {list(hint)} values: {list(hint.values())} }}\n')


def generate(source, folder, rounds, tail, cutoff, hint=None):
    if sha256(source.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError('expected the selected foxgeesecorn_19 instance')
    trips = 2 * rounds - 1
    if not 1 <= tail <= trips:
        raise ValueError('the suffix must fit the horizon')
    folder.mkdir(parents=True, exist_ok=False)
    grid, destinations, _, _ = bank_geometry(POP, (VALUE,), 1)
    guidance = guides(grid, destinations, trips)
    states = prefix_states(grid, destinations, guidance, trips - tail, cutoff, folder)
    write_suffix(folder / 'suffix.pbtxt', states, grid, trips - tail, trips, cutoff, guidance)
    if hint is not None:
        add_hint(folder / 'suffix.pbtxt', states, trips - tail, trips, cutoff, hint)


def recover(source, folder, rounds, tail, report, route):
    if sha256(source.read_bytes()).hexdigest() != SOURCE_HASH:
        raise ValueError('unexpected original FlatZinc')
    result = json.loads(report.read_text())
    model = folder / 'suffix.pbtxt'
    if (Path(result['instance']).resolve() != model.resolve() or result['returncode'] != 10
            or result['status'] not in ('FEASIBLE', 'OPTIMAL')):
        raise ValueError('a feasible CP-SAT response from this suffix model is required')
    names = re.findall(r'^variables \{ name: "([^"]+)"', model.read_text(), re.M)
    response = (report.parent / result['response']).read_text()
    values = dict(zip(names, map(int, re.findall(r'^solution: (-?\d+)$', response, re.M)), strict=True))
    grid, destinations, _, _ = bank_geometry(POP, (VALUE,), 1)
    shape = grid.shape[1:]
    size = int(np.prod(shape))
    xyz = grid.reshape(3, size).T
    loads = cargo()
    strides = np.array([shape[1] * shape[2], shape[2], 1])
    w, e = values['west_id'], values['east_id']
    trips = 2 * rounds - 1
    stop = trips - tail
    prefix = []
    for t in range(stop, 0, -1):
        previous = np.load(folder / f'layer-{t-1}.npy')
        eaten, arrived = (w, e) if t % 2 else (e, w)
        for before_loss in np.flatnonzero(destinations == eaten):
            allowed = loads[np.all((xyz[before_loss] + loads <= POP) & (loads <= xyz[arrived]), axis=1)]
            offsets = allowed @ strides
            dep, rec = before_loss + offsets, arrived - offsets
            keys = dep * size + rec if t % 2 else rec * size + dep
            indices = np.searchsorted(previous, keys)
            match = np.flatnonzero(previous[np.minimum(indices, len(previous) - 1)] == keys)
            if len(match):
                j = match[0]
                prefix.append(allowed[j].tolist())
                w, e = divmod(int(keys[j]), size)
                break
        else:
            raise ValueError(f'CP-SAT prefix state has no predecessor on crossing {t}')
    if (w, e) != (size - 1, 0):
        raise ValueError('the reconstructed prefix must start at the original banks')
    suffix = [[values[f'cargo_{t}_{i}'] for i in range(3)] for t in range(stop + 1, trips + 1)]
    schedule = [*reversed(prefix), *suffix]
    east, score = score_route(schedule)
    if score != values['score'] or score != int(result['objective']):
        raise ValueError('the full route must achieve the reported suffix objective')
    route.write_text(json.dumps(schedule) + '\n')
    print(f'{trips} trips verified from the original stock, eastern bank {east}, score {score}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--rounds', type=int, required=True, choices=range(1, 19))
    parser.add_argument('--tail', type=int, default=6)
    parser.add_argument('--cutoff', type=int, required=True)
    parser.add_argument('--hint', type=Path, help='Optional verified route for this horizon')
    parser.add_argument('--recover', nargs=2, type=Path, metavar=('RESULT', 'ROUTE'),
                        help='Recover a complete cargo route from a feasible suffix response')
    args = parser.parse_args()
    if args.recover:
        recover(args.source, args.output, args.rounds, args.tail, *args.recover)
    else:
        generate(args.source, args.output, args.rounds, args.tail, args.cutoff, args.hint)
