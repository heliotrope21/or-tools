"""Independently replay H++ and bounded retries on the frozen coloring BIPs.

This covers complete attempts without a time-limit interruption. All graph and
candidate information comes from the BIP, never from the reference assignment.
"""

from pathlib import Path
import sys

# The legacy verifier uses sibling imports. Keep these paths local to its load.
_paths = sys.path.copy()
try:
    _root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(_root / "slack_primal"), str(_root)]
    from slack_primal.verify import get_edges, replay
finally:
    sys.path[:] = _paths


def _attempt(adj, seed, columns, side, start, allow_repairs):
    """Recompute neighbor color sets after each step, including any repair."""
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
    repairs = 0

    def used(v):
        return {colored[u] for u in adj[v] if u in colored}

    def score(v):
        degree = len(adj[v] & pending) if start in (1, 2) else len(adj[v])
        return len(used(v)), degree, v if start % 2 else -v

    while pending:
        v = max(pending, key=score)
        free = palette - used(v)
        if not free and allow_repairs and repairs < 4:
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
        if not free:
            return None, repairs
        colored[v] = min(free)
        pending.remove(v)

    offset = columns - k if start >= 2 else 0
    # A row without a common edge uses its first cell even after a restart.
    chosen = tuple(colored[i] + offset if adj[i] else 0 for i in range(len(adj)))
    if (side and chosen[0] == 0) or set(chosen) != set(range(offset, offset + k)):
        return None, repairs
    return chosen, repairs


def replay_retry(e, path, level):
    """Return retry counts and a zero-based row-to-column tuple, or None.

    The reason always describes the initial H++ attempt. Winner is one-based
    for a successful retry and zero otherwise. Repairs include failed starts.
    """
    if not __debug__:
        raise RuntimeError("Replay requires assertions")
    if e["family"] != "color" or level not in (0, 1, 2, 3):
        raise ValueError("Expected a coloring BIP and a retry level in 0..3")
    n, m = e["n"], e["columns"]
    if not (2 <= n <= 256 and 3 <= m <= 128 and e["main_rows"] <= 500000):
        raise ValueError("Input exceeds the H++ graph recognition limits")
    side = e.get("variant") == "side"
    edges = get_edges(e, Path(path))
    seed, reason, chosen = replay(n, m, edges, side)
    tries = repairs = winner = 0
    if level and chosen is None:
        adj = [set() for _ in range(n)]
        for i, j in edges:
            adj[i].add(j)
            adj[j].add(i)
        for start in range(4 if level == 3 else 1):
            tries += 1
            chosen, moves = _attempt(adj, seed, m, side, start, level >= 2)
            repairs += moves
            if chosen is not None:
                winner = tries
                break
    if chosen is not None:
        assert len(chosen) == n and min(chosen) >= 0 and max(chosen) < m
        assert len(set(chosen)) == len(seed)
        assert all(chosen[i] != chosen[j] for i, j in edges)
        assert not side or chosen[0] != 0
    return dict(tries=tries, winner=winner, repairs=repairs,
                early=chosen is not None, k=len(seed), reason=reason, chosen=chosen)
