import unittest

import numpy as np

import crossing
import island
from tir_gis import glb

FLAT = np.full((1001, 1001), 5.0)
NONE = np.zeros((1001, 1001), bool)
LEGS = [(0, 1), (1, 0), (0, -1), (-1, 0)]


class Signals(unittest.TestCase):
    def test_poles_stand_beside_every_road(self):
        for legs in (LEGS, [(1, 0.1), (0.2, 1), (-1, 0.3), (0.1, -1)], [(1, 0), (-1, 0), (0.6, 1)]):
            for m in crossing.corners((50, 50), legs, (0, 1)):
                at = np.array(m["at"]) - 50
                for u in legs:
                    u = np.array(u) / np.hypot(*u)
                    self.assertGreater(np.hypot(*(at - u * max(at @ u, 0))), crossing.HALF + 0.5)

    def test_the_ride_direction_is_green(self):
        found = crossing.corners((50, 50), LEGS, (0.1, 1))
        self.assertEqual([m["go"] for m in found], [True, False, True, False])

    def test_the_stripes_are_the_pole_itself(self):
        """黃黑條紋只在離地 1 到 2 m，貼著桿面，不凸出來。"""
        b = island.Mesh()
        crossing.draw(b, {"at": [0, 0], "face": [0, -1], "reach": 3, "go": True}, lambda q, z: (q[0], z, -q[1]), 0.0)
        for name in ("yellow", "black"):
            q = np.vstack([x[0] for look, rows in b.rows.items() if look[0] == f"M_Town_Wall_signal_{name}" for x in rows])
            self.assertLess(np.abs(np.hypot(q[:, 0], q[:, 2]) - (0.11 - 0.03 * (q[:, 1] + 0.4) / 7)).max(), 0.001)
            self.assertAlmostEqual(q[:, 1].min(), 1.0, 5)
            self.assertAlmostEqual(q[:, 1].max(), 2.05, 5)

    def test_the_lit_lamp_faces_the_driver(self):
        # 由南往北騎，燈要在前方、右側，並朝南
        mark = next(m for m in crossing.corners((50, 50), LEGS, (0, 1)) if m["face"] == [0, -1])
        self.assertGreater(mark["at"][1], 50)
        self.assertGreater(mark["at"][0], 50)
        parts = {x.material: x for x in glb.read(island.houses("h", [], FLAT, 0, 0, NONE, [mark]))}
        green = parts["M_Glow_Signal_green_A"]
        south = green.normals[:, 2] > 0.99
        self.assertTrue(south.any())
        self.assertGreater(green.positions[south][:, 1].min(), 5 + 5)
        tri = green.positions[green.indices.reshape(-1, 3)]
        turn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        self.assertGreater((turn * green.normals[green.indices.reshape(-1, 3)[:, 0]]).sum(1).min(), 0)
        red = parts["M_Glow_Signal_red_A"].positions  # A 組通行時，這支桿只有行人號誌亮紅燈
        self.assertLess(red[:, 1].max(), 5 + 3.1)

    def test_the_real_junction_is_found(self):
        import json
        import os
        from pathlib import Path

        import streets

        osm = Path(os.environ.get("TIR_OSM", "C:/TaiwanInfiniteRide/來源資料/小琉球/xiaoliuqiu-osm.json"))
        if not osm.exists():
            self.skipTest("沒有原始地圖資料")
        ring = streets.Ring(np.array([[185000 + 100 * np.cos(t), 2472100 + 100 * np.sin(t), 0] for t in np.linspace(0, 6.28, 80)[:-1]]))
        marks = crossing.find(island.Source(osm), ring)
        self.assertEqual(len(marks), 4)
        self.assertLess(max(np.hypot(*(np.array(m["at"]) - [185149.1, 2472139.4])) for m in marks), 15)


if __name__ == "__main__":
    unittest.main()
