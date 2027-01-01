"""北上第一批設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "north_01.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"
OLD = TILES / "tw121_286_2595" / "0.2.0"
FIRST = TILES / "tw121_286_2596" / "0.1.0"


def load(path):
    return json.loads(path.read_text("utf-8"))


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "north-01-0.1.0.json")
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 1 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert report["bridges"]["names"] == ["紅葉溪橋", "舞鶴陸橋"]
    for tile in RECIPE["tiles"]:
        folder = TILES / tile / RECIPE["version"]
        data = load(folder / "manifest.json")
        assert data["synthetic"] is False and data["source_year"] == 2023 and data["unverified"] == RECIPE["unverified"]
        assert data["derivation"]["added_bridge_spans"] == RECIPE["network"]["spans"]
        assert [x["asset"] for x in load(folder / "instances.json")] == ["bridge.glb"]


def test_terrain_meets_wuhe_exactly():
    """直接比對檔案：共用邊與兩側各 1 m 的高程，新舊區塊逐點相同。"""
    assert package.digest(OLD / "manifest.json") == RECIPE["network"]["joins"][0]["sha256"]
    old = _terrain(OLD / "terrain_ring.tif", 285999, 2596001, 1003)
    new = _terrain(FIRST / "terrain_ring.tif", 285999, 2597001, 1003)
    assert np.array_equal(old[-3:], new[:3])


def test_road_meets_wuhe():
    old, new = (np.array([x["enh"] for x in load(f / "roads.json")["nodes"]]) for f in (OLD, FIRST))
    a, b = old[old[:, 1].argsort()][-2:], new[new[:, 1].argsort()][:2]
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    grade = lambda p, q: (q - p)[2] / np.hypot(*(q - p)[:2])
    assert b[0, 1] == 2596000 and np.hypot(*(b[0] - a[1])[:2]) < 7
    assert abs(turn(*a) - turn(a[1], b[0])) < 0.3 and abs(turn(a[1], b[0]) - turn(*b)) < 0.3
    assert abs(grade(*a) - grade(a[1], b[0])) < 0.005 and abs(grade(a[1], b[0]) - grade(*b)) < 0.005


def test_no_false_steep_drop_at_the_overpass():
    """來源漏標橋段時，陸橋南端會出現超過 10% 的假陡坡。"""
    nodes, edges = {}, {}
    for tile in RECIPE["tiles"]:
        data = load(TILES / tile / "0.1.0" / "roads.json")
        nodes |= {x["id"]: np.array(x["enh"]) for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    for file in ("route.json", "route_reverse.json"):
        for key in load(FIRST / file)["ordered_edges"]:
            a, b = (nodes[edges[key][k]] for k in ("from", "to"))
            if 2597290 < a[1] < 2597700 and np.hypot(*(b - a)[:2]) > 0.2:
                assert abs((b - a)[2]) / np.hypot(*(b - a)[:2]) < 0.05
