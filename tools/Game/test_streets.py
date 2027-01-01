import math
import unittest

import numpy as np

import island
import streets

A = np.linspace(0, math.tau, 1200, endpoint=False)
PATH = np.column_stack([185500 + 300 * np.cos(A), 2470500 + 300 * np.sin(A), np.full(1200, 10.0)])


class Fake:
    """一條由環島公路往內的街道，和一條離得很遠的。"""

    def ways(self, test):
        for k, line in enumerate((np.array([[185800.0, 2470500], [185760, 2470500], [185700, 2470510]]), np.array([[180000.0, 2470500], [180100, 2470500]]))):
            x = {"tags": {"highway": "residential"}, "nodes": [k * 10 + j for j in range(len(line))], "id": k}
            if test(x["tags"]):
                yield x, line


class StreetTest(unittest.TestCase):
    def setUp(self):
        self.ring = streets.Ring(PATH)
        self.parts = streets.shape(streets.trace(Fake(), self.ring), self.ring, lambda xy: np.full(len(xy), 14.0))

    def test_only_nearby_streets_join_the_ring(self):
        self.assertEqual(len(self.parts), 1)
        self.assertEqual(self.parts[0]["open"], [True, False])
        gate = streets.mouths(self.parts)
        self.assertEqual(len(gate), 1)
        self.assertLess(np.hypot(*(gate[0, :2] - [185800, 2470500])), 5)
        self.assertGreater(gate[0, 2], self.parts[0]["p"][-1, 3] + 1)  # 路口比街道寬

    def test_street_meets_the_ring_level(self):
        p = self.parts[0]["p"]
        self.assertAlmostEqual(p[0, 2], 10, delta=0.1)
        self.assertAlmostEqual(p[-1, 2], 14, delta=0.1)
        self.assertLess(np.abs(np.diff(p[:, 2])).max() / 0.5, 0.6)

    def test_ground_lies_below_the_pavement_and_tiles_agree(self):
        h = np.full((1001, 1001), 14.0)
        land = np.ones(h.shape, bool)
        new = streets.grade(h, 185000, 2470000, self.parts, self.ring, land)
        c, r = np.rint(self.parts[0]["p"][10:, :2] - [185000, 2470000]).astype(int).T
        self.assertTrue((new[r, c] < self.parts[0]["p"][10:, 2]).all())
        other = streets.grade(h, 185000, 2469600, self.parts, self.ring, land)
        np.testing.assert_allclose(new[:601], other[400:])

    def test_paint_lies_on_the_pavement(self):
        paver = streets.Paver(self.parts, self.ring, "tw121_185_2470", {"停": [(0, 1, 0, 1)]})
        looks = [(name, ()) for name in ("road", "white", "yellow", "iron", "collar")]
        paver.street(self.parts[0], *looks)
        road, white = (np.vstack([x[0] for x in paver.rows[k]]) for k in looks[:2])
        from scipy.interpolate import LinearNDInterpolator

        gap = white[:, 2] - LinearNDInterpolator(road[:, :2], road[:, 2])(white[:, :2])
        gap = gap[np.isfinite(gap)]
        self.assertGreaterEqual(len(gap), 20)
        self.assertGreater(gap.min(), 0)  # 不埋進路面，也不浮起來
        self.assertLess(gap.max(), 0.05)
        self.assertTrue(all(len(i) and i.max() < len(p) for p, _, i in paver.rows[looks[0]]))

    def test_crossing_streets_share_one_level(self):
        t = np.arange(-30, 30.01, 0.5)
        parts = []
        for n, (d, slope) in enumerate((([1.0, 0.0], 0.06), ([0.0, 1.0], -0.05))):
            p = np.column_stack([185500 + t * d[0], 2470500 + t * d[1], 14 + t * slope, np.full(len(t), 2.5)])
            parts.append({"p": p, "d": np.tile(d, (len(t), 1)), "mouth": np.full(len(t), 99.0), "open": [False, False], "isle": False, "kind": "residential", "name": "", "key": n})
        every = streets.Levels(parts)
        x, y = np.meshgrid(np.linspace(-2.5, 2.5, 11), np.linspace(-2.5, 2.5, 11))
        xy = np.column_stack([185500 + x.ravel(), 2470500 + y.ravel()])
        np.testing.assert_allclose(every.at(0, xy), every.at(1, xy), atol=1e-6)  # 沒有共用高度時，轉角會差 27 公分
        away = parts[0]["p"][:20]
        np.testing.assert_allclose(every.at(0, away[:, :2]), away[:, 2], atol=1e-6)  # 離路口遠的地方不變

    def test_rocks_keep_to_the_beach(self):
        sand, h = np.zeros((6001, 6001), bool), np.ones((6001, 6001), "f4")
        sand[2700:2730, 3500:3560] = True
        out = streets.rocks(sand, h, self.ring, np.zeros_like(sand), np.random.default_rng(1))
        spots = np.array([x[:2] for v in out.values() for x in v])
        self.assertGreater(len(spots), 10)
        self.assertTrue((np.abs(spots - [185530, 2470715]) < [45, 30]).all())

    def test_ledges_lie_on_the_platform(self):
        flat, h = np.zeros((6001, 6001), bool), np.full((6001, 6001), 0.4, "f4")
        flat[2700:2730, 3500:3560] = True
        block = np.zeros_like(flat)
        block[2700:2730, 3500:3520] = True
        got = np.array(streets.ledges(flat, h, self.ring, block, np.random.default_rng(1))["reef_b"])
        i, j = (np.rint(got[:, :2] - [island.WEST, island.SOUTH])).astype(int).T
        self.assertTrue(flat[j, i].all() and not block[j, i].any())
        self.assertTrue((got[:, 2] + got[:, 4] > 0.4).all())  # 頂端露出地面
        self.assertFalse(streets.ledges(np.zeros_like(flat), h, self.ring, block, np.random.default_rng(1)))

    def test_shore_plants_keep_off_roads_and_views(self):
        inner, h = np.zeros((6001, 6001), "f4"), np.full((6001, 6001), 8, "f4")
        inner[2600:2800, 3400:3700] = np.arange(200)[:, None]
        block = np.zeros(inner.shape, bool)
        block[2600:2800, 3400:3500] = True
        got = streets.coastal(inner, h, self.ring, block, np.random.default_rng(1))
        for kind, (far, *_) in streets.SHORE.items():
            p = np.array(got.get(f"{kind}_a", []) + got.get(f"{kind}_b", []))
            self.assertGreater(len(p), 10)
            i, j = (np.rint(p[:, :2] - [island.WEST, island.SOUTH])).astype(int).T
            self.assertFalse(block[j, i].any())
            self.assertTrue((i > 3502).all() and (inner[j, i] >= far[0]).all() and (inner[j, i] <= far[-1] + 20).all())
            self.assertTrue(all(self.ring.near(q)[0] >= 8 for q in p[:, :2]))

    def test_hedge_grows_together_right_behind_the_beach(self):
        edge, h = np.zeros((1201, 1201), "f4"), np.full((1201, 1201), 3, "f4")
        edge[:, 400:] = np.arange(801)
        road = np.where(np.arange(1201) > 420, 0, 99) * np.ones((1201, 1))
        road[:600] = 99
        got = streets.hedge(edge, h, road, edge == 0, np.random.default_rng(1))
        p = np.array(got["scaevola_a"] + got["scaevola_b"])
        i, j = (np.rint(p[:, :2] - [island.WEST, island.SOUTH])).astype(int).T
        self.assertTrue((edge[j, i] >= 1).all() and (edge[j, i] < 47).all() and (road[j, i] > 0).all())
        cover = np.zeros(h.shape, bool)
        n, e = np.mgrid[:1201, :1201]
        for x, y, _, _, size in p[(j > 200) & (j < 400)]:
            x, y = x - island.WEST, y - island.SOUTH
            box = np.s_[int(y) - 3 : int(y) + 4, int(x) - 3 : int(x) + 4]
            cover[box] |= np.hypot(n[box] - y, e[box] - x) < (1.5 if size > 0.85 else 1.1) * size
        share = cover[210:390, 405:414].mean()
        self.assertTrue(0.5 < share < 0.92, share)  # 大片蓋住，仍有缺口
        self.assertGreater(np.ptp(p[:, 4]), 0.6)

    def test_waterline_follows_a_slanting_shore_without_steps(self):
        n, e = np.mgrid[:80, :80]
        true = (e * 0.4 + n - 60) / math.hypot(0.4, 1)
        land = true > 0
        none = np.zeros(land.shape, bool)
        steps = {}
        for name, h in (("old", land * 0.5), ("new", streets.ease(land * 0.5, land, ~none, none))):
            bed = np.where(land, h, -0.1)
            miss = []
            for x in range(15, 65):
                k = int(np.argmax(land[:, x]))
                miss.append(k - 1 + 0.1 / (bed[k, x] + 0.1) - (60 - 0.4 * x))
            steps[name] = np.std(miss)
        self.assertLess(steps["new"], steps["old"] / 2)
        kept = streets.ease(land * 0.5, land, ~none, land)
        self.assertTrue((kept == land * 0.5).all())  # 碼頭、房屋與道路旁不動

    def test_bedrock_ends_unevenly_and_keeps_off_the_road(self):
        inner = np.broadcast_to(np.arange(600, dtype="f4"), (600, 600))
        road = np.full((600, 600), 99.0)
        road[300:310] = 3
        got = streets.bedrock(inner < 26, inner, road, np.random.default_rng(1))
        self.assertTrue((got[:290, 2:8] == 255).all() and (got[:, 27:] == 0).all() and (got[300:310] == 0).all())
        self.assertGreater((got[:290] > 128).sum(axis=1).std(), 1)

    def test_vase_rock_is_green_on_top(self):
        for e, n, z, _, size in streets.crown([10, 20, 0.2, 40, 1.0]):
            self.assertLess(math.hypot(e - 10, n - 20), 3)
            self.assertTrue(8.7 < z < 9.2 and 0.7 < size < 1.2)


if __name__ == "__main__":
    unittest.main()
