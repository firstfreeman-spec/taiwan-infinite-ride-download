"""往南第四批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "south_04.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
MINE = [TILES / k / "0.1.0" for k in RECIPE["tiles"]]
OLD = [TILES / f"tw121_284_{k}" / "0.1.0" for k in (2587, 2588, 2589, 2590)]
FILES = ("route.json", "route_reverse.json")


def load(path):
    return json.loads(path.read_text("utf-8"))


def line(folders, file):
    nodes, edges = {}, {}
    for folder in folders:
        data = load(folder / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    way = [edges[k] for k in load(folders[0] / file)["ordered_edges"]]
    assert all(x["to"] == y["from"] for x, y in zip(way, way[1:]))
    road = np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)])
    return road if file == "route.json" else road[::-1]  # 一律由南往北


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "south-04-0.1.0.json")
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 3 and 3700 < x["length_m"] < 3780 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert report["bridges"]["names"] == ["大禹橋"]
    for folder in MINE:
        data = load(folder / "manifest.json")
        assert data["synthetic"] is False and data["unverified"] == RECIPE["unverified"]
        assert {x["asset"] for x in load(folder / "instances.json")} <= {"bridge.glb"}
        # 兩側慢車道與一段短支線未納入
        assert sorted(round(x["length_m"]) for x in data["derivation"]["left_out"]) == [62, 1960, 1963]


def test_both_directions_keep_to_the_inner_lanes():
    ahead, back = (line(MINE, x) for x in FILES)
    gap = np.array([np.hypot(*(back[:, :2] - p[:2]).T).min() for p in ahead[60:-60:5]])
    assert gap.min() > 7.5 and gap.max() < 13  # 外側慢車道相距超過 16 m
    height = [np.interp(np.arange(2586590, 2586646, 4), x[:, 1], x[:, 2]) for x in (ahead, back)]
    assert np.abs(height[0] - height[1]).max() < 0.05  # 大禹橋兩向橋面等高


def test_curves_and_grades_stay_rideable():
    for file in FILES:
        road = line(MINE, file)
        s = np.r_[0, np.hypot(*np.diff(road[:, :2], axis=0).T).cumsum()]
        at = np.arange(0, s[-1], 5)
        d = np.diff(np.stack([np.interp(at, s, road[:, k]) for k in range(3)], axis=1), axis=0)
        assert np.abs(d[:, 2] / np.hypot(d[:, 0], d[:, 1])).max() < 0.035
        assert 5 / np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))).max() > 140


def test_terrain_and_road_meet_the_third_south_batch():
    assert package.digest(OLD[0] / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    mine = _terrain(MINE[-1] / "terrain_ring.tif", 282999, 2588001, 1003)
    east = _terrain(OLD[0] / "terrain_ring.tif", 283999, 2588001, 1003)
    assert np.array_equal(mine[:, -3:], east[:, :3])
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    for file in FILES:
        a, b = line(MINE, file), line(OLD, file)
        gap = b[0] - a[-1]
        assert 20 < np.hypot(*gap[:2]) < 32 and abs(gap[2]) / np.hypot(*gap[:2]) < 0.035
        assert abs(turn(a[-6], a[-1]) - turn(a[-1], b[0])) < 0.5 and abs(turn(a[-1], b[0]) - turn(b[0], b[5])) < 0.5
