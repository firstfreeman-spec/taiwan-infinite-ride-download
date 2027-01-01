"""北上第四批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "north_04.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
OLD = TILES / "tw121_288_2601" / "0.2.0"
FIRST = TILES / "tw121_288_2602" / "0.1.0"


def load(path):
    return json.loads(path.read_text("utf-8"))


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "north-04-0.1.0.json")
    assert report["tiles"] == RECIPE["tiles"]
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 2 and x["max_tangent_deg"] < 0.5 and x["length_m"] > 3020 for x in report["routes"].values())
    shortest = min(x["length_m"] for x in report["routes"].values())
    assert all(0 <= x["from_m"] < x["to_m"] for x in RECIPE["unverified"]) and max(x["to_m"] for x in RECIPE["unverified"]) <= shortest + 5
    for tile in RECIPE["tiles"]:
        data = load(TILES / tile / RECIPE["version"] / "manifest.json")
        assert data["synthetic"] is False and data["source_year"] == 2023 and data["unverified"] == RECIPE["unverified"]
        assert data["derivation"]["left_out"] == []


def test_other_terrain_year_is_declared_on_every_tile():
    """2022 年的圖幅要逐幅寫明，並提醒未核對。"""
    listed = RECIPE["dtm"]["other_years"]
    assert [x["sheet"] for x in listed] == ["96202075", "96202076", "96202085", "96202086"] and {x["date"] for x in listed} == {"20220701"}
    assert any("2022" in x["reason"] for x in RECIPE["unverified"])
    for tile in RECIPE["tiles"]:
        assert load(TILES / tile / RECIPE["version"] / "manifest.json")["derivation"]["dtm_other_years"] == listed


def test_bridge_stands_clear_of_the_ground():
    report = verify(TILES / "north-04-0.1.0.json")["bridges"]
    assert report["names"] == ["瑞興橋"] and report["deck_error_m"] < 0.02
    assert 5 < report["above_ground_m"][1] < 7
    for route in load(FIRST / "manifest.json")["derivation"]["routes"]:
        assert abs(route["grade_percent"]["value"]) < 5
        assert [x["name"] for x in route["bridges"]] == ["瑞興橋"]
        assert all(50 < x["to_m"] - x["from_m"] < 60 for x in route["bridges"])


def test_terrain_meets_the_third_batch_exactly():
    """共用邊與兩側各 1 m 的高程，新舊區塊逐點相同。"""
    assert package.digest(OLD / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    old = _terrain(OLD / "terrain_ring.tif", 287999, 2602001, 1003)
    new = _terrain(FIRST / "terrain_ring.tif", 287999, 2603001, 1003)
    assert np.array_equal(old[-3:], new[:3])


def test_both_carriageways_point_at_the_third_batch():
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
        assert 4 < gap < 6 and abs((stop - start)[2]) / gap < 0.03
        assert abs(turn(p[before["from"]], start) - turn(start, stop)) < 0.5
        assert abs(turn(start, stop) - turn(stop, q[after["to"]])) < 0.5
