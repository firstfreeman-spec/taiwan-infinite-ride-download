"""往南第五批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "south_05.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
MINE = [TILES / k / "0.1.0" for k in RECIPE["tiles"]]
OLD = [TILES / f"tw121_283_{k}" / "0.1.0" for k in (2584, 2585, 2586, 2587)]
FILES = ("route.json", "route_reverse.json")


def load(path):
    return json.loads(path.read_text("utf-8"))


def line(folders, file):
    """一律由南往北，附上每段的橋名。"""
    nodes, edges = {}, {}
    for folder in folders:
        data = load(folder / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    way = [edges[k] for k in load(folders[0] / file)["ordered_edges"]]
    assert all(x["to"] == y["from"] for x, y in zip(way, way[1:]))
    road, bridge = np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)]), [x.get("bridge") for x in way]
    return (road, bridge) if file == "route.json" else (road[::-1], bridge[::-1])


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "south-05-0.1.0.json")
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 3 and 3090 < x["length_m"] < 3130 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert report["bridges"]["names"] == ["玉興橋"]
    for folder in MINE:
        data = load(folder / "manifest.json")
        assert data["synthetic"] is False and data["unverified"] == RECIPE["unverified"]
        assert {x["asset"] for x in load(folder / "instances.json")} <= {"bridge.glb"}


def test_yuxing_bridge_is_whole_and_level():
    assert RECIPE["network"]["level_decks"] == ["玉興橋"]
    (ahead, bridge), (back, other) = (line(MINE, x) for x in FILES)
    for road, names in ((ahead, bridge), (back, other)):
        step = np.hypot(*np.diff(road[:, :2], axis=0).T)
        assert 167 < step[[x == "玉興橋" for x in names]].sum() < 173  # 公路局資料為 170 m
        assert names[0] is None and names[-1] is None
    deck = ahead[1:][[x == "玉興橋" for x in bridge]]
    far = np.hypot(*(deck[:, None, :2] - back[None, :, :2]).transpose(2, 0, 1))
    assert 9 < far.min(axis=1).min() and far.min(axis=1).max() < 16
    assert np.abs(deck[:, 2] - back[far.argmin(axis=1), 2]).max() < 0.05


def test_curves_and_grades_stay_rideable():
    for file in FILES:
        road = line(MINE, file)[0]
        s = np.r_[0, np.hypot(*np.diff(road[:, :2], axis=0).T).cumsum()]
        at = np.arange(0, s[-1], 5)
        d = np.diff(np.stack([np.interp(at, s, road[:, k]) for k in range(3)], axis=1), axis=0)
        assert np.abs(d[:, 2] / np.hypot(d[:, 0], d[:, 1])).max() < 0.045
        assert 5 / np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))).max() > 155


def test_terrain_and_road_meet_the_fourth_south_batch():
    assert package.digest(OLD[0] / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    mine = _terrain(MINE[-1] / "terrain_ring.tif", 282999, 2584001, 1003)
    north = _terrain(OLD[0] / "terrain_ring.tif", 282999, 2585001, 1003)
    assert np.array_equal(mine[-3:], north[:3])  # row 0 在最南
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    for file in FILES:
        a, b = line(MINE, file)[0], line(OLD, file)[0]
        gap = b[0] - a[-1]
        assert 5 < np.hypot(*gap[:2]) < 14 and abs(gap[2]) < 0.15
        assert abs(turn(a[-6], a[-1]) - turn(a[-1], b[0])) < 3 and abs(turn(a[-1], b[0]) - turn(b[0], b[5])) < 3  # 接頭在彎道上
