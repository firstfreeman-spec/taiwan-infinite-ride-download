import unittest
from pathlib import Path

import numpy as np


class Sway(unittest.TestCase):
    """由影片量得的晃動：首尾相接、沒有偏移，幅度不會讓畫面跳動。"""

    data = np.loadtxt(Path(__file__).with_name("sway.csv"), delimiter=",", skiprows=1)

    def test_shape_and_length(self):
        self.assertEqual(self.data.shape[1], 7)
        self.assertGreater(len(self.data), 20 * 30)
        self.assertTrue(np.isfinite(self.data).all())

    def test_loop_has_no_jump(self):
        step = np.abs(np.diff(self.data, axis=0)).max(axis=0)
        self.assertTrue((np.abs(self.data[0] - self.data[-1]) <= step).all())

    def test_centred_and_small(self):
        self.assertLess(np.abs(self.data.mean(axis=0)).max(), 0.01)
        self.assertLess(np.abs(self.data).max(), 4)


if __name__ == "__main__":
    unittest.main()
