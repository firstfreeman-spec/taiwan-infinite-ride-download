"""往南第一批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "south_01.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
WUHE = TILES / "tw121_286_2594" / "0.8.0"
NORTH = TILES / "tw121_286_2593" / "0.1.0"


def load(path):
    return json.loads(path.read_text("utf-8"))


def line(file):
    nodes, edges = {}, {}
    for tile in RECIPE["tiles"]:
        data = load(TILES / tile / "0.1.0" / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    way = [edges[k] for k in load(NORTH / file)["ordered_edges"]]
    assert all(x["to"] == y["from"] for x, y in zip(way, way[1:]))
    return np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)])


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "south-01-0.1.0.json")
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 3 and 3000 < x["length_m"] < 3030 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    for tile in RECIPE["tiles"]:
        folder = TILES / tile / RECIPE["version"]
        data = load(folder / "manifest.json")
        assert data["synthetic"] is False and data["source_year"] == 2023 and data["unverified"] == RECIPE["unverified"]
        assert "dtm_other_years" not in data["derivation"]  # 四幅都是 2023 年，不需例外
        assert load(folder / "instances.json") == []


def test_terrain_meets_wuhe_exactly():
    assert package.digest(WUHE / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    old = _terrain(WUHE / "terrain_ring.tif", 285999, 2595001, 1003)
    new = _terrain(NORTH / "terrain_ring.tif", 285999, 2594001, 1003)
    assert np.array_equal(old[:3], new[-3:])


def test_old_road_is_undivided_both_ways():
    ahead, back = line("route.json"), line("route_reverse.json")
    assert np.array_equal(ahead, back[::-1]) and ahead[-1, 1] > ahead[0, 1]


def test_road_points_at_wuhe_with_a_short_gap():
    end = line("route.json")[-6:]
    old = np.array([x["enh"] for x in load(WUHE / "roads.json")["nodes"]])
    old = old[old[:, 1].argsort()][:6]
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    grade = lambda p, q: (q - p)[2] / np.hypot(*(q - p)[:2])
    assert 0 < np.hypot(*(old[0] - end[-1])[:2]) < 12
    assert abs(turn(end[0], end[-1]) - turn(end[-1], old[0])) < 0.5 and abs(turn(end[-1], old[0]) - turn(old[0], old[-1])) < 0.5
    assert abs(grade(end[0], end[-1]) - grade(end[-1], old[0])) < 0.01


def test_hairpins_and_climb_stay_rideable():
    way = line("route.json")
    s = np.r_[0, np.hypot(*np.diff(way[:, :2], axis=0).T).cumsum()]
    at = np.arange(0, s[-1], 5)
    p = np.stack([np.interp(at, s, way[:, k]) for k in range(3)], axis=1)
    d = np.diff(p, axis=0)
    assert np.abs(d[:, 2] / np.hypot(d[:, 0], d[:, 1])).max() < 0.09
    assert 5 / np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))).max() > 35
    assert 105 < way[-1, 2] - way[0, 2] < 120
