import unittest

import numpy as np

import export
import landcover
import scenery
import town
from tir_gis import glb


def ground(wood=()):
    """南邊 500 m 是市鎮，其餘為農田，另有零星建成區與指定的樹林（公里座標）。"""
    tiles = np.array([(e, n) for e in range(198, 203) for n in range(2639, 2647)])
    kind = np.full((len(tiles), 100, 100), landcover.CROP, np.uint8)
    built = np.zeros_like(kind)
    for k, (e, n) in enumerate(tiles):
        if n == 2640:
            kind[k, :, :70], built[k, :, :50] = landcover.BUILT, 255
        elif n > 2640:
            kind[k, 45:48, 20:40] = landcover.BUILT
        if (e, n) in wood:
            kind[k] = landcover.WOOD
    return landcover.Land(tiles, kind, built)


def straight(length=2000.0, bridge=None, wood=()):
    """兩向各一條直路，往北與往南，中線相距 12 m。z 固定 10 m。"""
    n = np.arange(0, length + 1, 5.0)
    east = np.column_stack([np.full(len(n), 200506.0), 2640000 + n, np.full(len(n), 10.0)])
    west = np.column_stack([np.full(len(n), 200494.0), 2640000 + n[::-1], np.full(len(n), 10.0)])
    none = np.zeros(len(n) - 1, bool)
    guide = scenery.Guide([((), east, none), ((), west, none)], {}, ground(wood))
    if bridge:
        for way in guide.ways:
            way["bridge"] = (way["p"][:, 1] > bridge[0]) & (way["p"][:, 1] < bridge[1])
        guide.bridge = np.concatenate([w["bridge"] for w in guide.ways])
    return guide


class SceneryTest(unittest.TestCase):
    def test_houses_keep_off_the_road_and_each_other(self):
        guide = straight()
        homes = scenery.homes(guide)
        self.assertGreater(len(homes), 60)
        self.assertEqual([(h["kind"], h["e"], h["n"]) for h in homes], [(h["kind"], h["e"], h["n"]) for h in scenery.homes(straight())])
        boxes = []
        for h in homes:
            side = np.array([h["facing"][1], -h["facing"][0]])
            corners = np.array([h["middle"] + side * u * h["wide"] / 2 + h["facing"] * v * h["deep"] / 2 for u in (-1, 1) for v in (-1, 1)])
            self.assertGreater(guide.tree.query(corners)[0].min(), scenery.HALF + 2)
            boxes.append((*corners.min(axis=0), *corners.max(axis=0)))
        b = np.array(boxes)
        over = np.minimum(b[:, None, 2:], b[None, :, 2:]) - np.maximum(b[:, None, :2], b[None, :, :2])
        clash = (over > 1.2).all(axis=2) & ~np.eye(len(b), dtype=bool)
        self.assertEqual(clash.sum(), 0)

    def test_shops_face_the_road(self):
        for h in scenery.homes(straight()):
            if h["kind"] in town.SHOPS and abs(h["middle"][0] - 200500) < 25:
                toward = np.sign(200500 - h["middle"][0])
                self.assertEqual(round(h["yaw"]), 90 if toward > 0 else 270)

    def test_fields_leave_road_houses_and_town_free(self):
        guide = straight()
        h = np.full((scenery.N, scenery.N), 10.0)
        near = scenery.seat(scenery.homes(guide), np.full((1001, 1001), 10.0), 200000, 2641000, {})
        layers = scenery.paint({}, h, 200000, 2641000, guide, near)
        crops = sum(layers.get(k, 0).astype(int) for k in ("Paddy", "Ripe", "Soil", "Orchard"))
        self.assertGreater((crops > 0).mean(), 0.4)
        self.assertLessEqual(crops.max(), 255)  # 一處只種一種
        at = np.linspace(0, 1000, scenery.N)
        self.assertEqual(crops[(at > 489) & (at < 511)].max(), 0)
        for one in near:
            i, j = (np.array(one["middle"]) - [200000, 2641000]) / 1000 * (scenery.N - 1)
            if 0 <= i < scenery.N and 0 <= j < scenery.N:
                self.assertEqual(crops[int(i), int(j)], 0)

    def test_guard_rails_only_beside_drops_and_never_in_the_lane(self):
        guide, objects = straight(), {}
        ground = np.full((1001, 1001), 9.98)
        ground[:, 512:] = 5.0  # 東側是低地
        data = scenery.street("tw121_200_2641", ground, guide, objects)
        rail = np.vstack([p.positions for p in glb.read(data) if p.material == "M_Town_Rail"])
        self.assertGreater(rail[:, 0].min(), 506 + scenery.HALF)
        flat = scenery.street("tw121_200_2641", np.full((1001, 1001), 9.98), guide, {})
        self.assertNotIn("M_Town_Rail", [p.material for p in glb.read(flat)])

    def test_nothing_hangs_low_over_the_lane(self):
        guide = straight(bridge=(2641300, 2641600))
        ground = np.full((1001, 1001), 9.98)
        ground[310:590] = 1.0
        for p in glb.read(scenery.street("tw121_200_2641", ground, guide, {})):
            xyz = p.positions
            for middle in (494, 506):
                inside = (np.abs(xyz[:, 0] - middle) < scenery.HALF - 0.05) & (xyz[:, 1] > 10.05) & (xyz[:, 1] < 15)
                self.assertFalse(inside.any(), p.material)

    def test_town_ground_meets_the_road(self):
        guide = straight()
        h = scenery.level(np.full((1001, 1001), 9.2), 200000, 2640000, guide)
        self.assertAlmostEqual(h[300, 514], 9.97, places=2)
        self.assertAlmostEqual(h[300, 560], 9.2)

    def test_houses_and_trees_follow_the_land_cover(self):
        guide = straight(4000.0, wood=[(200, 2642)])
        homes = scenery.homes(guide)
        self.assertTrue((guide.land.kinds(np.array([x["middle"] for x in homes])) == landcover.BUILT).all())
        self.assertTrue(any(x["middle"][1] > 2641000 for x in homes))
        flat = np.full((scenery.N, scenery.N), 10.0)
        at = np.linspace(0, 1000, scenery.N)
        base = export.cover(flat, 200000, 2642000, [], [], guide.land.part(200000, 2642000, at, landcover.WOOD))
        layers = scenery.paint(base, flat, 200000, 2642000, guide, [])
        self.assertLess((layers.get("Paddy", flat * 0) > 0).mean(), 0.02)  # 只剩與鄰格交界的一小條
        self.assertGreater(layers["Trees"][100, 500], 200)

    def test_poles_are_round_from_top_to_bottom(self):
        """電桿不論哪個高度，表面離中心都等於那個高度的半徑，條紋不會凸出來。"""
        for d in town.build()["pole"][:1]:
            near = [p for p in glb.read(d) if p.material in ("M_Town_Concrete", "M_Town_Wall_hazard_yellow", "M_Town_Wall_hazard_black")]
            self.assertEqual(len(near), 3)
            q = np.vstack([p.positions for p in near])
            out = np.hypot(q[:, 0], q[:, 2])
            q, out = q[out > 0.05], out[out > 0.05]
            self.assertLess(np.abs(out - (0.17 - 0.07 * (q[:, 1] + 0.3) / 10.5)).max(), 0.001)
            paint = np.vstack([p.positions for p in near if "hazard" in p.material])
            self.assertLess(paint[:, 1].min(), 0)  # 漆到地面

    def test_models_fit_the_format(self):
        for name, lods in town.build().items():
            counts = [sum(len(p.indices) for p in glb.read(d)) for d in lods]
            self.assertEqual(counts, sorted(counts, reverse=True), name)
            for d in lods:
                for p in glb.read(d):
                    self.assertTrue(np.allclose(np.linalg.norm(p.normals, axis=1), 1, atol=1e-3))
                    a, b, c = (p.positions[p.indices[k::3]] for k in range(3))
                    self.assertGreater((np.cross(b - a, c - a) * p.normals[p.indices[::3]]).sum(axis=1).min(), 1e-8, f"{name} {p.material}")

    def test_lamps_line_the_whole_road(self):
        guide, h, few, many = straight(), np.full((1001, 1001), 10.0), {}, {}
        scenery.street("tw121_200_2641", h, guide, few)
        scenery.street("tw121_200_2641", h, guide, many, lamps=True)
        self.assertGreater(len(many["lamp"]), len(few.get("lamp", [])))
        at = np.sort([x[1] for x in many["lamp"]])
        self.assertLess(np.diff(at).max(), 62)
        self.assertGreater(guide.tree.query(np.array([x[:2] for x in many["lamp"]]) + [200000, 2641000])[0].min(), scenery.HALF + 0.8)
        for x in many["lamp"]:  # 燈臂朝向車道
            arm = np.array([np.sin(np.radians(x[3])), np.cos(np.radians(x[3]))])
            before = np.array(x[:2]) + [200000, 2641000]
            self.assertLess(guide.tree.query(before + arm * 2.5)[0], guide.tree.query(before)[0])


if __name__ == "__main__":
    unittest.main()
