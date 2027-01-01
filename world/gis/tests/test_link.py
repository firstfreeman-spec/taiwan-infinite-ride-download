"""舞鶴與北上第一批接成一組：交付檔、接合規則與拒收。不需要真實圖資。"""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from tir_gis import link, package
from tir_gis.verify import VerifyError, verify

GIS = Path(__file__).resolve().parents[1]
TILES = GIS.parent / "tiles"
RECIPE = GIS / "recipes" / "wuhe_north.json"
RELEASE = "wuhe-north-0.1.0.json"
WUHE, FIRST = "tw121_286_2595", "tw121_286_2596"
NEW = {"tw121_286_2594": ("0.2.0", "0.3.0"), WUHE: ("0.2.0", "0.3.0"), FIRST: ("0.1.0", "0.2.0"), "tw121_286_2597": ("0.1.0", "0.2.0")}


def load(path):
    return json.loads(path.read_text("utf-8"))


def test_delivered_release_is_one_continuous_road():
    report = verify(TILES / RELEASE)
    assert report["tiles"] == list(NEW)
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert set(report["routes"]) == {"wuhe-north", "wuhe-north-reverse"}
    assert all(x["crossings"] == 3 and x["length_m"] > 5000 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert report["scenery"]["placed"] == [9077, 10049, 0, 0]


def test_only_roads_and_lists_change():
    """地形、擺放與素材逐位元組沿用，里程相關說明也不變。"""
    allowed = {"manifest.json", "route.json", "route_reverse.json"}
    extra = {WUHE: {"roads.json", "probes.json", "road.glb", "landcover.tif"}, FIRST: {"roads.json"}}
    for tile, (old, new) in NEW.items():
        a, b = TILES / tile / old, TILES / tile / new
        assert {p.name for p in a.iterdir()} == {p.name for p in b.iterdir()}
        changed = {p.name for p in a.iterdir() if p.read_bytes() != (b / p.name).read_bytes()}
        assert changed == allowed | extra.get(tile, set())
        before, after = load(a / "manifest.json"), load(b / "manifest.json")
        assert set(after["base"]["unchanged"]) == {x["path"] for x in before["files"]} - changed
        assert after["unverified"] == before["unverified"] and after["derivation"] == before["derivation"]


@pytest.mark.parametrize("file, sign", [("route.json", 1), ("route_reverse.json", -1)])
def test_no_jump_at_the_old_gap(file, sign):
    nodes, edges = {}, {}
    for tile, (_, version) in NEW.items():
        data = load(TILES / tile / version / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    way = [edges[k] for k in load(TILES / WUHE / "0.3.0" / file)["ordered_edges"]]
    p = np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)])
    p = p[(p[:, 1] > 2595985) & (p[:, 1] < 2596010)]
    step = np.diff(p, axis=0) * sign
    run = np.hypot(*step[:, :2].T)
    assert run.max() < 1.01
    assert np.ptp(np.degrees(np.arctan2(step[:, 0], step[:, 1]))) < 0.5
    assert np.ptp(step[:, 2] / run) < 0.01


def test_landcover_changes_only_beside_the_gap():
    a, b = (link._terrain(TILES / WUHE / v / "landcover.tif") for v in ("0.2.0", "0.3.0"))
    rows, cols = np.nonzero(a != b)
    assert 0 < len(rows) < 120
    assert rows.min() >= 988 and cols.min() >= 560 and cols.max() <= 580
    assert set(np.unique(b[rows, cols])) <= {2, 3}


@pytest.fixture
def tiles(tmp_path):
    """可改動的副本。"""
    for tile, versions in NEW.items():
        for v in versions:
            shutil.copytree(TILES / tile / v, tmp_path / "tiles" / tile / v)
    for name in ("wuhe-0.2.0.json", "north-01-0.1.0.json", RELEASE):
        shutil.copyfile(TILES / name, tmp_path / "tiles" / name)
    return tmp_path / "tiles"


def test_rebuild_is_identical(tmp_path):
    link.build(RECIPE, TILES, tmp_path / "out")
    built = [p for p in (tmp_path / "out").rglob("*") if p.is_file()]
    assert len(built) == 1 + sum(len(list((TILES / t / v).iterdir())) for t, (_, v) in NEW.items())
    for path in built:
        assert path.read_bytes() == (TILES / path.relative_to(tmp_path / "out")).read_bytes()
    with pytest.raises(FileExistsError):
        link.build(RECIPE, TILES, tmp_path / "out")
    assert not list((tmp_path / "out").glob(".link-*"))


@pytest.mark.parametrize("change, message", [
    (lambda r: r.update(max_gap_m=5), "道路相隔 6.59 m"),
    (lambda r: r["parts"].reverse(), "一側共用節點|道路相隔|不在格線上"),
    (lambda r: r["parts"][0].update(sha256="0" * 64), "摘要不符"),
    (lambda r: r["parts"][0].update(tile_version="0.2.0"), "版本不可變"),
    (lambda r: r["parts"][0].update(release="../wuhe"), "release 無效"),
    (lambda r: r["parts"].pop(), "至少兩組"),
    (lambda r: r.update(note="x"), "欄位不符"),
])
def test_bad_recipe_is_refused(tmp_path, change, message):
    recipe = load(RECIPE)
    change(recipe)
    path = tmp_path / "recipe.json"
    package.write_json(path, recipe)
    with pytest.raises(link.LinkError, match=message):
        link.build(path, TILES, tmp_path / "out")
    assert not (tmp_path / "out").exists() or not list((tmp_path / "out").iterdir())


@pytest.mark.parametrize("file, message", [
    ("road.glb", "路面模型沒有接合"), ("landcover.tif", "地表分類不符"), ("roads.json", "引用不存在的邊|斷路"),
])
def test_old_file_in_the_new_tile_is_rejected(tiles, file, message):
    """新版混入任何一個舊檔，缺口就會重新出現，必須拒收。"""
    folder = tiles / WUHE / "0.3.0"
    shutil.copyfile(tiles / WUHE / "0.2.0" / file, folder / file)
    data = load(folder / "manifest.json")
    for item in data["files"]:
        path = folder / item["path"]
        item |= {"bytes": path.stat().st_size, "sha256": package.digest(path)}
    package.write_json(folder / "manifest.json", data)
    top = load(tiles / RELEASE)
    for item in top["manifests"]:
        item["sha256"] = package.digest(tiles / item["path"])
    package.write_json(tiles / RELEASE, top)
    with pytest.raises(VerifyError, match=message):
        verify(tiles / RELEASE)
