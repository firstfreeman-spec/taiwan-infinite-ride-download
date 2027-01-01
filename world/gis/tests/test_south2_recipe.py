"""往南第二批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "south_02.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
NEW = TILES / "tw121_285_2592" / "0.1.0"
EAST = TILES / "tw121_286_2592" / "0.1.0"
UP = TILES / "tw121_285_2593" / "0.1.0"


def load(path):
    return json.loads(path.read_text("utf-8"))


def line(file):
    nodes, edges = {}, {}
    for tile in RECIPE["tiles"]:
        data = load(TILES / tile / "0.1.0" / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    way = [edges[k] for k in load(NEW / file)["ordered_edges"]]
    assert all(x["to"] == y["from"] for x, y in zip(way, way[1:]))
    return np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)])


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "south-02-0.1.0.json")
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 2 and 2450 < x["length_m"] < 2530 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert set(report["bridges"]["names"]) == {"三福橋", "三民橋", "三笠橋"}
    for tile in RECIPE["tiles"]:
        folder = TILES / tile / RECIPE["version"]
        data = load(folder / "manifest.json")
        assert data["synthetic"] is False and data["unverified"] == RECIPE["unverified"]
        assert "dtm_other_years" not in data["derivation"]
        assert {x["asset"] for x in load(folder / "instances.json")} <= {"bridge.glb"}


def test_terrain_meets_the_first_south_batch_exactly():
    for join, folder in zip(RECIPE["network"]["joins"], (EAST, UP)):
        assert package.digest(folder / "manifest.json") == join["sha256"]
    mine = _terrain(NEW / "terrain_ring.tif", 284999, 2593001, 1003)
    east = _terrain(EAST / "terrain_ring.tif", 285999, 2593001, 1003)
    up = _terrain(UP / "terrain_ring.tif", 284999, 2594001, 1003)
    assert np.array_equal(mine[:, -3:], east[:, :3]) and np.array_equal(mine[-3:], up[:3])  # row 0 在最南


def test_latest_road_is_divided_only_south_of_the_village():
    assert not RECIPE["network"]["undivided"]
    ahead, back = line("route.json"), line("route_reverse.json")
    gap = np.array([np.hypot(*(back[:, :2] - p[:2]).T).min() for p in ahead])
    assert gap[ahead[:, 1] > 2591510].max() == 0
    assert gap[(ahead[:, 1] > 2590300) & (ahead[:, 1] < 2591400)].min() > 7


def test_road_points_at_the_first_batch_with_a_short_gap():
    end = line("route.json")[-6:]
    old = np.array([x["enh"] for x in load(EAST / "roads.json")["nodes"]])
    old = old[np.hypot(*(old - end[-1])[:, :2].T).argsort()][:6]
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    assert 0 < np.hypot(*(old[0] - end[-1])[:2]) < 14
    assert abs(turn(end[0], end[-1]) - turn(end[-1], old[0])) < 0.5
    assert abs((old[0] - end[-1])[2]) < 0.6


def test_curves_and_grades_stay_rideable():
    for file in ("route.json", "route_reverse.json"):
        way = line(file)
        s = np.r_[0, np.hypot(*np.diff(way[:, :2], axis=0).T).cumsum()]
        at = np.arange(0, s[-1], 5)
        d = np.diff(np.stack([np.interp(at, s, way[:, k]) for k in range(3)], axis=1), axis=0)
        assert np.abs(d[:, 2] / np.hypot(d[:, 0], d[:, 1])).max() < 0.045
        assert 5 / np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))).max() > 65
