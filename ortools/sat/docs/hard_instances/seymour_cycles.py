"""Separate odd walks in the covering matrix using a scaled fractional guide."""

import argparse
from collections import Counter
from heapq import heappop, heappush
from itertools import combinations
from pathlib import Path
import re

from seymour_reduce import build, load, reduce_cover


def separate(rows, values, scale):
    # Traversing row R from u to v costs its slack plus the fractional
    # mass of R outside {u,v}. Round up half the aggregate inequality.
    graph = [dict() for _ in values]
    for i, row in enumerate(rows):
        mass = sum(values[j] for j in row)
        if mass < scale:
            raise ValueError('guide violates a row')
        for u, v in combinations(row, 2):
            cost = 2 * mass - scale - values[u] - values[v]
            if cost < scale and (v not in graph[u] or graph[u][v][0] > cost):
                graph[u][v] = graph[v][u] = cost, i
    found = set()
    for root, value in enumerate(values):
        if not 0 < value < scale:
            continue
        start = 2 * root
        dist = {start: 0}
        prev = {}
        queue = [(0, start)]
        while queue:
            d, state = heappop(queue)
            if d != dist[state]:
                continue
            if state == start + 1:
                counts = Counter()
                length = 0
                while state != start:
                    state, row_id = prev[state]
                    counts.update(rows[row_id])
                    length += 1
                terms = tuple(sorted((j, (a + 1) // 2) for j, a in counts.items()))
                lower = (length + 1) // 2
                if sum(values[j] * a for j, a in terms) < scale * lower:
                    found.add((terms, lower))
                break
            for v, (weight, row_id) in graph[state // 2].items():
                nxt = 2 * v + 1 - state % 2
                if d + weight < dist.get(nxt, scale):
                    dist[nxt] = d + weight
                    prev[nxt] = state, row_id
                    heappush(queue, (d + weight, nxt))
    return sorted(found)


def generate(source, output, response, hint):
    _, rows = reduce_cover(load(source))
    ids = {v: i for i, v in enumerate(sorted(set().union(*rows)))}
    indexed = [sorted(ids[v] for v in row) for row in rows]
    scale = 10000
    if not response:
        with output.open('w') as out:
            for v in ids:
                print(f'variables {{ name: "{v}" domain: [0, {scale}] }}', file=out)
            for row in indexed:
                print(f'constraints {{ linear {{ vars: {row} coeffs: {[1]*len(row)} domain: [{scale}, {scale*len(row)}] }} }}', file=out)
            print(f'objective {{ vars: {list(ids.values())} coeffs: {[1]*len(ids)} }}', file=out)
        return
    values = list(map(int, re.findall(r'^solution: (-?\d+)$', response.read_text(), re.M)))
    if len(values) != len(ids) or not all(0 <= v <= scale for v in values):
        raise ValueError('invalid guide vector')
    cuts = separate(indexed, values, scale)
    build(source, output, hint)
    with output.open('a') as out:
        for terms, lower in cuts:
            indices, coefs = zip(*terms)
            print(f'constraints {{ linear {{ vars: {list(indices)} coeffs: {list(coefs)} domain: [{lower}, {sum(coefs)}] }} }}', file=out)
    print(len(cuts), 'violated odd-walk cuts')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--response', type=Path)
    parser.add_argument('--hint', type=Path)
    args = parser.parse_args()
    generate(args.source, args.output, args.response, args.hint)
