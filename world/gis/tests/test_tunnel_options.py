"""隧道、連接道、雙向舊線與急彎選項。來源全部是測試時合成的假資料。"""

import json

import numpy as np
import pytest
import test_network
from test_network import SPAN, NetCase, follow, valley
from test_tiler import E0, N0, TILES, load

from tir_gis import glb, network
from tir_gis.road_source import RoadError
from tir_gis.tiler import TileError
from tir_gis.verify import VerifyError, verify


def hill(e, n):
    """緩坡上一道東西向的山，山頂比路高 40 m，隧道從底下穿過。"""
    return valley(e, n) + 12 * np.exp(-(((n - N0 - 1000) / 55) ** 2)) + 40 * np.exp(-(((n - N0 - 1000) / 60) ** 4))


class HillCase(NetCase):
    def __init__(self, folder, monkeypatch):
        monkeypatch.setattr(test_network, "valley", hill)
        super().__init__(folder)
        self.parts = [(x | {"ROADCLASS2": "9440102", "BRITUNNAME": "假山隧道"} if x.get("BRITUNNAME") else x, p) for x, p in self.parts]


@pytest.fixture
def case(tmp_path, monkeypatch):
    return HillCase(tmp_path, monkeypatch)


def test_tunnel_is_refused_unless_asked(case):
    with pytest.raises(RoadError, match="含隧道"):
        case.build()


def test_tunnel_runs_straight_under_the_hill(case):
    case.recipe["network"]["tunnels"] = True
    release, report = case.build()
    found = report["tunnels"]
    assert found["names"] == ["假山隧道"] and found["cover_max_m"] > 30 and found["holes"] > 0 and "bridges" not in report
    line, way = follow(case, "route.json")
    inside = np.array(["tunnel" in x for x in way])
    n = line[:-1, 1] - N0
    assert inside[(n > SPAN[0] + 5) & (n < SPAN[1] - 5)].all() and not inside[(n < SPAN[0] - 5) | (n > SPAN[1] + 5)].any()
    grade = np.diff(line[:, 2]) / np.hypot(*np.diff(line[:, :2], axis=0).T)
    assert np.abs(grade[inside]).max() < 0.06  # 不跟著山坡爬
    for tile in TILES:
        parts = glb.read((case.out / tile / "0.1.0/tunnel.glb").read_bytes())
        assert {p.material for p in parts} == {"M_Tunnel_Concrete"}
        assert [x["asset"] for x in load(case, tile, "assets.json")["assets"]] == ["tunnel.glb"]
        data = load(case, tile, "manifest.json")
        assert "tunnel.glb 隧道高程、斷面與洞口" in data["estimated"]
        assert data["derivation"]["routes"][0]["tunnels"][0]["name"] == "假山隧道" and data["derivation"]["tunnels"] is True


def test_terrain_blocking_the_tunnel_is_caught(case):
    """少列一個挖空方格，驗證必須發現。"""
    case.recipe["network"]["tunnels"] = True
    release, _ = case.build()
    from tir_gis import package
    for tile in TILES:
        folder = case.out / tile / "0.1.0"
        holes = json.loads((folder / "terrain_holes.json").read_text("utf-8"))
        holes["cells"] = []
        package.write_json(folder / "terrain_holes.json", holes)
        data = json.loads((folder / "manifest.json").read_text("utf-8"))
        for item in data["files"]:
            if item["path"] == "terrain_holes.json":
                item |= {"bytes": (folder / "terrain_holes.json").stat().st_size, "sha256": package.digest(folder / "terrain_holes.json")}
        package.write_json(folder / "manifest.json", data)
    listed = json.loads(release.read_text("utf-8"))
    for item in listed["manifests"]:
        item["sha256"] = package.digest(case.out / item["path"])
    package.write_json(release, listed)
    with pytest.raises(VerifyError, match="隧道內有地形"):
        verify(release)


def test_unnamed_tunnel_can_be_a_surface_road(tmp_path):
    case = NetCase(tmp_path)
    case.parts = [(x | {"ROADCLASS2": "9440102", "BRITUNNAME": ""} if x.get("BRITUNNAME") else x, p) for x, p in case.parts]
    case.recipe["network"] |= {"tunnels": True, "surface_tunnels": ["未命名"]}
    _, report = case.build()
    assert "tunnels" not in report


def test_motorway_connector_must_be_named():
    line = np.array([[0.0, 50.0], [50.0, 50.0]])
    record = {"ROADCLASS1": "HU", "ROADCLASS2": "9421001", "ROADNUM": "國9", "BRITUNNAME": "", "UPD_YYYYMM": "202401"}
    box = (0.0, 0.0, 100.0, 100.0)
    with pytest.raises(RoadError, match="國道"):
        network.read([(record, line)], box)
    assert len(network.read([(record, line)], box, connectors=["國9"]).arcs) == 1
    with pytest.raises(RoadError, match="沒有指定道路"):  # 主線不可借用
        network.read([(record | {"ROADCLASS2": "9410001"}, line)], box, connectors=["國9"])


def test_old_road_inside_an_area_may_run_both_ways():
    places = np.array([[0.0, 0.0], [0.0, 60.0], [0.0, 120.0]])
    source = network.Source(places, {(1, 0): (60.0, None, "202401"), (2, 1): (60.0, None, "202401")})
    traced = [(network.Path("甲", False, places, places, 1.0, [None] * 3), [0, 1, 2])] * 2
    with pytest.raises(RoadError, match="逆向"):
        network.check_direction(source, traced)
    with pytest.raises(RoadError, match="逆向"):
        network.check_direction(source, traced, areas=[[-10, -10, 10, 70]])
    network.check_direction(source, traced, areas=[[-10, -10, 10, 130]])


@pytest.mark.parametrize("change", [{"two_way_areas": [[0, 0, 3000, 10]]}, {"two_way_areas": [[0, 0, 10]]}, {"tunnels": 1}, {"connectors": [""]}])
def test_bad_options_are_rejected(case, change):
    case.recipe["network"] |= change
    with pytest.raises(TileError):
        case.build()


def test_fine_nodes_keep_a_tight_bend_smooth():
    """半徑 14 m、節點間距 0.2 m。座標只取到公釐時，捨入本身就會折出超過 1 度。"""
    a = np.linspace(0, 1.5, 211)
    curve = np.stack([E0 + 14 * np.cos(a), N0 + 14 * np.sin(a)], axis=1)
    turn = []
    for digits in (3, 5):
        path = network.Path("甲", False, curve, curve, 0.1, [None] * len(curve))
        d = np.diff(network.weave([path], 0.2, lambda p, _: p, network.EXACT, digits).points, axis=0)
        turn.append(np.degrees(np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0]))))).max())
    assert turn[1] < 0.9 < 1 < turn[0]


def test_far_inland_gap_does_not_matter():
    from tir_gis import dtm
    values = np.full((12, 12), 3.0)
    values[9, 9] = np.nan
    values[:, 0] = np.nan
    mosaic = dtm.Mosaic(0, 0, values, 0, 0.0)
    assert (mosaic.window(0, 0, 60, 60, 10)[:, 0] == 0).all()
    with pytest.raises(dtm.DtmError, match="陸地內"):
        mosaic.window(0, 0, 200, 200, 10)


def test_sharp_corner_is_rounded_only_where_it_is_sharp():
    """直角與 150 度折返都修到半徑 10 m，80 m 外一點也不動，正反向結果相同。"""
    for turn in (90, 140):
        a = np.radians(turn)
        raw = np.array([[0.0, 0.0], [200.0, 0.0], [200 + 200 * np.cos(a), 200 * np.sin(a)]])
        before = network.smooth(raw, 10, 0.2)
        after = network.round_off(before, 0.2, 10)
        assert 1 / network.bend(after).max() >= 10 > 1 / network.bend(before).max()
        far = np.hypot(*(before - raw[1]).T) > 80
        assert far.any() and np.array_equal(before[far], after[far])
        assert np.abs(network.round_off(before[::-1], 0.2, 10)[::-1] - after).max() < 1e-6
    straight = network.smooth(np.array([[0.0, 0.0], [100.0, 0.0]]), 10, 0.2)
    assert np.array_equal(network.round_off(straight, 0.2, 10), straight)


def test_missing_turn_inside_a_junction_can_be_declared():
    record = {"ROADCLASS1": "1U", "ROADCLASS2": "9420201", "ROADNUM": "台9", "BRITUNNAME": "", "UPD_YYYYMM": "202401"}
    parts = [(record, np.array([[10.0, 90.0], [10.0, 50.0]])), (record, np.array([[25.0, 50.0], [90.0, 50.0]]))]
    box = (0.0, 0.0, 100.0, 100.0)
    link = {"from": [10.2, 50.0], "to": [25.0, 50.0], "reason": "測試用"}
    assert len(network.read(parts, box).arcs) == 2
    source = network.read(parts, box, links=[link])
    assert len(source.arcs) == 3 and len(source.places) == 4
    assert len(network.walk(source, [[10, 90], [90, 50]], 3, "甲")) == 4
    with pytest.raises(RoadError, match="端點"):
        network.read(parts, box, links=[link | {"to": [30.0, 50.0]}])
    with pytest.raises(RoadError, match="40 m"):
        network.read(parts, box, links=[link | {"to": [90.0, 50.0]}])


def test_reverse_direction_may_have_its_own_ends(case):
    case.recipe["network"] |= {"tunnels": True, "reverse_ends": [[E0 + 510, N0 + 2160], [E0 + 460, N0 - 160]]}
    with pytest.raises(TileError, match="reverse_ends"):  # 有岔路時不可用
        case.build()
    case.parts = case.parts[:-1]
    case.recipe["network"]["routes"] = case.recipe["network"]["routes"][:1]
    _, report = case.build()
    assert len(report["routes"]) == 2
