import unittest

import numpy as np

import clutter
import island
import stalls
from tir_gis import glb

FLAT, NONE = np.full((1001, 1001), 5.0, "f4"), np.zeros((1001, 1001), bool)


class Clutter(unittest.TestCase):
    def test_only_inside_the_sample(self):
        self.assertTrue(clutter.inside(clutter.SAMPLE).all())
        self.assertFalse(clutter.inside(clutter.SAMPLE + [80, 0]).any())

    def test_every_form_fits_its_size_and_stays_light(self):
        for form in clutter.FORMS:
            for seed in range(12):
                mark = {"kind": "clutter", "form": form, "at": [100, 100], "face": [0, -1], "size": [1.3, clutter.DEEP], "seed": seed}
                parts = glb.read(island.houses("h", [], FLAT, 0, 0, NONE, [mark]))
                q = np.vstack([x.positions for x in parts])
                self.assertTrue(np.isfinite(q).all())
                self.assertLess(np.abs(q[:, 2] + 100).max(), clutter.DEEP / 2 + 0.05, (form, seed))
                self.assertLess(np.abs(q[:, 0] - 100).max(), 0.65 + 0.35)
                self.assertLess(q[:, 1].max(), 5 + 1.4)
                self.assertLess(sum(len(x.indices) for x in parts) // 3, 900)

    def test_keeps_off_the_road_and_the_stalls(self):
        from test_stalls import loop

        k = clutter.SAMPLE[0] - [300, 300]
        line = loop()
        line.line[:, :2] += k
        ring = type(line)(line.line)
        p = clutter.SAMPLE[0] + [[60, 8.0], [72, 8.0], [72, 18.0], [60, 18.0]]
        middle = p.mean(axis=0)
        self.assertFalse(clutter.inside(middle)[0])
        p -= [55, 0]
        one = {"close": True, "temple": False, "middle": p.mean(axis=0).tolist(), "p": p.tolist(), "roll": [0.3, 0.6], "front": 0, "faces": [0], "rooms": [4.5, 9, 9, 9], "wide": 12, "deep": 10, "whole": False, "tin": False, "floors": 2}
        found = 0
        for roll in range(20):
            got = clutter.place({"houses": [one | {"roll": [roll / 20, 0.6]}], "objects": {}}, ring, NONE, NONE, FLAT, k)
            found += len(got)
            for x in got:
                self.assertGreater(ring.tree.query(stalls.spots(x["at"], x["face"], *x["size"]))[0].min(), 3.5 + 0.3)
        self.assertGreater(found, 10)


if __name__ == "__main__":
    unittest.main()
