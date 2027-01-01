"""北上第三批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "north_03.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
OLD = TILES / "tw121_287_2599" / "0.2.0"
FIRST = TILES / "tw121_287_2600" / "0.1.0"


def load(path):
    return json.loads(path.read_text("utf-8"))


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "north-03-0.1.0.json")
    assert report["tiles"] == RECIPE["tiles"]
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 2 and x["max_tangent_deg"] < 0.9 and x["length_m"] > 2140 for x in report["routes"].values())
    shortest = min(x["length_m"] for x in report["routes"].values())
    assert all(0 <= x["from_m"] < x["to_m"] <= shortest for x in RECIPE["unverified"])
    for tile in RECIPE["tiles"]:
        data = load(TILES / tile / RECIPE["version"] / "manifest.json")
        assert data["synthetic"] is False and data["source_year"] == 2023 and data["unverified"] == RECIPE["unverified"]
        assert len(data["derivation"]["left_out"]) == 4  # 迴轉道與匝道如實列出


def test_both_bridges_stand_clear_of_the_ground():
    report = verify(TILES / "north-03-0.1.0.json")["bridges"]
    assert sorted(report["names"]) == ["未命名橋", "虎頭溪橋"] and report["deck_error_m"] < 0.02
    assert 3 < report["above_ground_m"][1] < 6
    for route in load(FIRST / "manifest.json")["derivation"]["routes"]:
        assert abs(route["grade_percent"]["value"]) < 3
        assert sorted(x["name"] for x in route["bridges"]) == ["未命名橋", "虎頭溪橋"]
        assert all(35 < x["to_m"] - x["from_m"] < 55 for x in route["bridges"])


def test_terrain_meets_the_second_batch_exactly():
    """共用邊與兩側各 1 m 的高程，新舊區塊逐點相同。"""
    assert package.digest(OLD / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    old = _terrain(OLD / "terrain_ring.tif", 286999, 2600001, 1003)
    new = _terrain(FIRST / "terrain_ring.tif", 286999, 2601001, 1003)
    assert np.array_equal(old[-3:], new[:3])


def test_both_carriageways_point_at_the_second_batch():
    """缺口兩側的方向與坡度一致，日後補上直線即可。"""
    old, new = ({x["id"]: np.array(x["enh"]) for x in load(f / "roads.json")["nodes"]} for f in (OLD, FIRST))
    a_edges, b_edges = ({x["id"]: x for x in load(f / "roads.json")["edges"]} for f in (OLD, FIRST))
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    ahead_a = a_edges[load(OLD / "route.json")["ordered_edges"][-1]]
    ahead_b = b_edges[load(FIRST / "route.json")["ordered_edges"][0]]
    back_b = b_edges[load(FIRST / "route_reverse.json")["ordered_edges"][-1]]
    back_a = a_edges[load(OLD / "route_reverse.json")["ordered_edges"][0]]
    for (before, p), (after, q) in (((ahead_a, old), (ahead_b, new)), ((back_b, new), (back_a, old))):
        start, stop = p[before["to"]], q[after["from"]]
        gap = np.hypot(*(stop - start)[:2])
        assert 5 < gap < 7 and abs((stop - start)[2]) / gap < 0.03
        assert abs(turn(p[before["from"]], start) - turn(start, stop)) < 0.5
        assert abs(turn(start, stop) - turn(stop, q[after["to"]])) < 0.5
