import unittest

import numpy as np

import facades
import island
import stalls
import streets
from tir_gis import glb

FLAT = np.full((1001, 1001), 5.0, "f4")
NONE = np.zeros((1001, 1001), bool)


def loop():
    """方形的環島公路，每邊 400 m。"""
    p = np.array([(300, 300), (700, 300), (700, 700), (300, 700)], float)
    p = np.vstack([a + (b - a) * np.linspace(0, 1, 200, endpoint=False)[:, None] for a, b in zip(p, np.roll(p, -1, axis=0))])
    return streets.Ring(np.column_stack([p, np.full(len(p), 5.0)]))


class Place(unittest.TestCase):
    doors = np.array([(400 + 12 * k, 312.0) for k in range(20)])

    def put(self, roof=NONE, street=NONE, h=FLAT, isle=None):
        return stalls.place(isle or {"objects": {}}, loop(), self.doors, roof, street, h, np.zeros(2))

    def test_stalls_stay_off_the_road_and_apart(self):
        got = self.put()
        self.assertGreater(len(got), 5)
        ring, all_spots = loop(), [stalls.spots(x["at"], x["face"], *x["size"]) for x in got]
        for q in all_spots:
            self.assertGreaterEqual(ring.tree.query(q)[0].min(), stalls.CLEAR)
            self.assertGreater(np.hypot(*(q[:, None] - self.doors[None]).reshape(-1, 2).T).min(), 1.5)
        for k, a in enumerate(all_spots):
            for c in all_spots[:k]:
                self.assertGreater(np.hypot(*(a[:, None] - c[None]).reshape(-1, 2).T).min(), 0.5)

    def test_most_reach_into_the_road(self):
        """像影片中那樣壓進車道，但壓不到車子會經過的地方。"""
        got = self.put()
        edge = np.array([loop().tree.query(stalls.spots(x["at"], x["face"], *x["size"]))[0].min() for x in got])
        self.assertGreater((edge < streets.HALF).mean(), 0.4)
        self.assertEqual([e < streets.HALF for e in edge], ["road" in x for x in got])
        self.assertGreater(stalls.CLEAR, 1.75 + 0.55 + 0.4)

    def test_no_pole_stands_in_a_stall(self):
        posts = [x["at"] for x in self.put()]
        got = stalls.place({"objects": {}}, loop(), self.doors, NONE, NONE, FLAT, np.zeros(2), None, posts)
        self.assertGreater(len(got), 2)
        for x in got:
            self.assertGreater(np.hypot(*(stalls.spots(x["at"], x["face"], *x["size"])[:, None] - np.array(posts)[None]).reshape(-1, 2).T).min(), 1.1)

    def test_front_faces_the_road(self):
        for x in self.put():
            _, _, k = loop().near(np.array(x["at"]))
            self.assertGreater((loop().line[k, :2] - x["at"]) @ np.array(x["face"]), 3)

    def test_nothing_on_houses_streets_slopes_water_or_objects(self):
        full = np.ones((1001, 1001), bool)
        self.assertEqual(self.put(roof=full), [])
        self.assertEqual(self.put(street=full * np.uint8(255)), [])
        self.assertEqual(self.put(h=FLAT * 0), [])
        self.assertEqual(self.put(h=np.tile(np.arange(1001, dtype="f4"), (1001, 1)) * 0.5), [])
        for x in self.put(isle={"objects": {"flood_down": [[450.0, 294.0, 5, 0, 1]]}}):
            self.assertGreater(np.hypot(*(stalls.spots(x["at"], x["face"], *x["size"]) - [450, 294]).T).min(), 1.1)

    def test_a_post_inside_is_noticed(self):
        mark = {"at": [10, 10], "face": [0, 1], "size": [5.2, 2.7]}
        self.assertTrue(stalls.touches(mark, [[12.4, 10]]))
        self.assertFalse(stalls.touches(mark, [[10, 12.4]]))
        self.assertFalse(stalls.touches(mark, []))
        rail = lambda back: [[x, 10 - back] for x in np.arange(0, 20, 0.5)]  # 與路平行，在攤位後方
        self.assertTrue(stalls.touches(mark, rail(1.0)))
        self.assertFalse(stalls.touches(mark, rail(1.7)))

    def test_same_place_every_time(self):
        self.assertEqual(self.put(), self.put())


class Draw(unittest.TestCase):
    def test_every_form_fits_its_size(self):
        for form, size in stalls.SIZES.items():
            for seed in range(6):
                mark = {"kind": "stall", "form": form, "at": [100, 100], "face": [0, -1], "board": facades.BOARD["服飾" if seed % 2 else "飲料"], "goods": bool(seed % 2), "seed": seed, "size": list(size)}
                with np.errstate(all="raise"):
                    data = island.houses("h", [], FLAT, 0, 0, NONE, [mark])
                q = np.vstack([x.positions for x in glb.read(data)])
                self.assertTrue(np.isfinite(q).all())
                self.assertLess(np.abs(q[:, 0] - 100).max(), size[0] / 2 + 0.06)
                self.assertLess(np.abs(q[:, 2] + 100).max(), size[1] / 2 + 0.06)
                self.assertLess(q[:, 1].max(), 5 + 3)

    def test_round_sign_reads_from_both_sides(self):
        """伸出的圓形招牌，兩面的字都由左到右。"""
        b = island.Mesh()
        w = facades.Wall(b, lambda q, z: (q[0], z, -q[1]), np.array([0.0, 0.0]), np.array([1.0, 0.0]), np.array([0.0, -1.0]))
        facades.disc(w, 0, 0, 5, 4, 5.0, np.array([0.1, 0.5, 0.5]), "Sign")
        signs = next(v for k, v in b.rows.items() if k[0].endswith("_Sign"))
        seen = set()
        for p, n, uv in signs:
            right = np.cross([0, 1, 0], n)  # 面對招牌的人的右手邊
            k = np.argmax(uv[:, 0]), np.argmin(uv[:, 0])
            self.assertGreater((p[k[0]] - p[k[1]]) @ right, 0)
            seen.add(round(float(n[0])))
        self.assertEqual(seen, {-1, 1})


if __name__ == "__main__":
    unittest.main()
