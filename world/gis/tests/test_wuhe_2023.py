"""2023 年修正版：紅葉溪橋以南的未分隔舊路、較矮的舞鶴行道樹，以及一次接合多組。不需要真實圖資。"""

import json
import math
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial import cKDTree
from test_network import NetCase, follow
from test_scene import vertices
from test_tiler import E0, N0

from tir_gis import link, package, scene
from tir_gis.network import RoadError
from tir_gis.tiler import TileError
from tir_gis.verify import _terrain, verify

GIS = Path(__file__).resolve().parents[1]
TILES = GIS.parent / "tiles"
RECIPES = GIS / "recipes"
PARTS = ("wuhe-0.7.0.json", "north-01-0.7.0.json", "north-02-0.1.0.json", "north-03-0.1.0.json", "north-04-0.1.0.json")
RELEASE = "wuhe-ruibei-0.2.0.json"
WUHE = ("tw121_286_2594", "tw121_286_2595")


def load(path):
    return json.loads(path.read_text("utf-8"))


def versions(name):
    return {x["path"].split("/")[0]: x["path"].split("/")[1] for x in load(TILES / name)["manifests"]}


def lane(tiles, file):
    nodes, edges = {}, {}
    for folder in tiles:
        data = load(folder / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    way = [edges[k] for k in load(tiles[0] / file)["ordered_edges"] if k in edges]
    return np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)])


# 未分隔舊路


@pytest.fixture(scope="module")
def road():
    folder = [TILES / "tw121_286_2596" / "0.7.0"]
    return [lane(folder, x) for x in ("route.json", "route_reverse.json")]


def test_old_road_is_one_carriageway_and_opens_before_the_bridge(road):
    ahead, back = ({tuple(p) for p in x} for x in road)
    south = {p for p in ahead if p[1] < 2596835}
    assert len(south) > 3000 and south == {p for p in back if p[1] < 2596835}
    far, _ = cKDTree(road[1][:, :2]).query(road[0][road[0][:, 1] > 2596925][:, :2])
    assert far.min() > 9  # 橋上仍為兩座橋面


def test_old_road_runs_midway_between_the_later_carriageways(road):
    folder = [TILES / "tw121_286_2596" / "0.1.0"]
    old = [lane(folder, x) for x in ("route.json", "route_reverse.json")]
    part = road[0][(road[0][:, 1] > 2596480) & (road[0][:, 1] < 2596830) & (road[0][:, 0] < 286500)]
    a, b = (cKDTree(x[:, :2]).query(part[:, :2])[0] for x in old)
    assert np.abs(a - b).max() < 0.5 and 2.5 < a.min() and a.max() < 6.5


def test_old_road_stays_smooth(road):
    for line in road:
        part = line[line[:, 1] > 2596400]
        run = np.hypot(*np.diff(part[:, :2], axis=0).T)
        assert np.abs(np.diff(part[:, 2]) / run).max() < 0.09
        s = np.r_[0, run.cumsum()]
        at = np.arange(0, s[-1], 5)
        way = np.diff(np.stack([np.interp(at, s, part[:, k]) for k in (0, 1)], axis=1), axis=0)
        assert 5 / np.abs(np.diff(np.unwrap(np.arctan2(way[:, 1], way[:, 0])))).max() > 35


def test_terrain_meets_both_neighbours_exactly():
    read = lambda tile, version: _terrain(TILES / tile / version / "terrain_ring.tif", *(int(v) * 1000 + d for v, d in zip(tile.split("_")[1:], (-1, 1001))), 1003)
    south, first = read("tw121_286_2595", "0.7.0"), read("tw121_286_2596", "0.7.0")
    second, east = read("tw121_286_2597", "0.7.0"), read("tw121_287_2597", "0.8.0")
    assert np.array_equal(south[-3:], first[:3]) and np.array_equal(first[-3:], second[:3]) and np.array_equal(second[:, -3:], east[:, :3])


def test_guess_is_written_down():
    data = load(TILES / "tw121_286_2596" / "0.8.0" / "manifest.json")
    assert data["derivation"]["undivided"] == load(RECIPES / "north_01_2023.json")["network"]["undivided"]
    assert any("推定 2023 年仍為未分隔舊路" in x["reason"] for x in data["unverified"])


PLAN = {"from": [E0 + 520, N0 + 450], "to": [E0 + 510, N0 + 740], "taper_m": 110, "reason": "測試"}


def fake(folder, plan):
    case = NetCase(folder)
    case.recipe["network"]["routes"] = case.recipe["network"]["routes"][:1]
    case.recipe["network"]["undivided"] = [plan]
    return case


def test_synthetic_divided_road_can_be_reunited(tmp_path):
    case = fake(tmp_path, PLAN)
    case.release, case.report = case.build()
    a, b = ({tuple(p) for p in follow(case, x)[0]} for x in ("route.json", "route_reverse.json"))
    pick = lambda line, low, high: {p for p in line if low < p[1] - N0 < high}
    assert pick(a, 300, 735) == pick(b, 300, 735) and not pick(a, 850, 1600) & pick(b, 850, 1600)
    assert case.report["bridges"]["deck_error_m"] < 0.001


@pytest.mark.parametrize("change, error", [
    ({"to": [E0 + 480, N0 + 1000]}, RoadError), ({"from": [E0 + 900, N0 + 560]}, RoadError), ({"taper_m": 5}, TileError)])
def test_bad_undivided_range_is_rejected(tmp_path, change, error):
    with pytest.raises(error):
        fake(tmp_path, PLAN | change).build()


# 行道樹


def placed(version):
    return [x | {"tile": t} for t in WUHE for x in load(TILES / t / version / "instances.json")]


def test_only_street_trees_change_and_none_moves():
    old, new = placed("0.2.0"), placed("0.7.0")
    tree = lambda x: x.get("group", "").startswith("tree")
    assert [x for x in old if not tree(x)] == [x for x in new if not tree(x)]
    keep = ("asset", "enh", "yaw_deg", "group")
    assert [[x[k] for k in keep] for x in old if tree(x)] == [[x[k] for k in keep] for x in new if tree(x)]
    for tile in WUHE:
        for file in (*scene.KEEP, "road.glb", "landcover.tif"):
            assert package.digest(TILES / tile / "0.2.0" / file) == package.digest(TILES / tile / "0.7.0" / file)


def test_street_trees_match_the_roster_and_clear_the_lanes():
    nodes = np.array([x["enh"] for t in WUHE for x in load(TILES / t / "0.7.0" / "roads.json")["nodes"]])
    near, shapes, tall = cKDTree(nodes[:, :2]), {}, []
    for x in placed("0.7.0"):
        if not x.get("group", "").startswith("tree"):
            continue
        v = shapes.setdefault(x["asset"], vertices(TILES / x["tile"] / "0.7.0" / x["asset"]) if x["asset"] not in shapes else None) * x["scale"]
        tall.append(v[:, 2].max())
        a, (e, n, h) = math.radians(x["yaw_deg"]), x["enh"]
        far, k = near.query(np.column_stack([e + v[:, 0] * math.cos(a) + v[:, 1] * math.sin(a), n - v[:, 0] * math.sin(a) + v[:, 1] * math.cos(a)]))
        assert not ((far < 3.5) & (h + v[:, 2] - nodes[k, 2] < 4.6)).any(), x
    tall = np.array(tall)
    assert len(tall) == 289 and 5 < tall.min() and tall.max() < 11.2 and ((tall >= 8) & (tall <= 11)).mean() > 0.8


def test_layout_override_is_limited(tmp_path):
    (tmp_path / "wuhe_scene.json").write_bytes((RECIPES / "wuhe_scene.json").read_bytes())
    path = tmp_path / "new.json"
    path.write_text(json.dumps({"extends": "wuhe_scene.json", "version": "0.7.0", "houses": []}), "utf-8")
    with pytest.raises(scene.SceneError, match="extends"):
        scene.read_layout(path)
    path.write_text(json.dumps({"extends": "wuhe_scene.json", "version": "0.7.0", "trees": {"mix": [["mahogany_a", 0.5, 0.7, 0.8]]}}), "utf-8")
    with pytest.raises(scene.SceneError, match="mix"):
        scene.build(path, TILES, tmp_path / "out")


# 接合


def test_delivered_release_is_one_continuous_road():
    report = verify(TILES / RELEASE)
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0 and len(report["tiles"]) == 13
    assert set(report["routes"]) == {"wuhe-ruibei", "wuhe-ruibei-reverse"}
    assert all(x["crossings"] == 12 and x["length_m"] > 12510 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert sorted(report["bridges"]["names"]) == sorted(["紅葉溪橋", "舞鶴陸橋", "虎頭溪橋", "未命名橋", "瑞興橋"])


def test_every_tile_names_its_own_source():
    new = versions(RELEASE)
    assert set(new.values()) == {"0.8.0"}
    for name in PARTS:
        for tile, version in versions(name).items():
            old, now = TILES / tile / version, TILES / tile / "0.8.0"
            data = load(now / "manifest.json")
            assert f"{data['base']['release']}-{data['base']['version']}.json" == name
            same = sorted(p.name for p in old.iterdir() if p.name != "manifest.json" and p.read_bytes() == (now / p.name).read_bytes())
            assert data["base"]["unchanged"] == same and {"terrain.tif", "terrain_ring.tif", "instances.json"} <= set(same)
            assert data["mileage_basis"].count(link.NOTE) == 1 and data["unverified"] == load(old / "manifest.json")["unverified"]
            assert all(x["version"] == "0.8.0" for x in data["neighbors"])


def test_same_tile_twice_is_rejected(tmp_path):
    data = load(RECIPES / "wuhe_ruibei_2023.json")
    data["parts"][2] = data["parts"][1]
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(link.LinkError, match="相同的格"):
        link.build(path, TILES, tmp_path / "out")


def test_rebuild_is_identical(tmp_path):
    link.build(RECIPES / "wuhe_ruibei_2023.json", TILES, tmp_path / "out")
    built = [p for p in (tmp_path / "out").rglob("*") if p.is_file()]
    assert len(built) == 1 + sum(len(list((TILES / t / "0.8.0").iterdir())) for t in versions(RELEASE))
    assert all(p.read_bytes() == (TILES / p.relative_to(tmp_path / "out")).read_bytes() for p in built)
