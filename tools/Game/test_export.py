"""匯出工具的測試，不需要地圖區塊、UE5 或來源圖資。

uv run --project world/gis --locked python -m unittest discover -s tools/Game -p "test_*.py"
"""

import math
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import export

from tir_gis import glb


def road(length=900, bend=0.0):
    s = np.arange(0, length + 1.0)
    return np.column_stack([500 + 30 * bend * np.sin(s / 60), 50 + s, 20 + 0.02 * s])


class RideTest(unittest.TestCase):
    def setUp(self):
        self.ahead = road(bend=1)
        self.line, self.pads, self.speed = export.make_loop(self.ahead, self.ahead[::-1])

    def test_loop_is_closed_and_even(self):
        gap = np.hypot(*(np.roll(self.line, -1, axis=0) - self.line)[:, :2].T)
        self.assertLess(gap.max(), export.STEP * 1.01)
        self.assertGreater(gap.min(), export.STEP * 0.9)

    def test_no_jump_in_direction_or_height(self):
        d = np.roll(self.line, -1, axis=0) - self.line
        h = np.arctan2(d[:, 1], d[:, 0])
        turn = np.abs((np.roll(h, -1) - h + np.pi) % math.tau - np.pi)
        self.assertLess(turn.max(), 1.2 * export.STEP / export.RADIUS)
        self.assertLess(np.abs(np.diff(self.line[:, 2])).max(), 0.05)

    def test_rides_on_the_right_both_ways(self):
        mid = len(self.line) // 4
        for at in (mid, mid + len(self.line) // 2):
            p, d = self.line[at], self.line[at + 1] - self.line[at]
            near = self.ahead[np.argmin(np.hypot(*(self.ahead - p)[:, :2].T))]
            right = np.array([d[1], -d[0]]) / np.hypot(d[0], d[1])
            self.assertAlmostEqual(float((p - near)[:2] @ right), export.LANE, delta=0.1)

    def test_stays_inside_the_pads_when_turning(self):
        far = np.min([np.hypot(*(self.line[:, :2] - p["middle"]).T) for p in self.pads], axis=0)
        off = np.array([np.hypot(*(self.ahead - p)[:, :2].T).min() for p in self.line])
        self.assertTrue(np.all((off < 3.5) | (far < export.PAD - 2)))

    def test_never_stops_and_respects_limits(self):
        self.assertGreater(self.speed.min(), 2)
        self.assertLessEqual(self.speed.max(), export.CRUISE + 1e-9)
        change = np.diff(np.append(self.speed, self.speed[0]) ** 2) / (2 * export.STEP)
        self.assertLess(change.max(), export.ACCEL + 1e-6)
        self.assertGreater(change.min(), -export.BRAKE - 1e-6)


class RingTest(unittest.TestCase):
    def test_closed_ring_has_no_seam(self):
        a = np.linspace(0, math.tau, 6284)
        line = np.column_stack([1000 * np.cos(a), 1000 * np.sin(a), 50 + 5 * np.sin(a)])
        line[-1] = line[0]
        lane, speed = export.make_ring(line)
        gap = np.hypot(*(np.roll(lane, -1, axis=0) - lane)[:, :2].T)
        self.assertLess(abs(gap - export.STEP).max(), 0.01)
        self.assertAlmostEqual(np.hypot(*lane[:, :2].T).mean(), 1000 + export.LANE, delta=0.01)
        self.assertAlmostEqual(speed.min(), export.CRUISE, delta=0.01)
        with self.assertRaises(export.ExportError):
            export.make_ring(line[:-50])


def surface(h):
    q, centre, fine = export.codes(h)
    return export.heights(q, centre, fine), fine


class TerrainTest(unittest.TestCase):
    def test_shared_edge_is_identical_even_with_different_scales(self):
        rng = np.random.default_rng(1)
        a, b = rng.uniform(100, 130, (1001, 1001)), rng.uniform(300, 360, (1001, 1001))
        b[:, 0] = a[:, -1]
        b[500, 500] = 1300
        (p, coarse), (q, fine) = surface(a), surface(b)
        self.assertEqual((coarse, fine), (128, 32))
        self.assertTrue(np.array_equal(p[-1], q[0]))

    def test_rejects_more_than_two_kilometres(self):
        h = np.zeros((1001, 1001))
        h[0, 0] = 2100
        with self.assertRaises(export.ExportError):
            export.codes(h)

    def test_ground_under_the_road_is_lowered_but_not_beside_it(self):
        line = road()
        h = np.tile(20 + 0.02 * (np.arange(1001.0) - 50)[:, None], (1, 1001))
        out = export.lower(h, 0, 0, [line])
        self.assertAlmostEqual(out[500, 500], h[500, 500] - export.SINK, delta=0.11)  # 縱坡 2%，5 m 內取最低
        self.assertEqual(out[500, 506], h[500, 506])
        runs = [(line, np.zeros(len(line), bool))]
        export.check_clear(surface(out)[0], 0, 0, runs)
        with self.assertRaises(export.ExportError):
            export.check_clear(surface(h + 0.1)[0], 0, 0, runs)

    def test_a_bridge_does_not_lower_the_ground_below(self):
        line = road()
        h = np.full((1001, 1001), 5.0)
        self.assertTrue(np.array_equal(export.lower(h, 0, 0, [line]), h))

    def test_tunnel_mouths_are_opened_but_the_mountain_stays(self):
        line = np.column_stack([np.full(901, 500.0), 50 + np.arange(901.0), np.full(901, 20.0)])
        n = np.arange(1001.0)
        hill = np.interp(n, [0, 300, 320, 700, 720, 1000], [19.9, 19.9, 60, 60, 19.9, 19.9])
        h = np.tile(hill[:, None], (1, 1001))
        tunnel = (line[:-1, 1] >= 299) & (line[:-1, 1] < 721)
        runs = export.nearby([(None, line, tunnel)], 0, 0)
        solid = surface(h)[0]
        export.check_clear(solid, 0, 0, runs)
        mark = export.openings(solid, 0, 0, runs)
        rows = np.flatnonzero(mark.any(axis=0)) / 1.008
        self.assertTrue(rows.min() > 298 and rows.max() < 722)
        self.assertFalse(mark[:, int(400 * 1.008) : int(600 * 1.008)].any())
        inside = solid[int(500 * 1.008), int(301.5 * 1.008)]
        self.assertTrue(20 < inside < 25 and mark[int(500 * 1.008), int(301.5 * 1.008)] == 255)

    def test_no_openings_without_a_tunnel(self):
        line = road()
        self.assertIsNone(export.openings(np.full((1009, 1009), 21.0), 0, 0, [(line, np.zeros(len(line), bool))]))


class CoverTest(unittest.TestCase):
    def test_grass_beside_the_road_but_not_on_it_or_in_the_sea(self):
        at = np.linspace(0, 1000, 1009)
        h = np.tile(np.where(at < 700, 5 - 0.005 * (700 - at) + 3, 0.0)[:, None], (1, 1009))
        line = road()
        got = export.cover(h, 0, 0, [(line, np.zeros(len(line), bool))], [])
        grass, k = got["Grass"], int(500 * 1.008)
        self.assertEqual(grass[int(500 * 1.008), k], 0)
        self.assertEqual(grass[int(503 * 1.008), k], 0)
        self.assertGreater(grass[int(510 * 1.008), k], 240)
        self.assertEqual(grass[int(600 * 1.008), k], 0)
        trees = got["Trees"]
        self.assertEqual(trees[int(505 * 1.008), k], 0)
        self.assertLess(trees[int(650 * 1.008), k], trees[int(200 * 1.008), k])
        shore = got["Shore"]
        self.assertGreater(shore[int(706 * 1.008), k], 180)
        self.assertLess(shore[int(900 * 1.008), k], 5)

    def test_grass_clump_fits_the_format(self):
        part = glb.read(export.grass_clump("g", *export.GRASS["grass_tall"][1:]))[0]
        self.assertTrue(-0.001 <= part.positions[:, 1].min() and part.positions[:, 1].max() < 1.6)
        self.assertEqual((part.uv[:, 1].min(), part.uv[:, 1].max()), (0, 1))


class LaneTest(unittest.TestCase):
    def test_overlapping_roads_are_brought_level(self):
        n = np.arange(601.0)
        a = np.column_stack([np.full(601, 500.0), n, np.full(601, 10.0)])
        apart = np.interp(n, [0, 280, 300, 320, 600], [40, 40, 5, 40, 40])
        b = np.column_stack([500 + apart, n, np.full(601, 10.3)])[::-1]
        none = np.zeros(600, bool)
        (_, p, _), (_, q, _) = export.settle([(None, a, none), (None, b, none)])
        self.assertAlmostEqual(p[300, 2], 10.3, delta=0.02)
        self.assertEqual((p[0, 2], p[-1, 2]), (10, 10))
        self.assertLess(abs(np.diff(p[:, 2])).max(), 0.0101)
        self.assertTrue(np.array_equal(q, b))

    def test_only_walls_inside_the_lane_are_removed(self):
        line = road()
        def wall(east):
            z = line[np.abs(line[:, 1] - 500).argmin(), 2]
            return np.array([[east, z, -500], [east, z + 1, -500], [east, z + 1, -501]], "<f4")
        p = np.concatenate([wall(504.0), wall(502.0), wall(502.0) + [0, 8, 0], wall(502.0) - [0, 2, 0]]).astype("<f4")
        part = glb.Part("M_Bridge_Concrete", (0.5, 0.5, 0.5, 1.0), p, np.tile(np.array([0, 1, 0], "<f4"), (12, 1)), None, np.arange(12, dtype="<u2"))
        data, gone = export.clear_lane(glb.pack("bridge", [part]), "bridge", 0, 0, [(line, np.zeros(len(line), bool))])
        self.assertEqual(gone, 1)
        self.assertEqual(glb.read(data)[0].indices.tolist(), [0, 1, 2, 6, 7, 8, 9, 10, 11])


class SlopeTest(unittest.TestCase):
    def test_own_deck_survives_on_a_steep_road(self):
        n = np.arange(200.0) + 100
        line = np.column_stack([np.full(200, 500.0), n, n * 0.12])
        k = np.arange(199)
        tri = [[[e, n[i] * 0.12, -n[i]], [e + 4, n[i] * 0.12, -n[i]], [e, n[i + 1] * 0.12, -n[i + 1]]] for i in k for e in (496, 500)]
        p = np.array(tri, "<f4").reshape(-1, 3)
        part = glb.Part("M_Bridge_Concrete", (0.5, 0.5, 0.5, 1.0), p, np.tile(np.array([0, 1, 0], "<f4"), (len(p), 1)), None, np.arange(len(p), dtype="<u2"))
        _, gone = export.clear_lane(glb.pack("bridge", [part]), "bridge", 0, 0, [(line, np.zeros(200, bool))])
        self.assertEqual(gone, 0)


class MeshTest(unittest.TestCase):
    def up(self, data):
        for part in glb.read(data):
            p, t = part.positions, part.indices.reshape(-1, 3).astype(int)
            n = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
            yield part, n

    def test_road_faces_up_and_is_split_at_tile_borders(self):
        line = road(1300)
        ids, none = np.arange(len(line)), np.zeros(len(line) - 1, bool)
        rows = export.road_parts([(ids, line, none), (ids[::-1], line[::-1], none)], {"tw121_0_0": None, "tw121_0_1": None})
        for tile, south in (("tw121_0_0", 0), ("tw121_0_1", 1000)):
            data = export.to_glb("road", rows[tile], 0, south)
            for part, n in self.up(data):
                self.assertTrue(np.all(n[:, 1] > 0))  # 側邊也朝上，才不會背光變成黑線
                self.assertGreaterEqual(-part.positions[:, 2].max(), -0.001)
                self.assertLessEqual(-part.positions[:, 2].min(), 1000.001)
            self.assertIn("M_Road_Yellow", {p.material for p in glb.read(data)})

    def test_simplified_ground_matches_the_terrain(self):
        h = np.add.outer(np.arange(1001) * 0.1, np.arange(1001) * 0.02)
        part, n = next(self.up(export.near_ground(h, "near")))
        self.assertTrue(np.all(n[: 2 * 40 * 40, 1] > 0))
        self.assertLess(np.abs(part.normals[:1681] - np.array([-0.02, 1, 0.1]) / np.linalg.norm([-0.02, 1, 0.1])).max(), 1e-5)

    def test_bike_has_two_supports_and_faces_outward(self):
        made = export.bike.build()
        self.assertEqual(set(made), {"bike", "bike_needle", "bike_glass", "bike_body"})
        for data in made.values():
            for part, n in self.up(data):
                facing = part.normals[part.indices.reshape(-1, 3)].sum(axis=1)
                self.assertTrue(np.all((n * facing).sum(axis=1) > 0))

    def test_mirror_glass_is_not_covered(self):
        made = export.bike.build()
        glass = np.concatenate([p.positions for p in glb.read(made["bike_glass"])])
        for s in (-1, 1):
            side = glass[glass[:, 0] * s > 0].astype(float)
            eye = export.bike.EYE * [1, 1, -1]
            at = side.mean(axis=0) - eye
            for part in glb.read(made["bike"]):
                a, b, c = (part.positions[part.indices.reshape(-1, 3)[:, k]].astype(float) - eye for k in range(3))
                m = np.stack([a - b, a - c, np.broadcast_to(at, a.shape)], axis=2)
                good = np.abs(np.linalg.det(m)) > 1e-12
                x = np.linalg.solve(m[good], a[good][:, :, None])[:, :, 0]
                hit = (x[:, 0] >= 0) & (x[:, 1] >= 0) & (x[:, 0] + x[:, 1] <= 1) & (x[:, 2] > 0) & (x[:, 2] < 1)
                self.assertFalse(hit.any(), part.material)


class MirrorTest(unittest.TestCase):
    def test_rider_sees_the_road_behind(self):
        glass = next(iter(glb.read(export.bike.build()["bike_glass"])))
        p, n = glass.positions.astype(float), glass.normals.astype(float)
        see = p - export.bike.EYE * [1, 1, -1]
        see /= np.linalg.norm(see, axis=1)[:, None]
        back = see - 2 * (see * n).sum(axis=1)[:, None] * n
        a = np.radians(export.bike.LOOK)  # 騎士視線朝下，轉回水平
        back = back @ np.array([[1, 0, 0], [0, np.cos(a), np.sin(a)], [0, -np.sin(a), np.cos(a)]]).T
        self.assertTrue(np.all(back[:, 2] > 0.8))  # 模型的 +Z 為車後
        out = np.degrees(np.arctan2(back[:, 0], back[:, 2])) * np.sign(p[:, 0])  # 往外側為正
        self.assertTrue(-18 < out.min() < 0 and 12 < out.max() < 29, (out.min(), out.max()))  # 後方鏡頭左右各拍 30 度
        high = np.degrees(np.arcsin(back[:, 1]))
        self.assertTrue(-19 < high.min() < -10 and 3 < high.max() < 11, (high.min(), high.max()))  # 路面與地平線都看得到


class IndexTest(unittest.TestCase):
    def test_selection_can_cross_the_end_of_the_index(self):
        index = {"parts": [{"release": x} for x in "abcd"]}
        self.assertEqual([x["release"] for x in export.select(index, "c", "a")], ["c", "d", "a"])
        with self.assertRaises(export.ExportError):
            export.select(index, "a", "z")


class GatherTest(unittest.TestCase):
    def test_each_part_uses_one_of_few_layer_sets(self):
        n = export.N
        rng = np.random.default_rng(3)
        layers = {}
        for name in ("Trees", "Verge", "Paddy", "Orchard", "Water", "Paved"):
            mark = np.zeros((n, n), np.uint8)
            for i, j in rng.integers(0, n - 40, (12, 2)):
                mark[i : i + 40, j : j + 40] = rng.integers(2, 255)
            layers[name] = mark
        out = export.gather(layers)
        seen = set()
        for i in range(0, n - 1, export.PART):
            for j in range(0, n - 1, export.PART):
                box = np.s_[i : i + export.PART + 1, j : j + export.PART + 1]
                seen.add(tuple(name for name in out if out[name][box].any()))
        self.assertLessEqual(len(seen), 5)
        for name, mark in out.items():
            old = layers.get(name, np.zeros((n, n), np.uint8))
            changed = mark != old
            self.assertLessEqual(changed.sum(), 64)
            self.assertTrue((mark[changed] == 1).all())


class Shelf(unittest.TestCase):
    def test_reef_platform_is_marked_by_full_sand_and_gravel(self):
        blank = np.zeros((1001, 1001), np.uint8)
        extra = {k: blank.copy() for k in ("street", "sand", "quay", "reef", "roof", "view", "flat")}
        extra["flat"][200:400, 200:400] = 255
        extra["sand"][200:400, 400:600] = 255
        got = export.dress({"Trees": np.full((export.N, export.N), 255, np.uint8)}, extra, np.ones((export.N, export.N)))
        self.assertEqual([int(got[k][302, 302]) for k in ("Sand", "Verge", "Trees")], [255, 255, 0])
        self.assertEqual([int(got[k][504, 302]) for k in ("Sand", "Verge", "Trees")], [255, 0, 0])

    def test_beach_and_rocky_shore_run_on_under_the_water(self):
        blank = np.zeros((1001, 1001), np.uint8)
        extra = {k: blank.copy() for k in ("street", "sand", "quay", "reef", "roof", "view", "flat")}
        extra["sand"][:500, :300], extra["reef"][500:, :300] = 255, 255  # [北, 東]
        solid = np.zeros((export.N, export.N))
        solid[:302] = 1  # [東, 北]
        got = export.dress({}, extra, solid)
        self.assertEqual([[int(got[k][e, n]) for k in ("Sand", "Verge")] for e, n in ((290, 100), (308, 100), (290, 800), (308, 800), (340, 100))], [[255, 0], [255, 0], [255, 255], [255, 255], [0, 0]])

    def test_viewpoint_grass_stays_off_the_main_road(self):
        blank = np.zeros((1001, 1001), np.uint8)
        extra = {k: blank.copy() for k in ("street", "sand", "quay", "reef", "roof", "view", "flat")}
        extra["view"][:] = 255
        road = np.zeros((export.N, export.N), np.uint8)
        road[300:310] = 255
        got = export.dress({"Verge": road}, extra, np.ones((export.N, export.N)))["Grass"]
        self.assertEqual(int(got[300:310].max()), 0)
        self.assertGreater(int(got[600, 600]), 60)


if __name__ == "__main__":
    unittest.main()
