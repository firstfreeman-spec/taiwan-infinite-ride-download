"""樣本 A 0.2.0：路面、地表分類與植栽。"""

import json
import os
import shutil

import numpy as np
import pytest
import rasterio
from test_sample_a import COMMITTED, contents, edit

from tir_gis import glb, package, sample_a, scenery
from tir_gis.verify import VerifyError, verify

VERSION = "0.2.0"
WEST, EAST = f"tw121_250_2650/{VERSION}", f"tw121_251_2650/{VERSION}"
RELEASE = f"sample-a-{VERSION}.json"
SAME = ("terrain.tif", "terrain_ring.tif", "roads.json", "route.json", "route_reverse.json", "probes.json", "axis_marker.glb")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return sample_a.build(tmp_path_factory.mktemp("b"), VERSION)


@pytest.fixture
def copy(built, tmp_path):
    """植物檔用硬連結，只有會被改動的檔案才真的複製。"""
    def place(source, target):
        if "_lod" in os.path.basename(source):
            os.link(source, target)
        else:
            shutil.copyfile(source, target)

    shutil.copytree(built.parent, tmp_path / "t", copy_function=place)
    return tmp_path / "t"


def sign(root):
    data = json.loads((root / RELEASE).read_text("utf-8"))
    for item in data["manifests"]:
        path = root / item["path"]
        manifest = json.loads(path.read_text("utf-8"))
        for file in manifest["files"]:
            target = path.parent / file["path"]
            file["bytes"], file["sha256"] = target.stat().st_size, package.digest(target)
        package.write_json(path, manifest)
        item["sha256"] = package.digest(path)
    package.write_json(root / RELEASE, data)
    return root / RELEASE


def instances(root, tile):
    return json.loads((root / tile / "instances.json").read_text("utf-8"))


def test_report(built):
    report = verify(built)["scenery"]
    low, high = report["above_ground_m"]
    assert 0 < low < high <= 0.03
    assert min(report["placed"]) > 1000


def test_terrain_and_route_are_unchanged(built):
    for tile in (WEST, EAST):
        for name in SAME:
            old = COMMITTED / tile.replace(VERSION, "0.1.0") / name
            assert (built.parent / tile / name).read_bytes() == old.read_bytes(), name


def test_rebuild_and_committed_package_are_identical(built, tmp_path):
    sample_a.build(tmp_path, VERSION)
    expected = contents(built.parent)
    assert contents(tmp_path) == expected
    assert {k: x for k, x in contents(COMMITTED).items() if k in expected} == expected


def test_unknown_version_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="沒有版本"):
        sample_a.build(tmp_path, "9.9.9")
    assert not list(tmp_path.iterdir())


def test_plants_stand_on_their_own_landcover(built):
    """植栽分類由另一條計算路徑產生，兩者必須落在同一塊園區。"""
    for tile in (WEST, EAST):
        with rasterio.open(built.parent / tile / "landcover.tif") as source:
            cover = source.read(1)[::-1]
        west = json.loads((built.parent / tile / "manifest.json").read_text("utf-8"))["origin_enh"][0]
        for item in instances(built.parent, tile):
            kind = {"tea": scenery.TEA, "are": scenery.ARECA}.get(item["asset"][:3])
            if kind:
                e, n = item["enh"][:2]
                assert cover[round(n - 2650000), round(e - west)] == kind, item


def test_tea_rows_join_end_to_end(built):
    """茶行每段 2 m 且同向相接，也橫跨兩格。"""
    rows = [x for t in (WEST, EAST) for x in instances(built.parent, t) if x["asset"] == "tea_row_lod0.glb"]
    enh, yaw = np.array([x["enh"] for x in rows]), np.radians([x["yaw_deg"] for x in rows])
    ahead = enh[:, :2] + np.stack([np.sin(yaw), np.cos(yaw)], axis=1)
    behind = enh[:, :2] - np.stack([np.sin(yaw), np.cos(yaw)], axis=1)
    gap = np.sqrt(((ahead[:, None] - behind[None]) ** 2).sum(axis=2)).min(axis=1)
    ends = sum(x["asset"] == "tea_bush_lod0.glb" for t in (WEST, EAST) for x in instances(built.parent, t)) // 2
    assert (gap > 0.05).sum() == ends
    assert {250, 251} == {int(e // 1000) for e in enh[np.abs(enh[:, 0] - 251000) < 3, 0]}


def test_centre_line_is_four_metres_with_six_metre_gaps(built):
    """跨格合併後，黃線長度約占全長四成，且每段不超過 4 m。"""
    marks = []
    for tile in (WEST, EAST):
        part = next(p for p in glb.read((built.parent / tile / "road.glb").read_bytes()) if p.material == "M_Road_Yellow")
        faces = part.uv[part.indices.reshape(-1, 6), 1]
        marks += [(a, b) for a, b in zip(faces.min(axis=1), faces.max(axis=1))]
    marks = np.array(sorted(marks))
    # 離節點 1 cm 內的斷點會併入節點
    assert ((marks[:, 0] + 0.011) % 10 < 4.011).all() and ((marks[:, 1] - 0.011) % 10 < 4.011).all()
    assert (marks[:, 1] - marks[:, 0]).sum() == pytest.approx(201 * 4 + 3.807, abs=4.1)


def shift_road(root, metres, tile=WEST):
    path = root / tile / "road.glb"
    parts = [glb.Part(p.material, p.colour, p.positions + np.array([0, metres, 0], "<f4"), p.normals, p.uv, p.indices) for p in glb.read(path.read_bytes())]
    path.write_bytes(glb.pack("road", parts))


def flip_road(root):
    path = root / WEST / "road.glb"
    parts = [glb.Part(p.material, p.colour, p.positions, p.normals, p.uv, p.indices.reshape(-1, 3)[:, ::-1].ravel()) for p in glb.read(path.read_bytes())]
    path.write_bytes(glb.pack("road", parts))


def paint(root, tile, where, value):
    with rasterio.open(root / tile / "landcover.tif", "r+") as out:
        data = out.read(1)
        data[where] = value
        out.write(data, 1)


def plant(root, **values):
    edit(root / WEST / "instances.json", lambda d: d[-1].update(values))


def plant_on_road(root):
    node = json.loads((root / WEST / "roads.json").read_text("utf-8"))["nodes"][100]
    plant(root, enh=node["enh"])


def drop_assets(root):
    edit(root / WEST / "manifest.json", lambda d: d.update(files=[x for x in d["files"] if x["path"] != "assets.json"]))
    (root / WEST / "assets.json").unlink()


CASES = {
    "road-below-ground": (lambda r: shift_road(r, -0.03), "低於地形"),
    "road-floating": (lambda r: shift_road(r, 0.05), "高於地形"),
    "road-seam-step": (lambda r: shift_road(r, 0.005), "沒有接合"),
    "road-upside-down": (flip_road, "面向"),
    "unknown-landcover": (lambda r: paint(r, WEST, (5, 5), 9), "分類未定義"),
    "landcover-seam": (lambda r: paint(r, WEST, (5, 1000), 4), "分類不一致"),
    "landcover-road": (lambda r: paint(r, WEST, slice(None), 1), "沒有路面"),
    "plant-on-road": (plant_on_road, "侵入道路"),
    "plant-floating": (lambda r: edit(r / WEST / "instances.json", lambda d: d[-1]["enh"].__setitem__(2, d[-1]["enh"][2] + 0.1)), "未貼地"),
    "plant-twice": (lambda r: edit(r / WEST / "instances.json", lambda d: d.append(d[-1])), "重複擺放"),
    "road-moved": (lambda r: edit(r / WEST / "instances.json", lambda d: next(x for x in d if x["asset"] == "road.glb").update(yaw_deg=90)), "整格素材"),
    "undescribed-asset": (lambda r: edit(r / WEST / "assets.json", lambda d: d["assets"].pop()), "沒有說明"),
    "missing-lod": (lambda r: edit(r / WEST / "assets.json", lambda d: d["assets"][-1]["lods"].append("x.glb")), "LOD 未列入"),
    "one-tile-undressed": (drop_assets, "部分區塊"),
}


@pytest.mark.parametrize("case", CASES)
def test_damaged_scenery_is_rejected(copy, case):
    damage, message = CASES[case]
    damage(copy)
    with pytest.raises(VerifyError, match=message):
        verify(sign(copy))
