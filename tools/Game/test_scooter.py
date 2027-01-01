import sys
import unittest
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[2] / "world/gis/src")]
import bike  # noqa: E402
import scooter  # noqa: E402


def cube():
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return v, np.array([t for a, b, c, d in q for t in ((a, b, c), (a, c, d))])


class ScooterTest(unittest.TestCase):
    def test_each_flat_side_is_one_part(self):
        part, area, n = scooter.split(*cube())
        self.assertEqual(len(np.unique(part)), 6)
        self.assertTrue(np.all(part[::2] == part[1::2]))
        self.assertAlmostEqual(area.sum(), 6)

    def test_small_parts_join_a_neighbour(self):
        v, f = cube()
        part, _, _ = scooter.split(v * [1, 1, 0.01], f, least=0.5)
        self.assertEqual(len(np.unique(part)), 2)

    def test_cut_follows_the_line_and_keeps_the_surface(self):
        v, f = cube()
        made, faces, own = scooter.cut(v, f, np.arange(len(f)), v[:, 0] - 0.25)
        x = made[faces][:, :, 0]
        self.assertTrue(np.all((x.min(axis=1) >= 0.25 - 1e-9) | (x.max(axis=1) <= 0.25 + 1e-9)))
        n = lambda p, q: np.cross(p[q[:, 1]] - p[q[:, 0]], p[q[:, 2]] - p[q[:, 0]])
        self.assertAlmostEqual(np.linalg.norm(n(made, faces), axis=1).sum() / 2, 6)
        self.assertTrue(np.all((n(made, faces) * n(v, f)[own]).sum(axis=1) > 0))

    def test_nose_goes_up_and_dial_stays(self):
        self.assertGreater(scooter.tip(np.array([0, 0, 1.0]))[1], 0)
        self.assertTrue(np.allclose(scooter.place(scooter.GAUGE), bike.level(scooter.AT)))

    def test_only_faces_on_the_dial_are_chosen(self):
        out = np.array([0, 0.83, -0.557])
        c = scooter.GAUGE + np.array([[0, 0, 0], [0.2, 0, 0], out * 0.03])
        self.assertEqual(scooter.on_dial(c, np.tile(out, (3, 1))).tolist(), [True, False, False])

    def test_joint_does_not_open_when_turning(self):
        """接縫垂直於轉向柱，所以頸部接縫上的點轉到任何角度都還在接縫上。"""
        side = np.cross(scooter.AXIS, [1.0, 0, 0])
        for a in np.radians([0, 90, 200]):
            p = scooter.STEM + 0.06 * (np.cos(a) * np.array([1.0, 0, 0]) + np.sin(a) * side)
            self.assertAlmostEqual(scooter.above(p[None])[0], 0)
        self.assertAlmostEqual(np.linalg.norm(scooter.AXIS), 1)
        self.assertGreater(scooter.above(scooter.GAUGE[None])[0], 0)

    def test_mirrors_turn_in_evenly_and_only_mirrors_move(self):
        eye = np.array([0, 1.45, -0.2])
        v = np.array([[s * x, 1.28, 0.279] for s in (-1, 1) for x in (0.20, 0.36, 0.42)])
        got = scooter.turn_in(v, eye)
        self.assertTrue(np.allclose(got[[0, 3]], v[[0, 3]]))
        self.assertTrue(np.allclose(got[:3] * [-1, 1, 1], got[3:]))
        for s, (inner, outer) in ((-1, got[1:3]), (1, got[4:6])):
            face = np.cross([0, 1, 0], outer - inner) * s  # 鏡面朝向
            self.assertLess(face[0] * s, 0)
            self.assertLess(face[2], 0)

    def test_gauge_outline_is_even_and_fits_the_opening(self):
        q = scooter.shape()
        self.assertTrue(np.allclose(np.sort(q[:, 0]), np.sort(-q[:, 0])))
        self.assertLess(np.abs(q).max(), 1.001)
        far = scooter.GAUGE + np.array([[0.3, 0, 0], [0, 0.2, 0.1]])
        self.assertTrue(np.allclose(scooter.reshape(far), far))
        edge = scooter.GAUGE + np.array([[0.086, 0, 0]])  # 橢圓的右端推到新外形的右端
        self.assertAlmostEqual(scooter.reshape(edge)[0, 0], q[np.abs(q[:, 1]).argmin(), 0].__abs__() * scooter.WIDE, 3)

    def test_needle_covers_the_scale_on_the_left_and_top(self):
        for speed, x, y in ((0, -1, -1), (40, -1, 0), (100, 0, 1), (140, 1, 1)):
            a = np.radians(scooter.ZERO - speed * scooter.SPREAD)
            self.assertLess(np.linalg.norm(np.array([np.cos(a), np.sin(a)]) - np.array([x, y]) / np.hypot(x, y)), 0.2)


if __name__ == "__main__":
    unittest.main()
