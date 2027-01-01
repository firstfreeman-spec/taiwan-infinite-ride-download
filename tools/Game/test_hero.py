import unittest

import numpy as np

import hero


class HeroTest(unittest.TestCase):
    def test_volume_ignores_the_open_neck(self):
        p = np.array([[x, y, z] for x in (0, 2) for y in (0, 3) for z in (0, 4)], float) + 7
        f = np.array([[0, 1, 3], [0, 3, 2], [4, 6, 7], [4, 7, 5], [0, 4, 5], [0, 5, 1], [2, 3, 7], [2, 7, 6], [0, 2, 6], [0, 6, 4]])  # 少了上面那一面
        self.assertAlmostEqual(hero.volume(p, f, np.array([8, 8.5, 11])), 24)


if __name__ == "__main__":
    unittest.main()
