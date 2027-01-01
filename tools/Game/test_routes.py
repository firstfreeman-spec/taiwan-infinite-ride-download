import json
import os
import unittest
from pathlib import Path

import numpy as np

import export
import routes
import streets

OSM = Path(os.environ.get("TIR_OSM", "C:/TaiwanInfiniteRide/來源資料/小琉球/xiaoliuqiu-osm.json"))


def oval():
    """長 1.2 公里的圓角長方形，南邊有兩個路口。"""
    a = np.linspace(0, 2 * np.pi, 400)[:-1]
    u, v = np.cos(a), np.sin(a)
    k = (np.abs(u) ** 8 + np.abs(v) ** 8) ** (-1 / 8)
    return np.column_stack([185500 + 300 * u * k, 2470500 + 200 * v * k, np.full(len(a), 5.0)])


class Fake:
    """兩條接環島公路的街道與一條橫的，圍出一段繞路。"""

    way = np.array([[185400, 2470300], [185400, 2470200], [185600, 2470200], [185600, 2470300]], float)

    def ways(self, test):
        for k, (a, b) in enumerate(((0, 1), (1, 2), (2, 3))):
            tags = {"highway": "residential"}
            if test(tags):
                yield {"id": k + 1, "tags": tags, "nodes": [a, b]}, self.way[[a, b]]


class Branch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = oval()
        cls.ring = streets.Ring(path)
        cls.parts = streets.shape(streets.trace(Fake(), cls.ring, [Fake.way]), cls.ring, lambda xy: np.full(len(xy), 6.0), [Fake.way])
        closed = np.vstack([path, path[:1]])
        cls.rides = {"counterclockwise": export.make_ring(closed), "clockwise": export.make_ring(closed[::-1])}
        isle = {"routes": {"繞": {"key": "way", "line": Fake.way.tolist()}}}
        cls.built = routes.build(isle, cls.parts, cls.ring, cls.rides, export.LANE)

    def test_both_directions_stay_on_the_pavement(self):
        self.assertEqual(set(self.built), {("繞", "clockwise"), ("繞", "counterclockwise")})
        paved = routes.Paved(self.parts, self.ring)
        for one in self.built.values():
            self.assertGreater(paved.margin(one["line"][:, :2])[0].min(), 0.5)

    def test_the_lane_is_smooth_and_closed(self):
        for one in self.built.values():
            p = np.vstack([one["line"], one["line"][:3]])
            step = np.diff(p, axis=0)
            self.assertLess(np.abs(np.hypot(*step[:, :2].T) - 0.5).max(), 0.02)
            self.assertLess(np.abs(step[:, 2]).max(), 0.12)
            turn = np.abs(np.degrees(np.diff(np.unwrap(np.arctan2(step[:, 1], step[:, 0])))))
            self.assertLess(turn.max(), 0.5 / 3.0 * 57.3)  # 半徑不小於 3 m
            self.assertGreater(one["speed"].min(), 1.5)

    def test_switching_does_not_move_the_rider(self):
        """照遊戲 TirRoute.cpp 的算法換線，位置與速度都不變。"""
        for (_, way), one in self.built.items():
            main, fast = self.rides[way]
            f, other = one["at"], np.column_stack([one["line"], one["speed"]])
            all_, total = len(main) * 50.0, len(other) * 50.0
            for i in [*range(0, int(f["leave_cm"] / 50) + 1, 7), *range(int(f["join_cm"] / 50), len(main), 7)]:
                at = i * 50.0
                there = at * f["out_cm"] / f["leave_cm"] if at <= f["leave_cm"] else f["back_cm"] + (at - f["join_cm"]) * (total - f["back_cm"]) / (all_ - f["join_cm"])
                k, w = int(there // 50), there / 50 % 1
                q = other[k % len(other)] * (1 - w) + other[(k + 1) % len(other)] * w
                self.assertLess(np.linalg.norm(q[:3] - main[i]), 0.03)
                self.assertLess(abs(q[3] - fast[i]), 0.1)

    def test_the_two_lines_really_differ_between_the_forks(self):
        for (_, way), one in self.built.items():
            main = self.rides[way][0]
            f = one["at"]
            middle = one["line"][int((f["out_cm"] + f["back_cm"]) / 100)]
            self.assertGreater(np.hypot(*(main[:, :2] - middle[:2]).T).min(), 50)

    def test_no_gap_in_the_pavement_under_the_wheels(self):
        """岔路口轉角沒鋪到的三角地要補上，行駛線貼著路面。"""
        import copy

        path = oval()
        closed, ids = np.vstack([path, path[:1]]), np.append(np.arange(len(path)), 0)
        bore = np.zeros(len(path), bool)
        tiles = {f"tw121_185_{k}": None for k in (2469, 2470)}
        rows = export.road_parts([(ids[::-1], closed[::-1], bore), (ids, closed, bore)], tiles, streets.mouths(self.parts))
        built = copy.deepcopy(self.built)
        self.assertGreater(routes.settle(built, self.rides, rows, (self.parts, self.ring, {}), export.PAVING), 0)
        faces = []
        for name in tiles:
            paver = streets.Paver(self.parts, self.ring, name, {})
            for one in self.parts:
                paver.street(one, *export.PAVING)
            faces += [np.asarray(p, float)[np.asarray(k).reshape(-1, 3)] for p, _, k in rows[name].get(export.PAVING[0], []) + paver.rows.get(export.PAVING[0], [])]
        faces = np.concatenate(faces)
        for one in built.values():
            a, b = int(one["at"]["out_cm"] / 50), int(one["at"]["back_cm"] / 50)
            gap = one["line"][a:b, 2] + export.LIFT - routes.heights(one["line"][a:b, :2], faces)
            self.assertTrue(np.isfinite(gap).all())
            self.assertLess(np.abs(gap).max(), 0.06)

    def test_houses_along_the_branch_count_as_roadside(self):
        near = routes.sides({"routes": {"繞": {"key": "way", "line": Fake.way.tolist()}}}, self.ring)
        self.assertLess(near.near(np.array([[185500.0, 2470195.0]]))[0][0], 6)
        self.assertIs(routes.sides({}, self.ring), self.ring)

    def test_the_light_is_green_for_the_way_ridden(self):
        marks = [{"kind": "signal", "at": [x, y], "face": face, "go": go} for x, y, face, go in ((5, 5, [0, -1], True), (-5, -5, [0, 1], True), (5, -5, [1, 0], False), (-5, 5, [-1, 0], False))]
        north = np.column_stack([np.zeros(200), np.arange(200) * 0.5 - 50, np.zeros(200)])
        self.assertEqual(routes.green(north, marks), "A")
        self.assertEqual(routes.green(north[:, [1, 0, 2]], marks), "B")


@unittest.skipUnless(OSM.exists(), "沒有原始地圖資料")
class Real(unittest.TestCase):
    def test_every_route_passes_its_landmark_on_real_roads(self):
        import island

        source = island.Source(OSM)
        place = island.network(source)[1]
        trail = routes.trails(source)["紅綠燈"]["line"]
        self.assertLess(np.hypot(*(trail - place[940496969]).T).min(), 0.01)
        self.assertLess(np.hypot(*np.diff(trail, axis=0).T).sum(), 1400)
        self.assertEqual(routes.load(json.loads(json.dumps(routes.save({"a": {"key": "k", "line": trail}}))))["a"]["line"].shape, trail.shape)


if __name__ == "__main__":
    unittest.main()
