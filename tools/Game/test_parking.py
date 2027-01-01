"""路邊停車：不壓路面、不碰房屋與電桿、不互相重疊，同樣的地圖排出來相同。"""

import unittest
from types import SimpleNamespace

import numpy as np
from scipy.spatial import cKDTree

import parking


def guide(town=1.0):
    y = np.arange(20, 980, 2.0)
    ways = []
    for x, sign in ((500.0, 1), (500.0, -1)):
        p = np.column_stack([np.full(len(y), x), y[::sign], np.full(len(y), 5.0)])
        ways.append({"p": p, "right": np.tile([float(sign), 0.0], (len(y), 1)), "s": y - 20, "bridge": np.zeros(len(y), bool), "tunnel": np.zeros(len(y), bool)})
    return SimpleNamespace(ways=ways, tree=cKDTree(ways[0]["p"][:, :2]), town=lambda xy: np.full(len(xy), town))


class Parking(unittest.TestCase):
    def setUp(self):
        self.h, self.empty = np.full((1001, 1001), 5.0), np.zeros((1001, 1001))

    def run_place(self, town=1.0, roof=None, streets=None, boats=np.empty((0, 2)), objects=None, h=None, rails=()):
        pick = lambda x: self.empty if x is None else x
        return parking.place(0, 0, self.h if h is None else h, pick(roof), pick(streets), guide(town), boats, objects or {}, rails)

    def test_off_the_road_and_apart(self):
        found = self.run_place()
        flat = [(name, *x) for name, v in found.items() for x in v]
        self.assertGreater(len(flat), 60)
        boxes = []
        for name, e, n, z, yaw, _ in flat:
            ahead = np.array([np.sin(np.radians(yaw)), np.cos(np.radians(yaw))])
            box = parking._spots(np.array([e, n]), ahead, parking.AUTO if "car" in name else parking.SCOOTER)
            self.assertGreater(np.abs(box[:, 0] - 500).min(), parking.HALF)
            self.assertEqual(z, 5)
            boxes.append(box)
        for i, a in enumerate(boxes):
            for b in boxes[i + 1 :]:
                self.assertGreater(np.hypot(*(a[:, None] - b[None]).reshape(-1, 2).T).min(), 0.25)

    def test_same_every_time(self):
        self.assertEqual(self.run_place(), self.run_place())

    def test_three_ways_to_park(self):
        yaw = np.array([x[3] for name, v in self.run_place().items() if "scooter" in name for x in v]) % 180  # 對向車道轉 180 度後相同
        off = np.array([np.abs((yaw - a + 90) % 180 - 90) for a in parking.LEANS])
        self.assertLess(off.min(0).max(), 4)
        slant, square, along = np.bincount(off.argmin(0), minlength=3)
        self.assertGreater(min(slant, square, along), 0)
        self.assertGreater(slant, along)

    def test_port_is_busier_than_the_coast(self):
        count = lambda **k: sum(map(len, self.run_place(**k).values()))
        self.assertGreater(count(town=0, boats=np.array([[520.0, y] for y in range(0, 1000, 100)])), 5 * max(count(town=0), 1))

    def test_keeps_clear(self):
        wall = self.empty.copy()
        wall[:, 505:] = 1
        self.assertTrue(all(x[0] < 500 for v in self.run_place(roof=wall).values() for x in v))
        self.assertTrue(all(x[0] < 500 for v in self.run_place(streets=wall).values() for x in v))
        slope = self.h - np.maximum(np.arange(1001) - 504, 0) * 0.5
        self.assertTrue(all(x[0] < 505.5 for v in self.run_place(h=slope).values() for x in v))
        rail = np.column_stack([np.full(401, 504.05), np.arange(300, 500.1, 0.5)])
        found = [x for v in self.run_place(rails=[rail]).values() for x in v]
        self.assertFalse([x for x in found if x[0] > 500 and 299 < x[1] < 501])
        self.assertTrue([x for x in found if x[0] > 500 and x[1] > 510])
        poles = {"pole": [[505.1, float(y), 5, 0, 1] for y in range(0, 1000, 10)]}
        for v in self.run_place(objects=poles).values():
            for x in v:
                self.assertGreater(min(np.hypot(x[0] - p[0], x[1] - p[1]) for p in poles["pole"]), 0.45)


if __name__ == "__main__":
    unittest.main()
