"""海面補零、多編號道路、明隧道與略去的隧道。來源全部是測試時合成的假資料。"""

import numpy as np
import pytest
import test_tiler
from test_network import NetCase, valley
from test_tiler import E0, N0, TILES, Case, load, write_road, write_sheet

from tir_gis import dtm, glb, network, road_source
from tir_gis.road_source import RoadError
from tir_gis.tiler import TileError

LAND = np.array([[9.0, 4.0, 2.0, np.nan], [9.0, 5.0, np.nan, np.nan], [9.0, 6.0, 3.0, np.nan]])
BOX = (0, 0, 80, 40)


def mosaic(values):
    return dtm.Mosaic(0, 0, values, 0, 0.0)


def test_sea_is_filled_only_when_asked():
    with pytest.raises(dtm.DtmError, match="超出"):
        mosaic(LAND).window(*BOX)
    out = mosaic(LAND).window(*BOX, 10)
    assert out.shape == (3, 5) and (out[:, 3:] == 0).all() and out[1, 2] == 0 and out[2, 2] == 3
    assert np.array_equal(out[:, :2], LAND[:, :2])


def test_high_shore_and_inland_gaps_are_rejected():
    with pytest.raises(dtm.DtmError, match="不像海岸"):
        mosaic(LAND).window(*BOX, 4)
    hole = np.full((5, 5), 3.0)
    hole[2, 2] = np.nan
    with pytest.raises(dtm.DtmError, match="陸地內"):
        mosaic(hole).window(0, 0, 80, 80, 10)


def test_several_numbers_and_tunnels(tmp_path):
    line = lambda a, b: np.array([[a, 50.0], [b, 50.0]])
    tunnel = {"ROADCLASS2": "9440101"}
    write_road(tmp_path / "r.zip", [({}, line(0, 100)), ({"ROADNUM": "台9戊"}, line(100, 200)), ({"ROADNUM": "台1"}, line(200, 300)),
                                    (tunnel | {"BRITUNNAME": "假明隧道"}, line(300, 400)), (tunnel | {"BRITUNNAME": "假長隧道"}, line(400, 500))])
    box = (0.0, 0.0, 600.0, 100.0)
    assert len(road_source.read_zip(tmp_path / "r.zip", "台9", box)) == 3
    found = road_source.read_zip(tmp_path / "r.zip", "台9+台9戊", box)
    assert len(found) == 4
    with pytest.raises(RoadError, match="含隧道"):
        network.read(found, box, ["假明隧道"])
    source = network.read(found, box, ["假明隧道"], ["假長隧道"])
    assert len(source.arcs) == 3 and {x[1] for x in source.arcs.values()} == {None}


def test_roadless_tile_must_be_declared(tmp_path, monkeypatch):
    monkeypatch.setattr(test_tiler, "height", valley)
    case = NetCase(tmp_path)
    extra = "tw121_399_2700"
    write_sheet(case.dtm, "00000003", (E0 - 1200, N0 - 200, E0 - 200, N0 + 2200))
    case.recipe["dtm"]["sheets"].append("00000003")
    case.recipe["tiles"] = [*case.recipe["tiles"], extra]
    with pytest.raises(TileError, match="沒有道路"):
        case.build()
    case.recipe["network"]["roadless_tiles"] = [extra]
    _, report = case.build()
    assert extra in report["tiles"] and report["seam_height_m"] == 0
    assert load(case, extra, "roads.json") == {"nodes": [], "edges": []}
    assert load(case, extra, "manifest.json")["derivation"]["roadless_tiles"] == [extra]
    case.recipe["network"]["roadless_tiles"] = [case.recipe["tiles"][0]]
    with pytest.raises(TileError, match="roadless_tiles"):
        case.recipe["version"] = "0.2.0"
        case.build()


def test_long_bridge_is_split_into_parts(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    whole, split = NetCase(tmp_path / "a"), NetCase(tmp_path / "b")
    whole.build()
    monkeypatch.setattr(network, "LARGEST", 600)
    split.build()
    for tile in whole.recipe["tiles"]:
        one, many = (glb.read((c.out / tile / "0.1.0/bridge.glb").read_bytes()) for c in (whole, split))
        assert len(one) == 1 and len(many) > 1 and all(len(p.positions) <= 600 for p in many)
        corners = lambda parts: np.concatenate([p.positions[p.indices] for p in parts])
        assert np.array_equal(corners(one), corners(many))


def test_bridge_cut_spares_the_neighbouring_lane():
    """甲車道在 y=40 上橋，乙車道相距 8 m、到 y=52 才上橋。"""
    y = np.arange(0, 101, 1.0)
    points = np.concatenate([np.stack([np.full(101, x), y], axis=1) for x in (30.0, 38.0)])
    links = {(k + i, k + i + 1): {"strand": s, "way": (k + i, k + i + 1), "bridge": "假橋" if i >= start else None}
             for s, (k, start) in enumerate(((0, 40), (101, 52))) for i in range(100)}
    net, z = network.Net(points, links), np.full(202, 10.0)
    natural = np.full((101, 70), 10.0)
    cut, kept = (network.grade(natural, 0, 0, net, z, 7.0, 1.5, 1.0, keep) for keep in (False, True))
    lane = np.s_[44:51, 35:42]  # 乙車道仍在陸上
    assert cut[lane].min() < 9 and np.allclose(kept[lane], 10)
    assert np.allclose(kept[70:90, 28:41], 8.8)  # 兩車道都在橋上之處照常壓低


def test_deck_meets_the_neighbouring_lane_height():
    """兩側地面差 1 m 時，甲橋面與仍在陸上的乙車道仍須等高。"""
    y = np.arange(0, 101, 1.0)
    points = np.concatenate([np.stack([np.full(101, x), y], axis=1) for x in (30.0, 38.0)])
    paths = [network.Path(str(k), False, p, p, 1.0, ["假橋" if 40 < i < 70 + 12 * k and i >= 40 + 12 * k else None for i in range(101)], list(range(101 * k, 101 * k + 101)), y) for k, p in enumerate((points[:101], points[101:]))]
    links = {(101 * k + i, 101 * k + i + 1): {"strand": k, "way": (101 * k + i, 101 * k + i + 1), "bridge": path.bridge[i]} for k, path in enumerate(paths) for i in range(100)}
    natural = np.tile(np.where(np.arange(70) < 34, 9.0, 10.0), (101, 1))
    loose, tied = (network.heights(paths, network.Net(points, links), natural, 0, 0, 50, 10, 5.0, keep_lanes=keep) for keep in (False, True))
    beside = np.arange(42, 51)  # 甲在橋上、乙在陸上
    assert np.abs(tied[beside] - tied[101 + beside]).max() < 0.005 < np.abs(loose[beside] - loose[101 + beside]).max()


def test_lane_end_does_not_bend_the_neighbouring_lane():
    """兩車道只隔 5 m 且有縱坡，甲在 y=40 上橋。乙車道路面仍須等於自己的高度。"""
    y = np.arange(0, 101, 1.0)
    points = np.concatenate([np.stack([np.full(101, x), y], axis=1) for x in (30.0, 35.0)])
    links = {(k + i, k + i + 1): {"strand": s, "way": (k + i, k + i + 1), "bridge": "假橋" if i >= start else None}
             for s, (k, start) in enumerate(((0, 40), (101, 60))) for i in range(100)}
    z = np.tile(10 + 0.03 * y, 2)
    loose, kept = (network.grade(np.full((101, 70), 10.0), 0, 0, network.Net(points, links), z, 7.0, 1.5, 1.0, keep) for keep in (False, True))
    wanted = 10 + 0.03 * np.arange(41, 55)[:, None]
    assert np.abs(kept[41:55, 32:40] - wanted).max() < 0.002 < np.abs(loose[41:55, 32:40] - wanted).max()


def test_other_datum_must_be_declared_sheet_by_sheet(tmp_path):
    case = Case(tmp_path)
    write_sheet(case.dtm, "00000002", (E0 - 200, N0 + 980, E0 + 1200, N0 + 2200), datum="TWD97[2010]")
    with pytest.raises(TileError, match="平面基準混用"):
        case.build()
    case.recipe["dtm"]["other_datums"] = [{"sheet": "00000002", "datum": "TWD97[2020]", "reason": "測試用"}]
    with pytest.raises(TileError, match="檔頭不符"):
        case.build()
    case.recipe["dtm"]["other_datums"][0]["datum"] = "TWD97[2010]"
    case.build()
    assert load(case, TILES[0], "manifest.json")["derivation"]["dtm_other_datums"] == case.recipe["dtm"]["other_datums"]


def test_short_two_way_link_must_be_declared():
    places = np.array([[0.0, 0.0], [0.0, 20.0], [0.0, 60.0]])
    source = network.Source(places, {(1, 0): (20.0, None, "202401"), (1, 2): (40.0, None, "202401")})
    path = lambda k: network.Path("甲", False, places[k], places[k], 1.0, [None] * len(k))
    traced = [(path([0, 1, 2]), [0, 1, 2])]
    with pytest.raises(RoadError, match="逆向"):
        network.check_direction(source, traced)
    network.check_direction(source, traced, [[0.0, 0.0]])
    with pytest.raises(RoadError, match="30 m"):
        network.check_direction(source, [(path([2, 1]), [2, 1])], [[0.0, 60.0]])


def test_ground_follows_the_slope_at_a_bridge_end():
    """半徑 40 m、坡度 8% 的彎道在中途上橋。橋頭前的路面格點須跟著坡走。"""
    a = np.linspace(0, 1.5, 121)
    points = np.stack([20 + 40 * np.cos(a), 5 + 40 * np.sin(a)], axis=1)
    links = {(i, i + 1): {"strand": 0, "way": (i, i + 1), "bridge": "假橋" if i >= 60 else None} for i in range(120)}
    z = 10 + 0.08 * 40 * a
    net, spots = network.Net(points, links), []
    for n in range(70):
        for e in range(80):
            r, turn = np.hypot(e - 20, n - 5), np.arctan2(n - 5, e - 20)
            if abs(r - 40) < 4.5 and 0 < 40 * (turn - a[60]) < 1:
                spots.append((n, e, 10 + 0.08 * 40 * turn))
    rows, cols, wanted = (np.array(x) for x in zip(*spots))
    wrong = [np.abs(network.grade(np.full((70, 80), 14.0), 0, 0, net, z, 7.0, 1.5, 1.0, True, k)[rows.astype(int), cols.astype(int)] - wanted).max() for k in (False, True)]
    assert wrong[1] < 0.01 < wrong[0]


def test_single_missing_cell_can_be_filled_by_name():
    values = np.arange(25, dtype=float).reshape(5, 5)
    values[2, 2] = np.nan
    assert mosaic(values).patched([[40, 40]]).window(0, 0, 80, 80)[2, 2] == 12
    assert np.isnan(values[2, 2])
    for spot in ([20, 20], [0, 0], [41, 40]):
        with pytest.raises(dtm.DtmError):
            mosaic(values).patched([spot])
    values[2, 3] = np.nan
    with pytest.raises(dtm.DtmError, match="單格"):
        mosaic(values).patched([[40, 40]])
