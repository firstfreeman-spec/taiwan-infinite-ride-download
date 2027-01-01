"""北上第二批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "north_02.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
OLD = TILES / "tw121_286_2597" / "0.2.0"
FIRST = TILES / "tw121_287_2597" / "0.1.0"


def load(path):
    return json.loads(path.read_text("utf-8"))


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "north-02-0.1.0.json")
    assert report["tiles"] == RECIPE["tiles"] and "bridges" not in report
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 2 and x["max_tangent_deg"] < 0.5 and x["length_m"] > 2280 for x in report["routes"].values())
    for tile in RECIPE["tiles"]:
        folder = TILES / tile / RECIPE["version"]
        data = load(folder / "manifest.json")
        assert data["synthetic"] is False and data["source_year"] == 2023 and data["unverified"] == RECIPE["unverified"]
        assert len(data["derivation"]["left_out"]) == 4  # 迴轉道與匝道如實列出
        assert load(folder / "instances.json") == []


def test_terrain_meets_the_first_batch_exactly():
    """共用邊與兩側各 1 m 的高程，新舊區塊逐點相同。"""
    assert package.digest(OLD / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    old = _terrain(OLD / "terrain_ring.tif", 285999, 2598001, 1003)
    new = _terrain(FIRST / "terrain_ring.tif", 286999, 2598001, 1003)
    assert np.array_equal(old[:, -3:], new[:, :3])


def test_both_carriageways_point_at_the_first_batch():
    """缺口兩側的方向與坡度一致，日後補上直線即可。"""
    tail = load(TILES / "tw121_286_2597/0.2.0/roads.json")
    old = {x["id"]: np.array(x["enh"]) for x in tail["nodes"]}
    new = {x["id"]: np.array(x["enh"]) for x in load(FIRST / "roads.json")["nodes"]}
    a_edges, b_edges = ({x["id"]: x for x in load(f / "roads.json")["edges"]} for f in (OLD, FIRST))
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    ahead_a = a_edges[load(TILES / "tw121_286_2597/0.1.0/route.json")["ordered_edges"][-1]]
    ahead_b = b_edges[load(FIRST / "route.json")["ordered_edges"][0]]
    back_b = b_edges[load(FIRST / "route_reverse.json")["ordered_edges"][-1]]
    back_a = a_edges[load(TILES / "tw121_286_2597/0.1.0/route_reverse.json")["ordered_edges"][0]]
    for (before, p), (after, q) in (((ahead_a, old), (ahead_b, new)), ((back_b, new), (back_a, old))):
        start, stop = p[before["to"]], q[after["from"]]
        gap = np.hypot(*(stop - start)[:2])
        assert 10 < gap < 11 and abs((stop - start)[2]) / gap < 0.02
        assert abs(turn(p[before["from"]], start) - turn(start, stop)) < 0.5
        assert abs(turn(start, stop) - turn(stop, q[after["to"]])) < 0.5
