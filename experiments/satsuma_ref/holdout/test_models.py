"""Exhaustive checks on tiny instances, independent of raw data and solvers."""

from itertools import combinations, combinations_with_replacement, product
import operator
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import models
    import packing
finally:
    sys.path.pop(0)


def satisfies(rows, values):
    # An independent evaluator also rejects unknown row operators.
    compare = {"E": operator.eq, "L": operator.le, "G": operator.ge}
    return all(compare[op](sum(a * values[i] for i, a in terms), rhs)
               for op, rhs, terms in rows)


def indicators(assignment, m):
    return [int(j == c) for c in assignment for j in range(m)]


def adjacency(n, edges):
    adj = [set() for _ in range(n)]
    for u, v in edges:
        adj[u].add(v)
        adj[v].add(u)
    return adj


class ColoringTest(unittest.TestCase):
    def test_all_five_vertex_graphs(self):
        pairs = list(combinations(range(5), 2))
        for flags in product((0, 1), repeat=len(pairs)):
            edges = [e for e, flag in zip(pairs, flags) if flag]
            adj = adjacency(5, edges)
            cuts = models.color_cuts(adj)
            self.assertEqual(sorted(set(cuts)), cuts)
            coloring = models.color_ub(adj)
            self.assertTrue(all(coloring[u] != coloring[v] for u, v in edges))
            for q, k in cuts:
                self.assertEqual(len(q), len(set(q)))
                if k == 1:
                    self.assertTrue(all(v in adj[u] for u, v in combinations(q, 2)))
                else:
                    self.assertEqual(len(q), 2 * k + 1)
            # A single active color class can be any independent set.
            for subset in product((0, 1), repeat=5):
                if not any(subset[u] and subset[v] for u, v in edges):
                    for q, k in cuts:
                        self.assertLessEqual(sum(subset[v] for v in q), k)

    def test_cycle_path_prefix_and_clique_priority(self):
        cycle = [(i, (i + 1) % 5) for i in range(5)]
        self.assertEqual(models.color_cuts(adjacency(7, cycle + [(0, 5), (5, 6)])),
                         [((0, 1, 2, 3, 4), 2)])
        triangle = [(5, 6), (6, 7), (7, 5)]
        self.assertEqual(models.color_cuts(adjacency(8, cycle + triangle)),
                         [((5, 6, 7), 1)])
        even = [(i, (i + 1) % 6) for i in range(6)]
        self.assertEqual(models.color_cuts(adjacency(6, even)), [])

    def test_activation_and_global_lower_bound(self):
        for n, edges, lower in [(3, [], 1), (4, [(0, 1)], 2),
                                (4, list(combinations(range(4), 2)), 4),
                                (6, [(i, (i + 1) % 5) for i in range(5)], 3)]:
            text = f"p edge {n} {len(edges)}\n" + "".join(
                f"e {u+1} {v+1}\n" for u, v in edges)
            with patch.object(Path, "read_text", return_value=text):
                _, _, _, _, m, ub, cost, rows, extra, info = models.graph("tiny")
            self.assertEqual(info["lb_value"], lower)
            self.assertEqual(extra[-1], ("G", lower, [(j, 1) for j in range(m)]))
            self.assertTrue(all(op == "L" and rhs == 0 for op, rhs, _ in extra[:-1]))
            self.assertFalse(satisfies(rows, [0] * len(ub)))
            for a in product(range(m), repeat=n):
                proper = all(a[u] != a[v] for u, v in edges)
                x = indicators(a, m)
                for y in product((0, 1), repeat=m):
                    valid = proper and all(y[c] for c in a)
                    values = list(y) + x
                    self.assertEqual(satisfies(rows, values), valid)
                    if valid:
                        self.assertTrue(satisfies(extra, values))
                        self.assertEqual(models.check_vector(ub, cost, rows + extra, values),
                                         sum(y))


class AssignmentTest(unittest.TestCase):
    def test_minimal_covers(self):
        self.assertEqual(models.covers([1, 2, 3], 6), [])
        self.assertEqual(models.covers([7, 2, 3], 6), [(0,)])
        for weights in product(range(1, 5), repeat=4):
            for cap in range(1, 9):
                cuts = models.covers(weights, cap)
                self.assertEqual(sorted(set(cuts)), cuts)
                self.assertEqual(bool(cuts), sum(weights) > cap)
                for q in cuts:
                    total = sum(weights[i] for i in q)
                    self.assertGreater(total, cap)
                    self.assertTrue(all(total - weights[i] <= cap for i in q))
                for bits in product((0, 1), repeat=4):
                    if sum(w * b for w, b in zip(weights, bits)) <= cap:
                        for q in cuts:
                            self.assertLessEqual(sum(bits[i] for i in q), len(q) - 1)

    def test_agent_specific_capacity_and_profit_sign(self):
        # Two agents and three jobs. A weight sum equal to capacity is legal.
        record = "2 3  7 8 9  4 3 2  2 3 4  4 2 1  5 4 "
        with patch.object(Path, "read_text", return_value="5 " + record * 5):
            _, _, _, _, _, ub, cost, rows, extra, _ = next(models.gap_cases())
        self.assertTrue(extra)
        self.assertTrue(all(op == "L" and rhs == len(terms) - 1
                            for op, rhs, terms in extra))
        for x in product((0, 1), repeat=6):
            a, b = x[::2], x[1::2]
            valid = (all(i + j == 1 for i, j in zip(a, b)) and
                     2*a[0] + 3*a[1] + 4*a[2] <= 5 and 4*b[0] + 2*b[1] + b[2] <= 4)
            self.assertEqual(satisfies(rows, x), valid)
            if valid:
                self.assertTrue(satisfies(extra, x))
                profit = 7*a[0] + 8*a[1] + 9*a[2] + 4*b[0] + 3*b[1] + 2*b[2]
                self.assertEqual(models.check_vector(ub, cost, rows + extra, x), -profit)


class PackingTest(unittest.TestCase):
    def test_all_four_item_packings(self):
        m = 4
        for cap in range(1, 7):
            for weights in combinations_with_replacement(range(1, cap + 1), 4):
                extra, bounds, _ = packing._packing_cuts(list(weights), cap, m)
                self.assertEqual(len(extra), len({(op, rhs, tuple(terms))
                                                   for op, rhs, terms in extra}))
                self.assertIn(("G", max(bounds.values()), [(j, 1) for j in range(m)]),
                              extra)
                for a in product(range(m), repeat=4):
                    loads = [0] * m
                    for w, j in zip(weights, a):
                        loads[j] += w
                    if max(loads) > cap:
                        continue
                    y = [int(load > 0) for load in loads]
                    self.assertLessEqual(max(bounds.values()), sum(y))
                    self.assertTrue(satisfies(extra, y + indicators(a, m)))

    def test_threshold_boundaries(self):
        # At t=3, keep weights t and C-t, drop t-1 and lift C-t+1.
        weights = [8] * 6 + [3, 7, 2]
        m = 7
        extra, bounds, t = packing._packing_cuts(weights, 10, m)
        self.assertEqual((t, bounds["volume"], bounds["threshold"]), (3, 6, 7))
        for j in range(m):
            terms = [(j, -10)] + [(m + i*m + j, w)
                                  for i, w in enumerate([10] * 6 + [3, 7])]
            self.assertIn(("L", 0, terms), extra)
        self.assertEqual(packing._packing_cuts([6, 6, 5], 10, 3)[2], 5)
        self.assertIsNone(packing._packing_cuts([1, 1], 1, 2)[2])

    def test_large_items_strict_threshold(self):
        for k in range(1, 7):
            cap = 420  # Divisible by every k+1.
            w = cap // (k + 1)
            weights = [w, w + 1] * (k + 1)
            extra, bounds, _ = packing._packing_cuts(weights, cap, 4)
            self.assertEqual(bounds[f"large_{k}"], 2)
            for j in range(4):
                terms = [(j, -k)] + [(4 + 4*i + j, 1) for i in range(1, len(weights), 2)]
                self.assertIn(("L", 0, terms), extra)

    def test_all_five_job_loads(self):
        for weights in combinations_with_replacement(range(1, 6), 5):
            for m in range(1, 4):
                bounds = packing._load_bounds(weights, m)
                for a in product(range(m), repeat=5):
                    loads = [0] * m
                    for w, j in zip(weights, a):
                        loads[j] += w
                    self.assertLessEqual(max(bounds.values()), max(loads))
        self.assertEqual(packing._load_bounds([7] * 5, 2)["pigeonhole_2"], 21)
        self.assertNotIn("pigeonhole_2", packing._load_bounds([7] * 4, 2))

    def test_integerization_and_witnesses(self):
        text = "8\n" + "".join(f"id{i} 10.0 6 0\n6.1 5.9 5.0 4.1 3.9 3.0\n"
                                for i in range(8))
        with patch.object(Path, "read_text", return_value=text):
            cases = list(packing.cases())
        self.assertEqual(len(cases), 14)
        for _, family, _, n, m, ub, cost, rows, extra, info in cases:
            self.assertEqual(info["weights"], [61, 59, 50, 41, 39, 30])
            self.assertEqual((info["scale"], info["capacity"]), (10, 100))
            load = family == "load"
            upper = info["ub_value"]
            if load:
                self.assertEqual(m, n // 3)
                self.assertGreater(info["lb_value"], info["capacity"])
                self.assertEqual(extra, [("G", info["lb_value"], [(0, 1)])])
            for a in product(range(m), repeat=n):
                loads = [0] * m
                for w, j in zip(info["weights"], a):
                    loads[j] += w
                x = indicators(a, m)
                if load:
                    self.assertFalse(satisfies(rows, [max(loads) - 1] + x))
                    self.assertTrue(satisfies(rows + extra, [max(loads)] + x))
                else:
                    y = [int(v > 0) for v in loads]
                    self.assertEqual(satisfies(rows + extra, y + x), max(loads) <= 100)
            values = ([upper] if load else [1] * m) + indicators(info["assignment"], m)
            self.assertEqual(models.check_vector(ub, cost, rows + extra, values), upper)


if __name__ == "__main__":
    unittest.main()
