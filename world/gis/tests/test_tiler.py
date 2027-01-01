"""實景切格工具。來源全部是測試時合成的假資料，位置在海上，不含任何真實圖資。"""

import io
import json
import zipfile

import numpy as np
import pytest
import shapefile

from tir_gis import cli, dtm, package, road_source, tiler
from tir_gis.road_source import RoadError
from tir_gis.tiler import TileError
from tir_gis.verify import VerifyError, verify

E0, N0 = 400000, 2700000
TILES = ["tw121_400_2700", "tw121_400_2701"]
PRJ = ('PROJCS["TWD97[2020]_TM2_zone_121",GEOGCS["GCS_TWD97[2020]"],PROJECTION["Transverse_Mercator"],'
       'PARAMETER["false_easting",250000.0],PARAMETER["central_meridian",121.0],PARAMETER["scale_factor",0.9999]]')


def height(e, n):
    return 180 + 12 * np.sin((e - E0) / 260) + 9 * np.cos((n - N0) / 210) + 0.01 * (n - N0)


def curve(n):
    """假道路：E 為 N 的函數，最小半徑約 200 m。"""
    return E0 + 480 + 90 * np.sin((n - N0) / 135)


def write_sheet(folder, sheet, box, *, date="20231002", datum="TWD97[2020]", hole=None):
    e, n = np.meshgrid(np.arange(box[0], box[2] + 1, 20), np.arange(box[1], box[3] + 1, 20))
    points = [(a, b) for a, b in zip(e.ravel(), n.ravel()) if (a, b) != hole]
    head = ["假圖幅", sheet, datum, "TWVD2001", "5000", "20", "20", str(len(points)), "0", "0", "0", "0", "10",
            "LiDAR", "TEST", "1000", "300", "200", "250", date, "測試", "20231101", "測試"]
    (folder / f"{sheet}dem.hdr").write_bytes("\r\n".join(head).encode("big5"))
    (folder / f"{sheet}dem.grd").write_text("".join(f"{a} {b} {height(a, b):.2f}\r\n" for a, b in points), "ascii", newline="")


def pieces():
    """五段假道路，部分反向，相接處各差 1 cm 以內。"""
    marks = np.linspace(N0 - 400, N0 + 2400, 141)
    line = np.stack([curve(marks), marks], axis=1)
    cuts = [0, 20, 55, 90, 120, 140]
    out = [line[a : b + 1].copy() for a, b in zip(cuts, cuts[1:])]
    out[1] = out[1][::-1]
    out[3] = out[3][::-1]
    out[2][0] += 0.008
    return [({}, x) for x in out]


def write_road(path, parts, prj=PRJ):
    fields = ("ROADCLASS1", "ROADCLASS2", "ROADNUM", "BRITUNNAME", "UPD_YYYYMM", "EPSGCode")
    default = dict(zip(fields, ("1U", "9420201", "台9", "", "202211", "EPSG:3826")))
    files = {k: io.BytesIO() for k in ("shp", "shx", "dbf")}
    with shapefile.Writer(**files, shapeType=shapefile.POLYLINE, encoding="utf-8") as out:
        for name in fields:
            out.field(name, "C", 50)
        for change, points in parts:
            out.line([points.tolist()])
            out.record(**(default | change))
    with zipfile.ZipFile(path, "w") as archive:
        for suffix, data in files.items():
            archive.writestr(f"road.{suffix}", data.getvalue())
        archive.writestr("road.prj", prj)


class Case:
    def __init__(self, folder):
        self.folder, self.dtm, self.road = folder, folder / "dtm", folder / "road.zip"
        self.path, self.out = folder / "recipe.json", folder / "out"
        self.dtm.mkdir()
        write_sheet(self.dtm, "00000001", (E0 - 200, N0 - 200, E0 + 1200, N0 + 1000))
        write_sheet(self.dtm, "00000002", (E0 - 200, N0 + 980, E0 + 1200, N0 + 2200))
        write_road(self.road, pieces())
        about = {"url": "https://example.invalid", "license": "測試授權", "attribution": "測試"}
        self.recipe = {
            "release": "fake-road", "version": "0.1.0", "source_year": 2023, "tiles": TILES, "buffer_m": 200,
            "unverified": [{"from_m": 44, "to_m": 148, "reason": "測試用"}],
            "dtm": about | {"title": "假地形", "sheets": ["00000001", "00000002"], "sha256": {}},
            "road": about | {"title": "假道路", "sha256": "", "number": "台9", "heading": "north", "width_m": 7, "speed_mps": 11.0,
                             "spacing_m": 2, "smooth_half_window_m": 10, "max_offset_m": 3, "profile_half_window_m": 50},
        }

    def sign(self):
        self.recipe["dtm"]["sha256"] = {p.name: package.digest(p) for p in self.dtm.iterdir()}
        self.recipe["road"]["sha256"] = package.digest(self.road)

    def build(self, sign=True):
        if sign:
            self.sign()
        self.path.write_text(json.dumps(self.recipe), "utf-8")
        return tiler.build(self.path, self.dtm, self.road, self.out)


@pytest.fixture
def case(tmp_path):
    return Case(tmp_path)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    case = Case(tmp_path_factory.mktemp("made"))
    case.release, case.report = case.build()
    return case


def load(case, tile, name):
    return json.loads((case.out / tile / "0.1.0" / name).read_text("utf-8"))


def contents(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_two_tiles_pass_every_check(made):
    report = made.report
    assert report["tiles"] == TILES
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert report["road_surface_m"] <= 0.02
    assert {r["crossings"] for r in report["routes"].values()} == {1}
    assert verify(made.release) == report
    assert not [p for p in made.out.iterdir() if p.name.startswith(".tiler-")]


def test_border_node_is_shared_and_exact(made):
    south, north = ({x["id"]: x["enh"] for x in load(made, t, "roads.json")["nodes"]} for t in TILES)
    border = [k for k in south if f"-y{N0 + 1000}-" in k]
    assert len(border) == 1 and south[border[0]] == north[border[0]] and south[border[0]][1] == N0 + 1000
    assert south[border[0]][0] == pytest.approx(curve(N0 + 1000), abs=0.5)


def test_route_follows_source_and_heading(made):
    nodes = {x["id"]: x["enh"] for t in TILES for x in load(made, t, "roads.json")["nodes"]}
    enh = np.array([nodes[k] for k in sorted(nodes, key=lambda k: k[-8:])])
    assert (np.diff(enh[:, 1]) > 0).all()
    assert np.abs(enh[:, 0] - curve(enh[:, 1])).max() < 0.6
    # 端點內縮到路肩仍在套件內，里程零點則在套件邊界
    assert N0 + 5 <= enh[0, 1] < N0 + 8 and N0 + 1992 < enh[-1, 1] <= N0 + 1995
    facts = load(made, TILES[0], "manifest.json")["derivation"]
    assert 5 <= facts["start_mileage_m"] < 9
    dense = np.linspace(N0, enh[-1, 1], 20001)
    length = np.hypot(np.diff(curve(dense)), np.diff(dense)).sum()
    assert facts["end_mileage_m"] == pytest.approx(length, abs=2)  # 平滑後彎道略短


def test_opposite_heading_reverses_route(case, made):
    case.recipe["road"]["heading"] = "south"
    case.build()
    first = lambda c: load(c, TILES[1], "route.json")["ordered_edges"][0]
    start = {x["id"]: x for x in load(case, TILES[1], "roads.json")["edges"]}[first(case)]
    nodes = {x["id"]: x["enh"] for x in load(case, TILES[1], "roads.json")["nodes"]}
    assert nodes[start["from"]][1] > N0 + 1990


def test_terrain_away_from_road_matches_source(made):
    grid = tiler.verify.__globals__["_terrain"](made.out / TILES[0] / "0.1.0/terrain.tif", E0, N0 + 1000, 1001)
    e, n = np.meshgrid(np.arange(E0 + 700, E0 + 1001, 20), np.arange(N0, N0 + 1001, 20))
    np.testing.assert_allclose(grid[n - N0, e - E0], np.round(height(e, n), 2), atol=1e-4)


def test_manifest_states_provenance(made):
    for tile in TILES:
        data = load(made, tile, "manifest.json")
        assert data["synthetic"] is False and data["source_year"] == 2023
        assert "不是官方里程" in data["mileage_basis"]
        assert data["unverified"][0]["from_m"] == 44
        assert "roads.width_m" in data["estimated"]
        assert [s["title"] for s in data["sources"]] == ["假地形", "假道路"]
        assert {f["path"] for s in data["sources"] for f in s["files"]} == {*made.recipe["dtm"]["sha256"], "road.zip"}
        assert data["sources"][1]["updated"] == ["202211"]


def test_rebuild_is_identical_and_never_overwrites(case, made):
    case.dtm, case.road = made.dtm, made.road
    case.build()
    before = contents(case.out)
    assert before == contents(made.out)
    with pytest.raises(FileExistsError):
        case.build()
    assert contents(case.out) == before


def test_shared_edge_does_not_depend_on_tile_set(case, made):
    """只切南格時，同樣的來源要得到同樣的共用邊，日後才能接上新區塊。"""
    case.recipe["tiles"] = TILES[:1]
    case.recipe["buffer_m"] = 200
    case.build()
    read = tiler.verify.__globals__["_terrain"]
    one, two = (read(c.out / TILES[0] / "0.1.0/terrain.tif", E0, N0 + 1000, 1001) for c in (case, made))
    assert np.abs(one[-1] - two[-1]).max() <= 0.02


def test_east_west_pair(case):
    line = np.stack([np.linspace(E0 - 400, E0 + 2400, 141), N0 + 450 + 60 * np.sin(np.linspace(0, 12, 141))], axis=1)
    write_road(case.road, [({}, line)])
    for p in case.dtm.iterdir():
        p.unlink()
    write_sheet(case.dtm, "00000003", (E0 - 200, N0 - 200, E0 + 2200, N0 + 1200))
    case.recipe |= {"tiles": ["tw121_400_2700", "tw121_401_2700"]}
    case.recipe["dtm"]["sheets"] = ["00000003"]
    case.recipe["road"]["heading"] = "west"
    _, report = case.build()
    assert {r["crossings"] for r in report["routes"].values()} == {1}


def test_command_line(case, capsys, monkeypatch):
    case.sign()
    case.path.write_text(json.dumps(case.recipe), "utf-8")
    command = ["tir-gis", "tile", str(case.path), "--dtm", str(case.dtm), "--road", str(case.road), str(case.out)]
    monkeypatch.setattr("sys.argv", command)
    monkeypatch.setattr("sys.stdout.reconfigure", lambda **k: None, raising=False)
    monkeypatch.setattr("sys.stderr.reconfigure", lambda **k: None, raising=False)
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["release"] == "fake-road"
    case.recipe["version"] = "0.2.0"
    case.recipe["road"]["number"] = "台11"
    case.path.write_text(json.dumps(case.recipe), "utf-8")
    assert cli.main() == 1
    assert "沒有指定道路" in capsys.readouterr().err


def sheets(case, **values):
    write_sheet(case.dtm, "00000002", (E0 - 200, N0 + 980, E0 + 1200, N0 + 2200), **values)


def roads(change):
    def apply(case):
        parts = pieces()
        change(parts)
        write_road(case.road, parts)
    return apply


def setting(section, **values):
    return lambda case: (case.recipe[section] if section else case.recipe).update(values)


def side_road(parts):
    a = parts[2][1][10]
    parts.append(({}, np.array([a, a + [150, 20]])))


def second_carriageway(parts):
    parts += [(r, x + [15, 0]) for r, x in pieces()]


def sharp(parts):
    """在路線中段放一個 90 度折角。"""
    parts[:] = [({}, np.array([[E0 + 300, N0 - 400], [E0 + 300, N0 + 500], [E0 + 700, N0 + 500], [E0 + 700, N0 + 2400]], float))]


def leaves_and_returns(parts):
    n = np.linspace(N0 - 400, N0 + 2400, 281)
    parts[:] = [({}, np.stack([E0 + 60 - 100 * np.exp(-(((n - N0 - 500) / 150) ** 2)), n], axis=1))]


def both_sheets(case, **values):
    sheets(case, **values)
    write_sheet(case.dtm, "00000001", (E0 - 200, N0 - 200, E0 + 1200, N0 + 1000), **values)


def others(case, names=("00000002",), date="20190101", reason="測試用"):
    case.recipe["dtm"]["other_years"] = [{"sheet": x, "date": date, "reason": reason} for x in names]


REJECTED = {
    "dtm-gap": (lambda c: sheets(c, hole=(E0 + 500, N0 + 1500)), dtm.DtmError, "1 個缺值"),
    "dtm-gap-in-buffer": (lambda c: sheets(c, hole=(E0 - 100, N0 + 1500)), dtm.DtmError, "1 個缺值"),
    "dtm-year": (lambda c: sheets(c, date="20190101"), TileError, "不是 2023 年"),
    "other-year-wrong-date": (lambda c: (sheets(c, date="20190101"), others(c, date="20220701")), TileError, "所列 20220701 不符"),
    "other-year-covers-one-only": (lambda c: (both_sheets(c, date="20190101"), others(c)), TileError, "00000001 原始資料日期 20190101 不是 2023 年"),
    "other-year-unknown-sheet": (lambda c: others(c, names=["00000009"]), TileError, "不在 sheets"),
    "other-year-twice": (lambda c: others(c, names=["00000001", "00000001"]), TileError, "圖號重複"),
    "other-year-same-year": (lambda c: others(c, date="20230101"), TileError, "同年"),
    "other-year-no-reason": (lambda c: others(c, reason=" "), TileError, "空白"),
    "dtm-mixed-datum": (lambda c: sheets(c, datum="TWD97[2010]"), dtm.DtmError, "混用"),
    "dtm-too-small": (setting(None, buffer_m=220), dtm.DtmError, "超出圖幅"),
    "bridge-class": (roads(lambda p: p[2][0].update(ROADCLASS2="9440202")), RoadError, "橋梁或隧道"),
    "bridge-name": (roads(lambda p: p[2][0].update(BRITUNNAME="假橋")), RoadError, "假橋"),
    "expressway": (roads(lambda p: p[2][0].update(ROADCLASS1="HU")), RoadError, "快速公路"),
    "missing-piece": (roads(lambda p: p.pop(2)), RoadError, "中斷"),
    "gap-over-tolerance": (roads(lambda p: p[2][1].__setitem__(0, p[2][1][0] + 0.2)), RoadError, "中斷"),
    "fork": (roads(side_road), RoadError, "分岔"),
    "dual-carriageway": (roads(second_carriageway), RoadError, "中斷或成環"),
    "road-crs": (roads(lambda p: p[1][0].update(EPSGCode="EPSG:3828")), RoadError, "EPSG:3826"),
    "road-prj": (lambda c: write_road(c.road, pieces(), PRJ.replace("121.0", "119.0")), RoadError, "平面基準"),
    "road-not-zip": (lambda c: c.road.write_text("x"), RoadError, "不是 ZIP"),
    "sharp-bend": (roads(sharp), TileError, "偏離原中線"),
    "sharp-bend-allowed-offset": (lambda c: (roads(sharp)(c), c.recipe["road"].update(max_offset_m=50)), VerifyError, "切線差"),
    "leaves-tiles": (roads(leaves_and_returns), TileError, "多次進出"),
    "tiles-apart": (setting(None, tiles=["tw121_400_2700", "tw121_400_2702"]), TileError, "相鄰"),
    "unknown-key": (setting("road", widht_m=7), TileError, "widht_m"),
    "blank-license": (setting("dtm", license=" "), TileError, "空白"),
    "nan-width": (setting("road", width_m=float("nan")), TileError, "有限"),
    "bad-release-name": (setting(None, release="../x"), TileError, "release"),
    "unverified-beyond-route": (setting(None, unverified=[{"from_m": 10, "to_m": 9999, "reason": "x"}]), TileError, "超出路線"),
}


@pytest.mark.parametrize("name", REJECTED)
def test_bad_input_is_rejected_and_leaves_nothing(case, name):
    damage, error, message = REJECTED[name]
    damage(case)
    with pytest.raises(error, match=message):
        case.build()
    assert not case.out.exists() or not list(case.out.iterdir())


def test_declared_other_year_is_accepted_and_recorded(case):
    sheets(case, date="20190101")
    others(case)
    case.build()
    for tile in TILES:
        data = load(case, tile, "manifest.json")
        assert data["source_year"] == 2023 and data["derivation"]["dtm_other_years"] == case.recipe["dtm"]["other_years"]


@pytest.mark.parametrize("name", ["road", "dtm"])
def test_changed_source_is_rejected(case, name):
    case.sign()
    target = case.road if name == "road" else case.dtm / "00000001dem.grd"
    target.write_bytes(target.read_bytes() + b" ")
    with pytest.raises(TileError, match="來源摘要不符"):
        case.build(sign=False)


def test_verify_requires_provenance(case):
    release, _ = case.build()
    path = case.out / TILES[0] / "0.1.0/manifest.json"
    data = json.loads(path.read_text("utf-8"))
    del data["sources"][0]["attribution"]
    package.write_json(path, data)
    top = json.loads(release.read_text("utf-8"))
    top["manifests"][0]["sha256"] = package.digest(path)
    package.write_json(release, top)
    with pytest.raises(VerifyError, match="來源說明"):
        verify(release)


def test_chain_ignores_duplicate_and_zero_length_segments():
    record = {"ROADCLASS1": "1U", "ROADCLASS2": "9420201", "BRITUNNAME": "", "UPD_YYYYMM": "202211"}
    line = np.array([[0, -10], [0, 40], [0, 40], [0, 110]], float)
    path, updated = road_source.chain([(record, line), (record, line[:2])], (-50, 0, 50, 100))
    np.testing.assert_allclose(sorted(path.tolist()), [[0, 0], [0, 40], [0, 100]])
    assert updated == ["202211"]
