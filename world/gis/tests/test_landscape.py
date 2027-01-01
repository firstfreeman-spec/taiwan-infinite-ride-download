"""樣本 A 0.3.0：草叢、雜木、樹林與護欄。"""

import json
import os
import shutil

import numpy as np
import pytest
import rasterio
from scipy.spatial import cKDTree
from test_sample_a import COMMITTED, contents, edit
from test_scenery import SAME

from tir_gis import glb, landscape, package, sample_a, scenery
from tir_gis.verify import VerifyError, verify

VERSION = "0.3.0"
WEST, EAST = f"tw121_250_2650/{VERSION}", f"tw121_251_2650/{VERSION}"
RELEASE = f"sample-a-{VERSION}.json"
NEW = ("grass_low", "grass_tall", "shrub_a", "shrub_b", "tree_a", "tree_b")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return sample_a.build(tmp_path_factory.mktemp("b"), VERSION)


@pytest.fixture
def copy(built, tmp_path):
    """植物檔用硬連結，只有會被改動的檔案才真的複製。"""
    def place(source, target):
        (os.link if "_lod" in os.path.basename(source) else shutil.copyfile)(source, target)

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


def placed(root):
    return [(t, x) for t in (WEST, EAST) for x in json.loads((root / t / "instances.json").read_text("utf-8"))]


def centre_line(root):
    nodes = [n["enh"] for t in (WEST, EAST) for n in json.loads((root / t / "roads.json").read_text("utf-8"))["nodes"]]
    nodes = np.array(sorted({tuple(n) for n in nodes}))[:, :2]
    return np.concatenate([a + (b - a) * np.linspace(0, 1, 5)[:, None] for a, b in zip(nodes, nodes[1:])])


def test_report(built):
    report = verify(built)["scenery"]
    assert min(report["placed"]) > 5000
    assert report["guardrail"]["from_centre_m"] >= 4.0
    assert 0.7 < report["guardrail"]["top_m"] < 0.8


def test_rebuild_and_committed_package_are_identical(built, tmp_path):
    sample_a.build(tmp_path, VERSION)
    expected = contents(built.parent)
    assert contents(tmp_path) == expected
    assert {k: x for k, x in contents(COMMITTED).items() if k in expected} == expected


def test_only_dressing_differs_from_previous_version(built):
    """地形、道路、路線、路面模型與原有植物檔都不變，原有植栽一株不少。"""
    for tile in (WEST, EAST):
        old = COMMITTED / tile.replace(VERSION, "0.2.0")
        changed = {p.name for p in old.iterdir() if p.read_bytes() != (built.parent / tile / p.name).read_bytes()}
        assert changed == {"assets.json", "instances.json", "landcover.tif", "manifest.json"}
        assert not changed & {*SAME, "road.glb"}
        before = json.loads((old / "instances.json").read_text("utf-8"))
        after = json.loads((built.parent / tile / "instances.json").read_text("utf-8"))
        assert all(x in after for x in before[:20] + before[-20:])
        extra = [x for x in after if not x["asset"].startswith((*NEW, "guardrail"))]
        assert extra == before


def test_landcover_only_turns_grass_into_forest(built):
    for tile in (WEST, EAST):
        with rasterio.open(built.parent / tile / "landcover.tif") as new, rasterio.open(COMMITTED / tile.replace(VERSION, "0.2.0") / "landcover.tif") as old:
            a, b = old.read(1), new.read(1)
        changed = a != b
        assert changed.sum() > 10000
        assert set(np.unique(a[changed])) == {scenery.GRASS} and set(np.unique(b[changed])) == {landscape.FOREST}


def test_new_plants_grow_on_grass_or_in_forest(built):
    """草木不得進入路面、路肩與園區；樹林內只有樹。"""
    covers = {}
    for tile in (WEST, EAST):
        with rasterio.open(built.parent / tile / "landcover.tif") as source:
            covers[tile] = source.read(1)[::-1]
    count = dict.fromkeys(NEW, 0)
    for tile, x in placed(built.parent):
        name = x["asset"].split("_lod")[0]
        if name in count:
            count[name] += 1
            west = 250000 if tile == WEST else 251000
            kind = covers[tile][round(x["enh"][1] - 2650000), round(x["enh"][0] - west)]
            assert kind == scenery.GRASS or (kind == landscape.FOREST and name.startswith("tree")), x
    assert min(count.values()) > 500, count


def test_trees_and_shrubs_keep_clear_of_the_road(built):
    """樹冠最寬 10.5 m、灌木最寬 3.2 m，放大後仍不得伸到路面上方。"""
    tree = cKDTree(centre_line(built.parent))
    for prefix, spread in (("tree", 10.5), ("shrub", 3.2)):
        items = [x for _, x in placed(built.parent) if x["asset"].startswith(prefix)]
        far = tree.query(np.array([x["enh"][:2] for x in items]))[0]
        assert (far - np.array([x["scale"] for x in items]) * spread / 2 > 3.5).all()


def test_guardrail_is_continuous_and_faces_the_road(built):
    """跨兩格的那一段連續不中斷；W 型凸面朝向道路。"""
    line, xs = cKDTree(centre_line(built.parent)), []
    for tile, west in ((WEST, 250000), (EAST, 251000)):
        part, = glb.read((built.parent / tile / "guardrail.glb").read_bytes())
        p, n = part.positions.astype(float), part.normals.astype(float)
        at = np.stack([p[:, 0] + west, 2650000 - p[:, 2]], axis=1)
        way = np.stack([n[:, 0], -n[:, 2]], axis=1)
        xs.append(at[:, 0])
        front = (np.abs(way).max(axis=1) > 0.5) & (line.query(at)[0] < 4.33)  # 只有鋼板前凸處離中線這麼近
        assert front.sum() > 100
        assert (line.query(at[front] + 0.1 * way[front])[0] < line.query(at[front])[0]).mean() > 0.45
    xs = np.unique(np.concatenate(xs))
    near = xs[np.abs(xs - 251000) < 40]
    assert near.min() < 250965 and near.max() > 251035 and np.diff(near).max() < 2.5


def rail(root, change, tile=WEST):
    path = root / tile / "guardrail.glb"
    parts = [glb.Part(p.material, p.colour, *change(p.positions.copy(), p.indices.copy(), p)) for p in glb.read(path.read_bytes())]
    path.write_bytes(glb.pack("guardrail", parts))


def shift_rail(root, east=0.0, up=0.0, north=0.0):
    rail(root, lambda q, i, p: ((q + np.array([east, up, -north])).astype("<f4"), p.normals, p.uv, i))


def flip_rail(root):
    rail(root, lambda q, i, p: (q, p.normals, p.uv, i.reshape(-1, 3)[:, ::-1].ravel()))


def drop_rail(root):
    edit(root / WEST / "manifest.json", lambda d: d.update(files=[x for x in d["files"] if x["path"] != "guardrail.glb"]))
    edit(root / WEST / "assets.json", lambda d: d.update(assets=[x for x in d["assets"] if x["asset"] != "guardrail.glb"]))
    edit(root / WEST / "instances.json", lambda d: d.remove(next(x for x in d if x["asset"] == "guardrail.glb")))
    (root / WEST / "guardrail.glb").unlink()


def unplace(root, name):
    edit(root / WEST / "instances.json", lambda d: d.remove(next(x for x in d if x["asset"] == name)))


CASES = {
    "rail-on-road": (lambda r: shift_rail(r, north=-1.5), "太靠近路面"),
    "rail-floating": (lambda r: shift_rail(r, up=0.4), "護欄高度"),
    "rail-sunk": (lambda r: shift_rail(r, up=-0.4), "護欄高度"),
    "rail-seam-step": (lambda r: shift_rail(r, up=0.01), "護欄沒有接合"),
    "rail-inside-out": (flip_rail, "護欄法線或面向"),
    "rail-outside-tile": (lambda r: shift_rail(r, east=50), "護欄超出本格"),
    "rail-in-one-tile-only": (drop_rail, "部分區塊缺少護欄"),
    "rail-not-placed": (lambda r: unplace(r, "guardrail.glb"), "整格素材"),
    "road-not-placed": (lambda r: unplace(r, "road.glb"), "整格素材"),
}


@pytest.mark.parametrize("case", CASES)
def test_damaged_landscape_is_rejected(copy, case):
    damage, message = CASES[case]
    damage(copy)
    with pytest.raises(VerifyError, match=message):
        verify(sign(copy))
