"""舞鶴 0.2.0 場景：交付檔、配置規則與拒收。"""

import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest
from scipy.spatial import cKDTree

from tir_gis import package, scene
from tir_gis.verify import VerifyError, verify

GIS = Path(__file__).resolve().parents[1]
TILES = GIS.parent / "tiles"
RECIPE = GIS / "recipes" / "wuhe_scene.json"
NAMES = ("tw121_286_2594", "tw121_286_2595")
VERSION = "0.2.0"


def read(root, name, file):
    return json.loads((root / name / VERSION / file).read_text("utf-8"))


@pytest.fixture(scope="module")
def placed():
    return [x | {"tile": n} for n in NAMES for x in read(TILES, n, "instances.json")]


@pytest.fixture
def copy(tmp_path):
    """可改動的副本。"""
    for name in NAMES:
        shutil.copytree(TILES / name / VERSION, tmp_path / name / VERSION)
    shutil.copyfile(TILES / f"wuhe-{VERSION}.json", tmp_path / f"wuhe-{VERSION}.json")
    return tmp_path


def resign(root):
    release = json.loads((root / f"wuhe-{VERSION}.json").read_text("utf-8"))
    for item in release["manifests"]:
        path = root / item["path"]
        data = json.loads(path.read_text("utf-8"))
        for file in data["files"]:
            file |= {"bytes": (path.parent / file["path"]).stat().st_size, "sha256": package.digest(path.parent / file["path"])}
        package.write_json(path, data)
        item["sha256"] = package.digest(path)
    package.write_json(root / f"wuhe-{VERSION}.json", release)
    return root / f"wuhe-{VERSION}.json"


def rejects(root, name, change, message):
    path = root / name / VERSION / "instances.json"
    data = json.loads(path.read_text("utf-8"))
    change(data)
    package.write_json(path, data)
    with pytest.raises(VerifyError, match=message):
        verify(resign(root))


def test_delivered_scene_passes():
    report = verify(TILES / f"wuhe-{VERSION}.json")
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert all(x["crossings"] == 1 for x in report["routes"].values())
    assert report["scenery"]["buildings"] == len(json.loads(RECIPE.read_text("utf-8"))["houses"])


def test_terrain_and_roads_are_the_accepted_files():
    for name in NAMES:
        for file in scene.KEEP:
            assert package.digest(TILES / name / VERSION / file) == package.digest(TILES / name / "0.1.0" / file)


def test_all_five_kinds_and_every_group_are_explained(placed):
    kinds = {x["asset"].split("_")[0] for x in placed}
    assert {"townhouse", "metal", "tea", "areca", "mahogany", "signal"} <= kinds
    for name in NAMES:
        notes = {x["group"]: x for x in read(TILES, name, "manifest.json")["placements"]}
        mine = [x for x in placed if x["tile"] == name and "group" in x]
        assert {x["group"] for x in mine} == notes.keys()
        assert sum(sum(x["count"].values()) for x in notes.values()) == len(mine)
        assert all(x["inferred"] and x["basis"] and x["uncertain"] for x in notes.values())


def test_old_caveats_are_kept():
    for name in NAMES:
        old = json.loads((TILES / name / "0.1.0" / "manifest.json").read_text("utf-8"))
        new = read(TILES, name, "manifest.json")
        assert new["unverified"] == old["unverified"] and new["sources"] == old["sources"]
        assert set(old["estimated"]) <= set(new["estimated"])


def test_nothing_is_placed_twice_across_the_border(placed):
    ground = np.array([x["enh"][:2] for x in placed if x["asset"] != "road.glb"])
    assert cKDTree(ground).query(ground, k=2)[0][:, 1].min() > 0.5


def vertices(path):
    """LOD0 頂點：東、北、上。"""
    raw = path.read_bytes()
    size = int.from_bytes(raw[12:16], "little")
    doc, out = json.loads(raw[20 : 20 + size]), []
    for mesh in doc["meshes"]:
        for part in mesh["primitives"]:
            item = doc["accessors"][part["attributes"]["POSITION"]]
            view = doc["bufferViews"][item["bufferView"]]
            assert view.get("byteStride", 12) == 12
            out.append(np.frombuffer(raw, "<f4", item["count"] * 3, 28 + size + view.get("byteOffset", 0) + item.get("byteOffset", 0)).reshape(-1, 3))
    p = np.concatenate(out)
    return np.column_stack([p[:, 0], -p[:, 2], p[:, 1]])


def test_lanes_stay_clear(placed):
    """以模型實際頂點檢查：車道內、路面上 4.6 m 以下沒有任何物件。"""
    nodes = {x["id"]: x["enh"] for n in NAMES for x in read(TILES, n, "roads.json")["nodes"]}
    line = np.array(list(nodes.values()))
    tree, shapes = cKDTree(line[:, :2]), {}
    for thing in placed:
        if thing["asset"] == "road.glb" or tree.query(thing["enh"][:2])[0] > 16:
            continue
        v = shapes.setdefault(thing["asset"], None)
        if v is None:
            v = shapes[thing["asset"]] = vertices(TILES / thing["tile"] / VERSION / thing["asset"])
        a, (e, n, h) = math.radians(thing["yaw_deg"]), thing["enh"]
        v = v * thing["scale"]
        far, k = tree.query(np.column_stack([e + v[:, 0] * math.cos(a) + v[:, 1] * math.sin(a), n - v[:, 0] * math.sin(a) + v[:, 1] * math.cos(a)]))
        assert not ((far < 3.5) & (h + v[:, 2] - line[k, 2] < 4.6)).any(), thing


def first(data, prefix):
    return next(x for x in data if x["asset"].startswith(prefix))


def test_floating_plant_is_rejected(copy):
    rejects(copy, NAMES[0], lambda d: first(d, "areca").update(enh=[*first(d, "areca")["enh"][:2], first(d, "areca")["enh"][2] + 0.5]), "未貼地")


def test_overlapping_houses_are_rejected(copy):
    def change(data):
        house = first(data, "townhouse_a")
        data.append(house | {"asset": "metal_b_lod0.glb"})
    rejects(copy, NAMES[1], change, "建物重疊")


def test_house_turned_into_the_road_is_rejected(copy):
    nodes = read(copy, NAMES[1], "roads.json")["nodes"]
    heights = scene._terrain(copy / NAMES[1] / VERSION / "terrain.tif")

    def change(data):
        e, n, _ = nodes[300]["enh"]
        x, y = round(e - 286000 - 7), round(n - 2595000)
        first(data, "metal_a").update(enh=[286000 + x, 2595000 + y, float(heights[y, x])])
    rejects(copy, NAMES[1], change, "建物侵入道路")


def test_house_on_a_cliff_is_rejected(copy):
    heights = scene._terrain(copy / NAMES[0] / VERSION / "terrain.tif")
    slope = np.hypot(*np.gradient(heights))[50:950, 50:950]
    y, x = (int(v) + 50 for v in np.unravel_index(slope.argmax(), slope.shape))
    rejects(copy, NAMES[0], lambda d: first(d, "metal_a").update(enh=[286000 + x, 2594000 + y, float(heights[y, x])]), "建物懸空|建物埋入")


def test_existing_version_is_not_overwritten(tmp_path):
    (tmp_path / f"wuhe-{VERSION}.json").write_text("{}", "utf-8")
    with pytest.raises(FileExistsError):
        scene.build(RECIPE, TILES, tmp_path)
