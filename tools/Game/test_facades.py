import unittest

import numpy as np

import facades
import island
from tir_gis import glb


def one(p, **more):
    n = len(p)
    return {"p": p, "floors": 3, "temple": False, "tin": False, "open": False, "front": 0, "shop": False, "roll": [0.4] * 8, "kind": "house", "faces": [0], "rooms": [6.0] * n, "close": True, **island.box_of(np.array(p, float))} | more


LONG = [(100, 100), (130, 100), (130, 112), (100, 112)]
BENT = [(100, 100), (122, 100), (122, 106), (110, 106), (110, 120), (100, 120)]
GROUND = np.full((1001, 1001), 5.0)
OPEN = np.zeros((1001, 1001), bool)


def points(home, ground=GROUND):
    return np.vstack([x.positions for x in glb.read(island.houses("h", [home], ground, 0, 0, OPEN))])


class Layout(unittest.TestCase):
    def test_no_wall_is_nearly_black(self):
        """外牆再深也要有磁磚或水泥的亮度，太暗在遊戲裡像沒有貼圖。"""
        rng = np.random.default_rng(3)
        for kind in (*facades.KINDS, *facades.ALONE):
            for _ in range(60):
                s = facades.dress(kind, rng)
                for k in ("wall", "side"):
                    self.assertGreater(np.dot(s[k][1], (0.2126, 0.7152, 0.0722)), 0.11, (kind, s[k]))
                self.assertGreater(np.dot(s["side"][1], (0.2126, 0.7152, 0.0722)) + (kind != "modern"), 0.3)

    def test_parts_cover_every_wall_once(self):
        for p in (LONG, BENT):
            for k in range(20):
                home = one(p, roll=[k / 20] * 8)
                parts = facades.layout(home)
                for n, _, _, long, _ in facades.sides(np.array(p, float)):
                    mine = [x for x in parts if x["k"] == n]
                    self.assertAlmostEqual(sum(x["x1"] - x["x0"] for x in mine), long)
                    self.assertTrue(all(a["x1"] == b["x0"] for a, b in zip(mine, mine[1:])))

    def test_long_house_becomes_several_homes_front_and_back(self):
        got = [facades.layout(one(LONG, roll=[k / 20] * 8)) for k in range(20)]
        many = [x for x in got if max(y["unit"] for y in x)]
        self.assertGreater(len(many), 12)
        for parts in many:
            side = lambda n: {x["unit"] for x in parts if x["k"] == n}
            self.assertEqual(side(0), side(2))

    def test_public_building_stays_whole(self):
        self.assertEqual({x["unit"] for x in facades.layout(one(LONG, whole=True))}, {0})


class Split(unittest.TestCase):
    def test_homes_of_a_row_fill_the_outline_without_overlap(self):
        turned = [(100, 100), (126, 115), (120, 125.4), (94, 110.4)]
        for p in (LONG, turned):
            for k in range(20):
                home = one(p, roll=[k / 20] * 8, trades=[[facades.BOARD["浮潛"], *p[0]]])
                parts = facades.layout(home)
                units = max(x["unit"] for x in parts) + 1
                if units == 1:
                    continue
                boards = facades.shops(home, parts)
                got = facades.split(home, parts, boards)
                self.assertEqual(len(got), units)
                self.assertAlmostEqual(sum(abs(island.area(np.array(x["p"]))) for x, _ in got), abs(island.area(np.array(p, float))), places=3)
                self.assertEqual(sorted(b for _, s in got for b in s.values()), sorted(boards.values()))
                self.assertTrue(all(1 <= x["floors"] <= 4 for x, _ in got))

    def test_known_floors_are_kept(self):
        home = one(LONG, sure=True, roll=[0.3] * 8)
        parts = facades.layout(home)
        self.assertEqual({x["floors"] for x, _ in facades.split(home, parts, {})}, {3})


class Shops(unittest.TestCase):
    def test_known_shop_goes_to_the_nearest_door(self):
        home = one(LONG, trades=[[facades.BOARD["浮潛"], 128.0, 101.0]], roll=[0.1] * 8)
        parts = facades.layout(home)
        got = facades.shops(home, parts)
        self.assertEqual(list(got.values()), [facades.BOARD["浮潛"]])
        n = next(iter(got))
        self.assertEqual(parts[n]["k"], 0)
        self.assertGreater(parts[n]["x1"], 27)

    def test_tags_give_a_kind_and_never_a_name(self):
        for tags, want in (({"shop": "convenience", "name": "7-Eleven"}, "便利商店"), ({"tourism": "hotel", "name": "某某民宿"}, "民宿"), ({"amenity": "restaurant", "name": "某某麵店"}, "麵店"), ({"amenity": "bench"}, None), ({"tourism": "viewpoint"}, None)):
            self.assertEqual(facades.trade(tags), want)
        self.assertEqual(len(facades.BOARDS), 4 * (facades.ROWS - 4))  # 最後四列是圓形招牌
        self.assertEqual(len(facades.ROUNDS), 16)
        self.assertTrue(set(facades.ROUND) <= set(facades.BOARD))
        self.assertTrue(set(facades.COMMON) <= set(facades.BOARD))


class Draw(unittest.TestCase):
    def test_all_kinds_are_finite_and_sized(self):
        for p in (LONG, BENT):
            for more in ({}, {"tin": True}, {"tin": True, "floors": 1}, {"floors": 1}, {"shop": True}, {"close": False}, {"roof": "lightblue"}, {"style": "greek", "dome": True}, {"style": "pastel", "faces": [0, 1]}, {"style": "old", "floors": 1}, {"style": "court", "floors": 1}, {"style": "villa", "floors": 2}, {"style": "shed", "floors": 1, "shop": True}, {"style": "cottage", "floors": 1}, {"style": "office", "floors": 1}, {"style": "panel"}, *({"style": x} for x in facades.KINDS), {"whole": True, "trades": [[facades.BOARD["郵局"], 110, 100]]}):
                for k in range(4):
                    with self.subTest(more=more, k=k):
                        q = points(one(p, roll=[0.13 + 0.2 * k] * 8, **more))
                        self.assertTrue(np.isfinite(q).all())
                        self.assertLess(q[:, 1].max(), 5.2 + 4 * 3.3 + 5)  # 一排裡可能有一戶多一層
                        self.assertGreater(q[:, 1].max(), 7.5)
                        self.assertGreater(q[:, 0].min(), 100 - 2)
                        self.assertLess(q[:, 0].max(), 130 + 2)

    def test_nothing_reaches_over_the_road(self):
        for k in range(12):
            q = points(one(LONG, roll=[k / 12] * 8, shop=True, rooms=[0.5] * 4))
            q = np.vstack([q, *(points(one(LONG, roll=[k / 12] * 8, shop=True, style=x, floors=2, rooms=[0.5] * 4)) for x in (*facades.KINDS, "court", "villa", "shed"))]) if k < 3 else q
            low = q[q[:, 1] < 5 + 4.6]  # 人車的高度與二樓陽台以下
            self.assertLess(low[:, 2].max(), -100 + 0.5)  # 正面朝南，南方為 +Z

    def test_same_house_every_time(self):
        a, b = (island.houses("h", [one(LONG, shop=True)], GROUND, 0, 0, OPEN) for _ in range(2))
        self.assertEqual(a, b)

    def test_walls_face_outwards(self):
        data = island.houses("h", [one([(100, 100), (108, 100), (108, 110), (100, 110)], roll=[0.7] * 8)], GROUND, 0, 0, OPEN)
        big = max((x for x in glb.read(data) if "Wall" in x.material), key=lambda x: np.ptp(x.positions[:, 1]))
        flat = np.abs(big.normals[:, 1]) < 0.1
        out = (big.positions - [104, 0, -105])[flat]
        edge = np.maximum(np.abs(out[:, 0]) / 4, np.abs(out[:, 2]) / 5) > 0.999
        self.assertGreater(((out * big.normals[flat]).sum(axis=1)[edge] > 0).mean(), 0.85)


if __name__ == "__main__":
    unittest.main()
