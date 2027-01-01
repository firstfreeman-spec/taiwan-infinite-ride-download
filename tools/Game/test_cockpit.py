import json
import math
import unittest

import numpy as np

import cockpit
from tir_gis import glb


def arms():
    """左右各一小塊，位置在握把上。"""
    p = np.array([[x * s, -0.287, -0.632 - z] for s in (-1, 1) for x, z in ((0.33, 0), (0.38, 0), (0.355, 0.03))], "<f4")
    n = np.tile([0, 1, 0], (6, 1)).astype("<f4")
    return glb.pack("arms", [glb.Part("M_Rider_Skin", (1, 1, 1, 1), p, n, None, np.arange(6).astype("<u2"), 0.5)])


GRIP = [[0.303, -0.282, 0.632], [0.4055, -0.2911, 0.632]]


class Hands(unittest.TestCase):
    def test_hands_land_on_the_rim_and_mirror_each_other(self):
        normal = np.array([0, 0.34, -0.94])
        normal /= np.linalg.norm(normal)
        middle = np.array([0, -0.40, 0.588])
        part = glb.read(cockpit.hold(arms(), GRIP, middle, normal, 0.16))[0]
        p = part.positions * [1, 1, -1]
        self.assertTrue(np.allclose(p[:3] * [-1, 1, 1], p[3:], atol=1e-5))
        for one in p[[0, 1, 3, 4]]:
            off = one - middle
            self.assertLess(abs(off @ normal), 0.03)
            self.assertAlmostEqual(np.linalg.norm(off), 0.16, delta=0.03)
        self.assertGreater(p[3, 0], 0)
        self.assertTrue(np.allclose(np.linalg.norm(part.normals, axis=1), 1, atol=1e-4))

    def test_thumbs_point_up(self):
        part = glb.read(cockpit.hold(arms(), GRIP, np.array([0, -0.4, 0.6]), np.array([0, 0, -1.0]), 0.16))[0]
        self.assertGreater(part.positions[3, 1], part.positions[4, 1])  # 靠內側（拇指）的一點在上面


class Mirrors(unittest.TestCase):
    def test_left_is_written_as_if_on_the_right(self):
        q = np.array([[-0.1, -0.05, 0], [0.1, -0.05, 0], [0.1, 0.05, 0], [-0.1, 0.05, 0]])
        face = np.array([0, 0, -1.0])
        right, left = (cockpit.mirror_of(q + [s * 0.6, 0.1, 0.7], face) for s in (1, -1))
        self.assertTrue(np.allclose(right, left))
        self.assertTrue(np.allclose(right[:3], [70, 60, 10]))
        self.assertTrue(np.allclose(right[3:9], [0, 1, 0, 0, 0, 1]))
        self.assertAlmostEqual(right[9], 10)


class Pack(unittest.TestCase):
    def test_large_meshes_are_split_and_face_their_normals(self):
        n = 25000
        x = np.arange(n) * 0.01
        p = np.stack([np.stack([x, 0 * x, 0 * x], 1), np.stack([x + 0.005, 0 * x, 0 * x], 1), np.stack([x, 0 * x + 0.005, 0 * x], 1)], axis=1).reshape(-1, 3)
        m = np.tile([0, 0, -1.0], (len(p), 1))
        parts = glb.read(cockpit.pack("a", [(("M_A", (1, 1, 1, 1), 0.5), p, m, np.arange(3 * n).reshape(-1, 3))]))
        self.assertEqual(len(parts), 2)
        self.assertEqual(sum(len(x.indices) for x in parts), 3 * n)
        for part in parts:
            q = part.positions[part.indices.reshape(-1, 3)]
            self.assertTrue((np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])[:, 2] > 0).all())

    def test_eye_is_the_origin(self):
        self.assertTrue(np.allclose(cockpit.local(cockpit.EYE), 0))
        self.assertTrue(np.allclose(cockpit.local(cockpit.EYE + [1, -0.5, 0.2]), [0.5, 0.2, 1]))


class Dials(unittest.TestCase):
    def test_needle_reaches_the_last_mark(self):
        self.assertAlmostEqual(cockpit.ZERO - 180 * cockpit.SPREAD, -45)
        self.assertAlmostEqual(math.degrees(math.radians(270)) / 180, cockpit.SPREAD)


if __name__ == "__main__":
    unittest.main()
