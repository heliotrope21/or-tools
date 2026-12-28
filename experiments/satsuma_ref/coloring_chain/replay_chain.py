"""Replay bounded Kempe retries on coloring BIPs after all M starts failed.

The replay assumes uninterrupted attempts. It reconstructs the graph from the
original BIP and recomputes neighbor color sets after every change.
"""

from itertools import permutations
from pathlib import Path
import sys

_paths = sys.path.copy()
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from coloring_retry.replay_retry import get_edges, replay
finally:
    sys.path[:] = _paths


def _component(adj, colored, v, c, d):
    """Union of all c,d components meeting the c-colored neighbors of v."""
    region = {u for u in adj[v] if colored.get(u) == c}
    frontier = region.copy()
    while frontier:
        u = frontier.pop()
        for w in adj[u]:
            if w not in region and colored.get(w) in (c, d):
                region.add(w)
                frontier.add(w)
    return region


def _attempt(adj, seed, columns, side, start):
    k = len(seed)
    palette = set(range(k))
    order = list(range(k))
    if start == 1:
        order.reverse()
    elif start >= 2:
        shift = 1 if start == 2 else k // 2
        order = order[shift:] + order[:shift]
    colored = dict(zip(seed, order))
    pending = set(range(len(adj))) - colored.keys()
    # All three budgets span the entire start. Rejected pairs also count.
    repairs = swaps = pairs = 0

    def used(v):
        return {colored[u] for u in adj[v] if u in colored}

    def score(v):
        degree = len(adj[v] & pending) if start in (1, 2) else len(adj[v])
        return len(used(v)), degree, v if start % 2 else -v

    while pending:
        v = max(pending, key=score)
        free = palette - used(v)
        if not free and repairs < 4:
            for c in range(k):
                blockers = [u for u in adj[v] if colored.get(u) == c]
                if len(blockers) != 1 or blockers[0] in seed:
                    continue
                u = blockers[0]
                alternative = palette - used(u) - {c}
                if alternative:
                    colored[u] = min(alternative)
                    repairs += 1
                    free = palette - used(v)
                    assert free == {c}
                    break
        if not free and swaps < 4:
            for c, d in permutations(range(k), 2):
                if pairs == 64:
                    break
                pairs += 1
                region = _component(adj, colored, v, c, d)
                if not region.isdisjoint(seed):
                    continue
                if any(colored[u] == d for u in region & adj[v]):
                    continue
                for u in region:
                    colored[u] = d if colored[u] == c else c
                swaps += 1
                free = palette - used(v)
                assert free == {c}
                break
        if not free:
            return None, swaps
        colored[v] = min(free)
        pending.remove(v)

    # M already checked any completed start with no Kempe move.
    if not swaps:
        return None, swaps
    offset = columns - k if start >= 2 else 0
    chosen = tuple(colored[i] + offset if adj[i] else 0 for i in range(len(adj)))
    if (side and chosen[0] == 0) or set(chosen) != set(range(offset, offset + k)):
        return None, swaps
    return chosen, swaps


def replay_chain(e, path):
    """Return the winning one-based start, or zero, and swaps over all starts.

    Call only after the greedy attempt and all four M starts have failed.
    The chosen columns are zero-based, in original row order.
    """
    if not __debug__:
        raise RuntimeError("Replay requires assertions")
    n, m = e["n"], e["columns"]
    if e["family"] != "color":
        raise ValueError("Expected a coloring BIP")
    if not (2 <= n <= 256 and 3 <= m <= 128 and e["main_rows"] <= 500000):
        raise ValueError("Input exceeds the H++ graph recognition limits")
    side = e.get("variant") == "side"
    edges = get_edges(e, Path(path))
    seed, _, greedy = replay(n, m, edges, side)
    assert greedy is None
    adj = [set() for _ in range(n)]
    for i, j in edges:
        adj[i].add(j)
        adj[j].add(i)
    swaps = 0
    for start in range(4):
        chosen, moves = _attempt(adj, seed, m, side, start)
        swaps += moves
        if chosen is not None:
            assert all(chosen[i] != chosen[j] for i, j in edges)
            return dict(k=len(seed), winner=start + 1, tries=start + 1,
                        swaps=swaps, chosen=chosen)
    return dict(k=len(seed), winner=0, tries=4, swaps=swaps, chosen=None)
