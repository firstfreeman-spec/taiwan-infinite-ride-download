import unittest

import numpy as np

import island
import landmarks
import streets
from tir_gis import glb

WORDS = {"wide": 2.0, "box": [[0, 0.8, 0, 1], [1.2, 2.0, 0, 1]]}
FLAT = np.full((1001, 1001), 5.0)
NONE = np.zeros((1001, 1001), bool)


def build(near=(), marks=()):
    return glb.read(island.houses("h", list(near), FLAT, 0, 0, NONE, list(marks)))


def sign(**more):
    return {"kind": "sign", "at": [50, 50], "face": [0, -1], "turn": 1, "name": WORDS, "english": WORDS} | more


class Marks(unittest.TestCase):
    def test_every_kind_stands_on_the_ground(self):
        for mark, tall in ((sign(), 3.35), ({"kind": "stone", "at": [50, 50], "face": [1, 0], "name": WORDS}, 1.72), ({"kind": "pavilion", "at": [50, 50], "face": [1, 1], "size": 4.4}, 5),
                           ({"kind": "lighthouse", "at": [50, 50]}, 10.8), ({"kind": "red", "at": [50, 50]}, 7.3)):
            with self.subTest(mark["kind"]):
                p = np.vstack([x.positions for x in build(marks=[mark])])
                self.assertTrue(np.isfinite(p).all())
                self.assertLess(p[:, 1].min(), 5)
                self.assertAlmostEqual(p[:, 1].max(), 5 + tall, delta=0.4)
                self.assertLess(np.abs(p[:, 0] - 50).max(), 4)

    def test_letters_face_the_rider_and_read_left_to_right(self):
        parts = {x.material: x for x in build(marks=[sign()])}
        paint = parts["M_Town_LitPaint"]
        self.assertGreater(paint.normals[:, 2].mean(), 0.9)  # 面向南，也就是 +Z
        tri = paint.positions[paint.indices.reshape(-1, 3)]
        turn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        self.assertTrue((turn[:, 2] > 0).all())
        brown = parts["M_Town_LitBrown"].positions
        self.assertTrue((paint.positions[:, 2].max() > brown[:, 2].max()))
        self.assertGreater(paint.positions[:, 0].max(), 50.9)  # 向右的箭頭在右邊

    def test_only_its_own_tile_draws_it(self):
        self.assertIsNone(island.houses("h", [], FLAT, 1000, 0, NONE, [sign()]))

    def test_roofs_can_be_seen_from_above(self):
        for x in build(marks=[{"kind": "pavilion", "at": [50, 50], "face": [1, 0], "size": 4.4}]):
            if x.material == "M_Town_Tin_tile":
                self.assertGreater(x.normals[:, 1].min(), 0)

    def test_temple_and_pavilion_houses(self):
        p = [(10, 10), (30, 10), (30, 24), (10, 24)]
        one = {"p": p, "floors": 1, "temple": True, "tin": False, "open": False, "front": 0, "shop": False, "roll": [0.4] * 8, **island.box_of(np.array(p, float))}
        found = {x.material for x in build([one | {"plate": WORDS}])}
        self.assertTrue({"M_Town_Gold", "M_Town_Plate", "M_Town_LitShop", "M_Town_LitWarm"} <= found)
        deep = lambda porch: max(x.positions[:, 2].max() for x in build([one | {"plate": WORDS, "porch": porch}]))
        self.assertGreater(deep(2.1), -8.0)
        self.assertLess(deep(0.3), -9.2)  # 靠路時柱子與屋簷縮到牆外 0.8 m 內
        small = np.vstack([x.positions for x in build([one | {"pavilion": True, "temple": False}])])
        self.assertLess(small[:, 0].max(), 31)


class Floods(unittest.TestCase):
    def test_lights_stay_off_the_road_and_face_the_temple(self):
        a = np.linspace(0, 2 * np.pi, 800)[:-1]
        ring = streets.Ring(np.column_stack([500 * np.cos(a), 500 * np.sin(a), np.full(len(a), 5.0)]))
        for gap in (5.0, 20.0):
            x = 500 + gap
            p = [(x, 6), (x, -6), (x + 10, -6), (x + 10, 6)]
            got = landmarks.floods({"houses": [{"temple": True, "p": p, "front": 0}]}, [{"kind": "stone", "at": [x, 30], "face": [-1, 0]}], ring, lambda q: 5.0)["flood_up"]
            self.assertEqual(len(got), 3)
            for one in got[:2]:
                self.assertGreater(ring.near(np.array(one[:2]))[0], landmarks.HALF + 0.5)
                self.assertLess(one[0], x)
                self.assertAlmostEqual(one[3], 90, delta=1)  # 往東照向廟
                self.assertAlmostEqual(one[4] ** 2 * 4, x - one[0], delta=0.05)  # 越近越小


class Signs(unittest.TestCase):
    def setUp(self):
        a = np.linspace(0, 2 * np.pi, 800)[:-1]
        self.ring = streets.Ring(np.column_stack([500 * np.cos(a), 500 * np.sin(a), np.full(len(a), 5.0)]))

    def test_one_each_way_on_the_right_before_the_sight(self):
        got = landmarks.signs(self.ring, {"a": np.array([540.0, 0.0])}, lambda xy: True)
        self.assertEqual(len(got), 2)
        self.assertEqual(sorted(x["turn"] for x in got), [-1, 1])
        for x in got:
            at, ahead = np.array(x["at"]), -np.array(x["face"])
            away, _, k = self.ring.near(at)
            self.assertAlmostEqual(away, landmarks.ASIDE, delta=0.1)
            self.assertGreater((at - self.ring.line[k, :2]) @ [ahead[1], -ahead[0]], 5)
            self.assertGreater((np.array([500.0, 0]) - at) @ ahead, 30)

    def test_looks_further_when_the_usual_stretch_is_taken(self):
        k = np.array([500.0, 0])
        usual = lambda xy: 34 < np.linalg.norm(xy - k) < 116
        got = landmarks.signs(self.ring, {"a": np.array([540.0, 0.0])}, lambda xy: not usual(xy))
        self.assertEqual(len(got), 2)
        for x in got:
            self.assertTrue(20 < np.linalg.norm(np.array(x["at"]) - k) < 165)

    def test_blocked_spots_are_skipped(self):
        self.assertEqual(landmarks.signs(self.ring, {"a": np.array([540.0, 0.0])}, lambda xy: False), [])


if __name__ == "__main__":
    unittest.main()
