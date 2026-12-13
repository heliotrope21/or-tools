"""Exhaustive small checks for odd-walk and lifted-cover separation."""
from itertools import product
import random
import unittest

from seymour_closure import SCALE, lifted_covers, odd_walks


class SeparationTest(unittest.TestCase):
    def test_mixed_cuts(self):
        rng = random.Random(183)
        counts = [0, 0]
        for n in range(4, 10):
            for _ in range(40):
                x = [rng.choice((0, 2500, 5000, 5000, 7500)) for _ in range(n)]
                rows = {frozenset(v for v in range(n) if rng.randrange(3) == 0)
                        for _ in range(30)}
                rows = [r for r in rows if sum(x[v] for v in r) >= SCALE]
                if not rows:
                    continue
                families = (odd_walks([sorted(r) for r in rows], x, SCALE),
                            lifted_covers(rows, x))
                covers = [bits for bits in product((0, 1), repeat=n)
                          if all(any(bits[v] for v in row) for row in rows)]
                for i, cuts in enumerate(families):
                    counts[i] += len(cuts)
                    for terms, k in cuts:
                        self.assertLess(sum(x[v] * w for v, w in terms), SCALE * k)
                        for bits in covers:
                            self.assertGreaterEqual(sum(bits[v] * w for v, w in terms), k)
        self.assertTrue(all(counts))


if __name__ == '__main__':
    unittest.main()
