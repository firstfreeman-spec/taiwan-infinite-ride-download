import json
import math
import unittest
from pathlib import Path

import numpy as np

import island
from tir_gis import glb


def one(p, **more):
    return {"p": p, "floors": 2, "temple": False, "tin": False, "open": False, "front": 0, "shop": True, "roll": [0.4] * 8, "kind": "house", **island.box_of(np.array(p, float))} | more


class Route(unittest.TestCase):
    def test_chain_joins_pieces_in_any_order(self):
        a, b, c, d = (0.0, 0.0), (100.0, 0.0), (100.0, 80.0), (0.0, 80.0)
        _, got = island.chain([([1, 2], [a, b]), ([4, 3], [d, c]), ([2, 3], [b, c]), ([1, 4], [a, d])])
        self.assertEqual(len(got), 4)
        self.assertAlmostEqual(abs(island.area(got)), 8000)

    def test_chain_refuses_gap(self):
        with self.assertRaises(ValueError):
            island.chain([([1, 2, 3], [(0, 0), (1, 0), (1, 1)])])

    def test_chain_refuses_two_rings(self):
        ring = lambda k: ([k, k + 1, k + 2, k], [(0, 0), (1, 0), (1, 1), (0, 0)])
        with self.assertRaises(ValueError):
            island.chain([ring(1), ring(10)])

    def test_corner_leaves_room_for_the_road(self):
        p = island.smooth_ring(np.array([(0, 0), (0, 200), (300, 200), (300, 0)], float), 2.0)
        self.assertGreater(island.area(p), 0)  # 一律逆時針
        a, b = np.roll(p, 1, axis=0), np.roll(p, -1, axis=0)
        u, v = p - a, b - p
        turn = np.abs(np.arctan2(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0], (u * v).sum(axis=1)))
        self.assertLess((turn / np.hypot(*u.T)).max(), 1 / 4.5)


class Coastal(unittest.TestCase):
    place = {1: (0, 0), 2: (100, 0), 3: (100, 80), 4: (0, 80), 5: (130, -10), 6: (130, 90)}
    link = {2: {5}, 5: {2, 6}, 6: {5, 3}, 3: {6}}

    def test_detour_replaces_the_short_side_either_way(self):
        ids, xy = [1, 2, 3, 4], np.array([self.place[k] for k in (1, 2, 3, 4)], float)
        for via in ([2, 5, 3], [3, 5, 2]):
            seq, out = island.detour(ids, xy, via, self.link, self.place)
            self.assertEqual(set(seq), {1, 2, 3, 4, 5, 6})
            self.assertEqual(len(out), 6)
            self.assertAlmostEqual(abs(island.area(out)), 8000 + (80 + 100) / 2 * 30)

    def test_detour_refuses_a_missing_road(self):
        with self.assertRaises(ValueError):
            island.detour([1, 2, 3, 4], np.array([self.place[k] for k in (1, 2, 3, 4)], float), [2, 3], {}, self.place)

    def test_house_is_cut_back_from_the_road(self):
        line = np.column_stack([np.arange(0, 100, 2.0), np.zeros(50)])
        house = np.array([(40, 3), (50, 3), (50, 13), (40, 13)], float)
        tree = island.cKDTree(line)
        self.assertGreaterEqual(island.trim(house, line, tree, 4.6)[:, 1].min(), 4.5)
        self.assertIsNone(island.trim(house - [0, 7], line, tree, 4.6))


class Harbour(unittest.TestCase):
    def test_water_beside_the_road_stays_water(self):
        away = np.array([2.0, 6.0, 12.0, 40.0])
        level, base = np.full(4, 2.6), np.full(4, 0.35)  # 0.35 為地形在水面處的暫用高度
        wet = island.bank(base, np.zeros(4, bool), away, level)
        self.assertAlmostEqual(wet[0], 2.6)
        self.assertGreater(wet[1], 1.5)  # 路肩邊坡
        self.assertEqual(wet[2:].tolist(), [0, 0])
        dry = island.bank(np.full(4, 9.0), np.ones(4, bool), away, level)
        self.assertAlmostEqual(dry[2], 2.6 + 7 * 0.7)
        self.assertEqual(dry[3], 9)

    def test_wharf_is_flat_by_the_water_and_meets_the_road(self):
        harbour = np.array([1, 5, 13, 20, 40.0])
        flat = island.wharf(np.full(5, 5.0), np.ones(5, bool), harbour, 99.0, 0.0)
        np.testing.assert_allclose(flat, [island.QUAY] * 3 + [5, 5])
        road = island.wharf(np.full(4, 4.0), np.ones(4, bool), np.ones(4), np.array([3, 5, 6, 9.0]), 4.0)
        np.testing.assert_allclose(road, [4, 3.97, 2.97, island.QUAY])

    def test_walls_join_at_corners_and_stop_at_the_mouth(self):
        ring = np.array([[0, 0], [20, 0], [20, 10], [0, 10], [0, 0.0]])  # 東邊是港口的開口，南邊有一點靠近公路
        wet = lambda xy: ((xy[:, 0] > 0) & (xy[:, 1] > 0) & (xy[:, 1] < 10)) | (xy[:, 0] > 20)
        for p in (ring, ring[::-1]):
            got = island.walls([(p, True)], lambda xy: np.where(wet(xy), 0, 1.6), lambda xy: ~wet(xy), np.array([[10, -4.0]]))
            self.assertEqual({tuple(np.round(x["face"])) for x in got}, {(1, 0), (0, 1), (0, -1)})
            self.assertEqual(sum(map(sum, (x["caps"] for x in got))), 2)  # 一道牆，兩個盡頭
            self.assertGreaterEqual(min(math.hypot(e[0] - 10, e[1] + 4) for x in got for e in x["ends"]), 4.8)  # 牆頂不壓到路面
            corner = [np.array(e) + 0.9 * np.array(o) for x in got for e, o in zip(x["ends"], x["out"]) if np.allclose(e, [0, 10])]
            np.testing.assert_allclose(corner, [[0.9, 9.1]] * 2, atol=1e-3)

    def test_water_is_deep_in_front_of_walls_and_shallow_off_beaches(self):
        sea = np.zeros((60, 60), bool)
        sea[:, 20:] = True
        lined = np.zeros_like(sea)
        lined[:20, 19] = True
        deep = island.seabed(sea, lined)
        self.assertEqual(float(deep[:, :20].max()), 0)
        self.assertGreaterEqual(float(deep[:15, 20:].min()), 3)
        self.assertAlmostEqual(float(deep[50, 20]), 0.12, places=5)

    def test_harbour_outlines_from_ways_and_relations(self):
        ring = [{"lon": 120.36 + a, "lat": 22.34 + b} for a, b in ((0, 0), (1e-3, 0), (1e-3, 1e-3), (0, 0))]
        source = island.Source.__new__(island.Source)
        tags = {"landuse": "harbour", "natural": "water"}
        source.items = [
            {"type": "way", "tags": tags, "nodes": [1, 2, 3, 1], "geometry": ring}, {"type": "way", "tags": {"natural": "water"}, "nodes": [1, 2, 3, 1], "geometry": ring},
            {"type": "relation", "tags": tags, "members": [{"type": "way", "role": "outer", "geometry": ring}]}, {"type": "relation", "tags": {"landuse": "cemetery"}, "members": []}]
        self.assertEqual(len(island.basins(source)), 2)


class Platform(unittest.TestCase):
    def test_low_ground_between_beach_and_sea_is_reef(self):
        land = np.zeros((200, 200), bool)
        land[:, 50:] = True
        dem = np.full(land.shape, 0.2, "f4")
        dem[:, 120:] = 6
        beach = np.zeros(land.shape, bool)
        beach[60:140, 90:110] = True
        got = island.seaward(beach, land, dem, np.zeros(land.shape, bool))
        self.assertTrue(got[100, 55:88].all())
        self.assertFalse(got[beach].any() or got[~land].any() or got[:, 130:].any())
        self.assertFalse(island.seaward(beach, land, dem, land).any())

    def test_low_shelf_with_pools(self):
        dem = np.full((200, 200), 0.1, "f4")
        dem[:, :40] = 3
        flat = np.zeros(dem.shape, bool)
        flat[20:180, 20:180] = True
        h = island.platform(dem, flat, island.distance_transform_edt(flat), np.random.default_rng(1))
        self.assertEqual(h[~flat].max(), 0)
        low = h[flat & (np.arange(200)[None] > 60)]
        self.assertTrue(0.03 < (low == 0).mean() < 0.3)  # 潮池
        self.assertLess(np.median(low[low > 0]), 0.6)
        self.assertGreaterEqual(low[low > 0].min(), 0.1 - 1e-6)
        self.assertGreater(h[30:170, 21:26].min(), 0)  # 邊緣不挖洞，和海分開


class Outlook(unittest.TestCase):
    """邊長 1 km 的方形路線，東邊外側是海。"""
    def setUp(self):
        t = np.arange(0, 1000, 2.0)
        o = np.zeros(len(t))
        self.line = np.concatenate([np.column_stack(x) for x in ((t, o), (o + 1000, t), (1000 - t, o + 1000), (o, 1000 - t))]) + [island.WEST + 2000, island.SOUTH + 2000]

    def source(self, spots):
        lon, lat = island.transform("EPSG:3826", "EPSG:4326", *np.array(list(spots.values()), float).T.tolist())
        out = island.Source.__new__(island.Source)
        out.items = [{"type": "node", "id": k, "lon": a, "lat": b, "tags": {"tourism": "viewpoint"} if k < 100 else {}} for k, a, b in zip(spots, lon, lat)]
        return out

    def test_only_roadside_spots_open_the_view(self):
        x, y = island.WEST + 2000, island.SOUTH + 2000
        ends = {k: (x + 200 * i, y) for i, k in enumerate(island.SEASIDE[0], 1)}
        wide = island.lookouts(self.source({1: (x + 1030, y + 500), 2: (x + 970, y + 200), 3: (x + 1100, y + 800)} | ends), self.line)
        east = self.line[wide & (self.line[:, 0] == x + 1000)][:, 1] - y
        self.assertAlmostEqual(east.min(), 425, delta=4)  # 內陸側與太遠的觀景點不算
        self.assertAlmostEqual(east.max(), 575, delta=4)
        south = self.line[wide & (self.line[:, 1] == y)][:, 0] - x
        self.assertEqual((south.min(), south.max()), (200, 400))

    def test_low_trees_and_inland_trees_stay(self):
        n = np.full((island.M, island.M), 20.0, "f4")
        n[:, 3040:] = 5  # 路外 40 m 後是崖下
        land = np.ones(n.shape, bool)
        wide = np.zeros(len(self.line), bool)
        wide[700:800] = True
        view = island.outlook(n, land, self.line, np.full(len(self.line), 20.0), wide)
        row = view[2500]
        self.assertGreater(row[3020], 0.95)
        self.assertEqual((row[2980], row[3060]), (0, 0))
        self.assertEqual(view[2100].max(), 0)


class House(unittest.TestCase):
    shape = [(10, 10), (22, 10), (22, 16), (16, 16), (16, 24), (10, 24)]

    def test_triangles_cover_the_outline(self):
        p = np.array(self.shape, float)
        self.assertAlmostEqual(sum(island.area(p[list(t)]) for t in island.triangles(p)), island.area(p))

    def test_outline_and_heights(self):
        for more in ({}, {"tin": True}, {"temple": True, "floors": 1}, {"open": True, "floors": 1}):
            with self.subTest(more):
                data = island.houses("h", [one(self.shape, **more)], np.full((1001, 1001), 5.0), 0, 0, np.zeros((1001, 1001), bool))
                p = np.vstack([x.positions for x in glb.read(data)])
                self.assertLess(p[:, 0].max(), 22 + 4)
                self.assertGreater(p[:, 2].max(), -10 - 1e-3)
                self.assertLess(p[:, 1].min(), 5)
                self.assertGreater(p[:, 1].max(), 8)

    def test_walls_face_outwards(self):
        data = island.houses("h", [one([(10, 10), (20, 10), (20, 18), (10, 18)])], np.full((1001, 1001), 5.0), 0, 0, np.zeros((1001, 1001), bool))
        wall = max((x for x in glb.read(data) if "Wall" in x.material), key=lambda x: np.ptp(x.positions[:, 1]))
        flat = np.abs(wall.normals[:, 1]) < 0.1
        out = (wall.positions - [15, 0, -14])[flat]
        big = np.maximum(np.abs(out[:, 0]) / 5, np.abs(out[:, 2]) / 4) > 0.99
        self.assertGreater(((out * wall.normals[flat]).sum(axis=1)[big] > 0).mean(), 0.9)

    def test_only_the_tile_with_the_middle_builds_it(self):
        near, h, roof = [one([(995, 10), (1003, 10), (1003, 18), (995, 18)])], np.full((1001, 1001), 5.0), np.zeros((1001, 1001), bool)
        self.assertIsNotNone(island.houses("h", near, h, 0, 0, roof))
        self.assertIsNone(island.houses("h", near, h, 1000, 0, roof))


class Models(unittest.TestCase):
    def test_all_finite_and_sized(self):
        for name, data in island.models().items():
            p = np.vstack([x.positions for x in glb.read(data)])
            self.assertTrue(np.isfinite(p).all(), name)
            self.assertLess(np.ptp(p, axis=0).max(), 20, name)

    def test_reef_meshes(self):
        import export

        for name in export.CORAL:
            sizes = []
            for i in range(3):
                raw = (Path(island.__file__).resolve().parents[2] / "world" / "reef" / "0.1.0" / f"{name}_lod{i}.glb").read_bytes()
                item = json.loads(raw[20 : 20 + int.from_bytes(raw[12:16], "little")])
                use = item["meshes"][0]["primitives"][0]
                spot = item["accessors"][use["attributes"]["POSITION"]]
                self.assertLess(spot["min"][1], -0.7, name)  # 有一截埋在地裡
                sizes.append(item["accessors"][use["indices"]]["count"])
            self.assertTrue(sizes[0] > sizes[1] > sizes[2], name)
        self.assertTrue(8 < spot["max"][1] < 11)


class Lit(unittest.TestCase):
    def test_windows_keep_their_faces(self):
        import town
        from tir_gis import glb

        n = 400
        xyz = np.array([[[k * 3.0 + d, 0, 0], [k * 3.0 + d + 0.7, 0, 0], [k * 3.0 + d + 0.7, 1, 0], [k * 3.0 + d, 1, 0]] for k in range(n) for d in (0, 0.8)]).reshape(-1, 3).astype("<f4")
        tri = (np.arange(2 * n)[:, None] * 4 + [0, 1, 2, 0, 2, 3]).reshape(-1).astype("<u2")
        data = glb.pack("house", [glb.Part("M_Town_Glass", (0.1, 0.1, 0.1, 1.0), xyz, np.tile([0, 0, 1], (len(xyz), 1)).astype("<f4"), None, tri, 0.12)])
        self.assertEqual(town.lit(data), town.lit(data))
        parts = {p.material: p for p in glb.read(town.lit(data))}
        self.assertEqual(sum(len(p.indices) for p in parts.values()), len(tri))
        for p in parts.values():
            self.assertEqual(len(p.positions) % 8, 0)  # 左右兩片一起
        self.assertAlmostEqual(len(parts["M_Town_LitWarm"].positions) / len(xyz), 0.28, delta=0.08)


if __name__ == "__main__":
    unittest.main()
