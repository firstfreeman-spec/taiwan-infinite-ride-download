"""往南第三批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np
import pytest

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "south_03.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
NEW = TILES / "tw121_284_2590" / "0.1.0"
EAST = TILES / "tw121_285_2590" / "0.1.0"


def load(path):
    return json.loads(path.read_text("utf-8"))


def line(folders, file):
    nodes, edges = {}, {}
    for folder in folders:
        data = load(folder / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    way = [edges[k] for k in load(folders[-1] / file)["ordered_edges"] if k in edges]
    return np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)]), way


MINE = [TILES / k / "0.1.0" for k in RECIPE["tiles"]]


@pytest.mark.parametrize("file", ["route.json", "route_reverse.json"])
def test_road_is_smooth_and_the_whole_bridge_is_included(file):
    road, way = line(MINE, file)
    assert all(x["to"] == y["from"] for x, y in zip(way, way[1:]))
    step = np.hypot(*np.diff(road[:, :2], axis=0).T)
    long = step[[x.get("bridge") == "太平溪橋" for x in way]].sum()
    assert 400 < long < 412  # 公路局資料為 405 m
    assert not way[0].get("bridge") and not way[-1].get("bridge")
    s = np.r_[0, step.cumsum()]
    at = np.arange(0, s[-1], 5)
    d = np.diff(np.stack([np.interp(at, s, road[:, k]) for k in range(3)], axis=1), axis=0)
    assert np.abs(d[:, 2] / np.hypot(d[:, 0], d[:, 1])).max() < 0.045
    assert 5 / np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))).max() > 300


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "south-03-0.1.0.json")
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 3 and 2750 < x["length_m"] < 2790 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert set(report["bridges"]["names"]) == {"太平溪橋", "三軒橋"}
    for folder in MINE:
        data = load(folder / "manifest.json")
        assert data["synthetic"] is False and data["unverified"] == RECIPE["unverified"]
        assert {x["asset"] for x in load(folder / "instances.json")} <= {"bridge.glb"}


def test_terrain_meets_the_second_south_batch_exactly():
    assert package.digest(EAST / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    mine = _terrain(NEW / "terrain_ring.tif", 283999, 2591001, 1003)
    east = _terrain(EAST / "terrain_ring.tif", 284999, 2591001, 1003)
    assert np.array_equal(mine[:, -3:], east[:, :3])


def test_both_carriageways_point_at_the_second_batch():
    old = [TILES / f"tw121_285_{k}" / "0.1.0" for k in (2590, 2591, 2592)]
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    for file in ("route.json", "route_reverse.json"):
        mine, other = line(MINE, file)[0], line(old, file)[0]
        if file == "route_reverse.json":
            mine, other = mine[::-1], other[::-1]
        gap = other[0] - mine[-1]
        assert 20 < np.hypot(*gap[:2]) < 32 and abs(gap[2]) < 0.2
        assert abs(turn(mine[-6], mine[-1]) - turn(mine[-1], other[0])) < 0.5
        assert abs(turn(mine[-1], other[0]) - turn(other[0], other[5])) < 0.5


def test_the_two_decks_of_the_long_bridge_are_level():
    ahead, way = line(MINE, "route.json")
    back = line(MINE, "route_reverse.json")[0]
    deck = ahead[1:][[x.get("bridge") == "太平溪橋" for x in way]]
    far = np.hypot(*(deck[:, None, :2] - back[None, :, :2]).transpose(2, 0, 1))
    assert np.abs(deck[:, 2] - back[far.argmin(axis=1), 2]).max() < 0.05
