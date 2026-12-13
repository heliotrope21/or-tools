"""Exhaustive checks for lifted covering cuts on small row groups."""
from itertools import product
import random
import unittest

from seymour_rank import SCALE, lift


class LiftTest(unittest.TestCase):
    def test_shared_zero_column(self):
        # Any two triangle vertices cover the rows. Column 3 alone also does.
        rows = [{0, 1, 3}, {1, 2, 3}, {0, 2, 3}]
        self.assertEqual(lift(rows, [SCALE // 2] * 3 + [0]),
                         (((0, 1), (1, 1), (2, 1), (3, 2)), 2))

    def test_random_groups(self):
        rng = random.Random(79)
        count = 0
        for n in range(3, 10):
            for _ in range(200):
                values = [rng.choice([0, 0, 2500, 3334, 5000, 5000, 7500])
                          for _ in range(n)]
                rows = [frozenset(i for i in range(n) if rng.randrange(2))
                        for _ in range(16)]
                rows = [r for r in rows if sum(values[v] for v in r) >= SCALE][:10]
                if not rows:
                    continue
                cut = lift(rows, values)
                if cut is None:
                    continue
                terms, k = cut
                self.assertLess(sum(values[v] * w for v, w in terms), SCALE * k)
                costs = (sum(bits[v] * w for v, w in terms)
                         for bits in product([0, 1], repeat=n)
                         if all(any(bits[v] for v in row) for row in rows))
                self.assertEqual(min(costs), k)
                count += 1
        self.assertGreater(count, 100)


if __name__ == '__main__':
    unittest.main()
