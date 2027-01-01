import json
import shutil
import struct
from pathlib import Path

import numpy as np
import pytest
import rasterio

from tir_gis import glb, package, profile_check, road, sample_a, terrain
from tir_gis.verify import VerifyError, verify

WEST, EAST = "tw121_250_2650/0.1.0", "tw121_251_2650/0.1.0"
COMMITTED = Path(__file__).parents[2] / "tiles"


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    return sample_a.build(tmp_path_factory.mktemp("a"))


@pytest.fixture
def copy(built, tmp_path):
    shutil.copytree(built.parent, tmp_path / "t")
    return tmp_path / "t"


def contents(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def sign(root):
    """竄改內容後重算摘要，確保被抓到的是內容問題而不是雜湊。"""
    release = root / "sample-a-0.1.0.json"
    data = json.loads(release.read_text("utf-8"))
    for item in data["manifests"]:
        path = root / item["path"]
        manifest = json.loads(path.read_text("utf-8"))
        for file in manifest["files"]:
            target = path.parent / file["path"]
            if target.is_file():
                file["bytes"], file["sha256"] = target.stat().st_size, package.digest(target)
        package.write_json(path, manifest)
        item["sha256"] = package.digest(path)
    package.write_json(release, data)
    return release


def edit(path, change):
    data = json.loads(path.read_text("utf-8"))
    change(data)
    package.write_json(path, data)


def edit_terrain(folder, change):
    """同步修改主檔與外圈，change 收到 row 0 為最北的外圈陣列。"""
    with rasterio.open(folder / "terrain_ring.tif") as source:
        ring = source.read(1)
    change(ring)
    for name, data in (("terrain_ring.tif", ring), ("terrain.tif", ring[1:-1, 1:-1])):
        with rasterio.open(folder / name, "r+") as out:
            out.write(data, 1)


def test_verification_report(built):
    report = verify(built)
    assert report["seam_height_m"] == 0
    assert report["seam_normal_deg"] == 0
    assert report["road_surface_m"] <= 0.005
    assert {r["crossings"] for r in report["routes"].values()} == {1}
    assert all(r["max_tangent_deg"] <= 1 for r in report["routes"].values())
    assert [s["points"] for s in report["seams"]] == [1001, 1001]
    assert report["road_profile"]["centre"]["outside"] == report["road_profile"]["side"]["outside"] == 0


def test_seam_step_within_limit_is_measured(copy):
    """門檻內的高差要放行，而且量到的數值要等於實際加入的高差。"""
    edit_terrain(copy / EAST, lambda a: a.__iadd__(0.01))
    edit(copy / EAST / "probes.json", lambda d: [p["enh"].__setitem__(2, p["enh"][2] + 0.01) or p["ue_cm"].__setitem__(2, p["ue_cm"][2] + 1) for p in d])
    assert verify(sign(copy))["seam_height_m"] == pytest.approx(0.01, abs=2e-5)


def test_breakpoints_find_the_true_maximum():
    """與 1 mm 密集取樣比對：轉折點算出的最大值不得較小，也不得多報。"""
    rng = np.random.default_rng(7)
    grid = rng.uniform(0, 1, (12, 12))
    for _ in range(20):
        a, b = (np.append(rng.uniform(0, 11, 2), rng.uniform(0, 1)) for _ in range(2))
        dense = a + np.linspace(0, 1, 15001)[:, None] * (b - a)
        sampled = np.abs(profile_check.triangle_heights(grid, dense[:, 0], dense[:, 1]) - dense[:, 2]).max()
        exact = profile_check.compare([(a, b)], [(grid, 0, 0)])["max_m"]
        assert sampled - 1e-6 <= exact <= sampled + 0.005


def test_rebuild_is_identical(built, tmp_path):
    sample_a.build(tmp_path)
    assert contents(tmp_path) == contents(built.parent)


def test_committed_package_matches_generator(built):
    expected = contents(built.parent)
    committed = {k: x for k, x in contents(COMMITTED).items() if k in expected}
    assert committed == expected


def test_existing_version_is_never_overwritten(copy):
    before = contents(copy)
    with pytest.raises(FileExistsError):
        sample_a.build(copy)
    assert contents(copy) == before


def test_resampling_matches_floating_point_formula_and_keeps_nodes():
    source, west, south = sample_a.source_cm()
    e, n = np.arange(west + 20, west + 80), np.arange(south + 20, south + 70)
    got = terrain.resample_mm(source, west, south, e, n)
    np.testing.assert_array_equal(got[::20, ::20], source[1:4, 1:4] * 10)

    def cubic(p, t):
        return p[1] + 0.5 * t * (p[2] - p[0] + t * (2 * p[0] - 5 * p[1] + 4 * p[2] - p[3] + t * (3 * (p[1] - p[2]) + p[3] - p[0])))

    for x, y in [(west + 37, south + 51), (west + 79, south + 69), (west + 50, south + 30)]:
        (i, a), (j, b) = divmod(x - west, 20), divmod(y - south, 20)
        rows = [cubic(source[r, i - 1 : i + 3] * 10.0, a / 20) for r in range(j - 1, j + 3)]
        assert abs(got[y - south - 20, x - west - 20] - cubic(rows, b / 20)) <= 0.5001


def test_resampling_requires_buffer():
    source, west, south = sample_a.source_cm()
    with pytest.raises(ValueError, match="緩衝"):
        terrain.resample_mm(source, west, south, np.arange(west, west + 5), np.arange(south + 20, south + 25))


def test_centreline_has_exact_border_node_and_rejects_double_crossing():
    points = road.centreline(sample_a.dense_line(), sample_a.BORDER)
    assert (points[:, 0] == sample_a.BORDER).sum() == 1
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    assert steps.min() >= 0.99 and steps.max() <= 3.01
    back = np.array([[0, 0], [10, 0], [0, 5]], float)
    with pytest.raises(ValueError, match="2 次"):
        road.centreline(back, 5)


def test_geotiff_orientation_and_probes(built):
    for name in (WEST, EAST):
        folder = built.parent / name
        west = json.loads((folder / "manifest.json").read_text("utf-8"))["origin_enh"][0]
        with rasterio.open(folder / "terrain.tif") as source:
            assert source.xy(0, 0) == (west, 2651000)
            for probe in json.loads((folder / "probes.json").read_text("utf-8")):
                e, n, h = probe["enh"]
                assert probe["ue_cm"] == pytest.approx([100 * (n - 2650000), 100 * (e - west), 100 * h], abs=0.001)
                if probe["name"] != "crossing":
                    assert next(source.sample([(e, n)]))[0] == pytest.approx(h, abs=0.0005)


def test_axis_marker_faces_outward():
    data = glb.axis_marker()
    magic, version, size = struct.unpack_from("<4sII", data)
    assert (magic, version, size) == (b"glTF", 2, len(data))
    length = struct.unpack_from("<I", data, 12)[0]
    doc, blob = json.loads(data[20 : 20 + length]), data[28 + length :]

    def read(index):
        item = doc["accessors"][index]
        view = doc["bufferViews"][item["bufferView"]]
        kind, width = ("<f4", 3) if item["type"] == "VEC3" else ("<u2", 1)
        return np.frombuffer(blob, kind, item["count"] * width, view["byteOffset"]).reshape(-1, width)

    extents = []
    for part in doc["meshes"][0]["primitives"]:
        p, n = read(part["attributes"]["POSITION"]), read(part["attributes"]["NORMAL"])
        i = read(part["indices"]).reshape(-1, 3)
        faces = np.cross(p[i[:, 1]] - p[i[:, 0]], p[i[:, 2]] - p[i[:, 0]])
        assert ((faces * n[i[:, 0]]).sum(axis=1) > 0).all()
        extents.append((p.min(axis=0), p.max(axis=0)))
    assert extents[0][1][0] == 3 and extents[1][1][1] == 2 and extents[2][0][2] == -5


def drop_edge(root):
    edit(root / EAST / "roads.json", lambda d: d["edges"].pop(5))


def break_route(root):
    for name in (WEST, EAST):
        edit(root / name / "route.json", lambda d: d["ordered_edges"].pop(300))


def move_shared_node(root):
    def change(data):
        next(x for x in data["nodes"] if x["id"].startswith("sample-a-n-x"))["enh"][1] += 0.001

    edit(root / EAST / "roads.json", change)


def zero_speed(root):
    edit(root / WEST / "roads.json", lambda d: d["edges"][0].update(speed_mps=0))


def hole(root):
    edit_terrain(root / WEST, lambda a: a.__setitem__((400, 400), np.nan))


def step_at_seam(root):
    edit_terrain(root / EAST, lambda a: a.__iadd__(0.03))


def fold_at_seam(root):
    """邊線高度不變，只改動外圈，單查高差抓不到。"""
    edit_terrain(root / EAST, lambda a: a.__setitem__((slice(None), 0), a[:, 0] + 0.02))


def raise_ground(root):
    block = (slice(300, 700), slice(200, 700))
    edit_terrain(root / WEST, lambda a: a.__setitem__(block, a[block] + 0.05))


def forward_edge(root, tile, **ends):
    data = json.loads((root / tile / "roads.json").read_text("utf-8"))
    return next(x for x in data["edges"] if "-f-" in x["id"] and all(x[k] == v for k, v in ends.items()))


def bump_between_nodes(root):
    """只抬高兩節點中間的一個格點，節點處的高差幾乎不變。"""
    data = json.loads((root / WEST / "roads.json").read_text("utf-8"))
    place = {x["id"]: np.array(x["enh"][:2]) for x in data["nodes"]}

    def spot(edge):
        a, b = place[edge["from"]], place[edge["to"]]
        cell = np.round((a + b) / 2)
        return min(np.abs(cell - a).max(), np.abs(cell - b).max()), cell

    distance, (e, n) = max((spot(x) for x in data["edges"]), key=lambda x: x[0])
    assert distance > 0.9
    edit_terrain(root / WEST, lambda a: a.__setitem__((2651001 - int(n), int(e) - 249999), a[2651001 - int(n), int(e) - 249999] + 0.3))


def tilt_shoulder(root):
    """只抬高路緣外側，中線不受影響。"""
    data = json.loads((root / WEST / "roads.json").read_text("utf-8"))
    enh = np.array([x["enh"] for x in data["nodes"]])
    e, n = enh[200, :2]
    edge = data["edges"][200]
    d = np.subtract(enh[201, :2], enh[200, :2])
    e, n = np.array([e, n]) + np.array([-d[1], d[0]]) / np.linalg.norm(d) * edge["width_m"] / 2
    edit_terrain(root / WEST, lambda a: a.__setitem__((2651001 - round(n), round(e) - 249999), a[2651001 - round(n), round(e) - 249999] + 0.1))


def skip_border_node(root):
    """路線仍連通，但直接跨過格線，沒有共用節點。"""
    data = json.loads((root / EAST / "roads.json").read_text("utf-8"))
    border = next(x["id"] for x in data["nodes"] if "-x251000-" in x["id"])
    out = forward_edge(root, EAST, **{"from": border})
    after = next(x for x in data["nodes"] if x["id"] == out["to"])

    def change(west):
        west["nodes"].append(after)
        next(x for x in west["edges"] if "-f-" in x["id"] and x["to"] == border)["to"] = after["id"]

    edit(root / WEST / "roads.json", change)
    for name in (WEST, EAST):
        edit(root / name / "route.json", lambda d: d["ordered_edges"].remove(out["id"]))


def kink(root):
    """單一節點側移 5 cm，道路仍連通但方向突變。"""
    edit(root / WEST / "roads.json", lambda d: d["nodes"][200]["enh"].__setitem__(1, d["nodes"][200]["enh"][1] + 0.05))


def infinite_speed(root):
    path = root / WEST / "roads.json"
    text = path.read_text("utf-8")
    assert '"speed_mps": 11.0' in text
    path.write_text(text.replace('"speed_mps": 11.0', '"speed_mps": 1e999', 1), "utf-8")


def swapped_probe(root):
    edit(root / WEST / "probes.json", lambda d: d[1]["ue_cm"].insert(0, d[1]["ue_cm"].pop(1)))


def wrong_probe_height(root):
    def change(data):
        data[0]["enh"][2] += 0.03
        data[0]["ue_cm"][2] += 3

    edit(root / WEST / "probes.json", change)


def transposed_terrain(root):
    edit_terrain(root / WEST, lambda a: a.__setitem__(slice(None), a[::-1].T[::-1].copy()))


def ring_mismatch(root):
    with rasterio.open(root / WEST / "terrain.tif", "r+") as out:
        data = out.read(1)
        data[10, 10] += 0.001
        out.write(data, 1)


def manifest(**values):
    return lambda root: edit(root / WEST / "manifest.json", lambda d: d.update(values))


def bad_path(name):
    return lambda root: edit(root / WEST / "manifest.json", lambda d: d["files"][0].update(path=name))


def duplicate_file(root):
    edit(root / WEST / "manifest.json", lambda d: d["files"].append(d["files"][0] | {"path": "AXIS_MARKER.GLB"}))


def extra_file(root):
    (root / WEST / "extra.txt").write_text("x")


def missing_file(root):
    (root / WEST / "instances.json").unlink()


def old_neighbour(root):
    edit(root / WEST / "manifest.json", lambda d: d["neighbors"][0].update(version="0.0.9"))


def undeclared_neighbour(root):
    for name in (WEST, EAST):
        edit(root / name / "manifest.json", lambda d: d.update(neighbors=[]))


def no_license(root):
    edit(root / WEST / "manifest.json", lambda d: d["files"][0].pop("license"))


CASES = {
    "missing-edge": (drop_edge, "不存在的邊"),
    "broken-route": (break_route, "斷路"),
    "moved-shared-node": (move_shared_node, "共用節點"),
    "zero-speed": (zero_speed, "非正"),
    "nan-height": (hole, "缺值"),
    "seam-step": (step_at_seam, "共用邊高差"),
    "seam-fold": (fold_at_seam, "法線差"),
    "road-off-ground": (raise_ground, "路面與剖面"),
    "bump-between-nodes": (bump_between_nodes, "路面與剖面.*中線"),
    "raised-road-side": (tilt_shoulder, "路面與剖面.*路緣"),
    "no-border-node": (skip_border_node, "缺少共用節點"),
    "kinked-road": (kink, "切線差"),
    "infinite-speed": (infinite_speed, "非法數值"),
    "swapped-probe-axes": (swapped_probe, "探針座標"),
    "transposed-terrain": (transposed_terrain, "共用邊高差"),
    "wrong-probe-height": (wrong_probe_height, "探針高程"),
    "node-without-enh": (lambda r: edit(r / WEST / "roads.json", lambda d: d["nodes"][0].pop("enh")), "結構錯誤"),
    "roads-is-a-list": (lambda r: (r / WEST / "roads.json").write_text("[]"), "結構錯誤"),
    "zero-scale": (lambda r: edit(r / WEST / "instances.json", lambda d: d[0].update(scale=0)), "比例"),
    "ring-mismatch": (ring_mismatch, "外圈"),
    "no-vertical-datum": (manifest(vertical_datum=""), "高程基準"),
    "wrong-crs": (manifest(crs="EPSG:4326"), "座標系"),
    "wrong-schema": (manifest(schema_version="9"), "schema"),
    "wrong-route-revision": (manifest(route_revision=2), "路線版本"),
    "path-parent": (bad_path("../x.tif"), "不安全"),
    "path-absolute": (bad_path("/x.tif"), "不安全"),
    "path-drive": (bad_path("C:/x.tif"), "不安全"),
    "path-backslash": (bad_path("a\\b"), "不安全"),
    "duplicate-name": (duplicate_file, "重複"),
    "unlisted-file": (extra_file, "未列入"),
    "missing-file": (missing_file, "缺少檔案"),
    "old-neighbour": (old_neighbour, "鄰格版本"),
    "undeclared-neighbour": (undeclared_neighbour, "未宣告"),
    "no-license": (no_license, "授權"),
}


@pytest.mark.parametrize("case", CASES)
def test_damaged_package_is_rejected(copy, case):
    damage, message = CASES[case]
    damage(copy)
    with pytest.raises(VerifyError, match=message):
        verify(sign(copy))


def test_changed_bytes_are_rejected_by_hash(copy):
    path = copy / WEST / "terrain.tif"
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.write_bytes(data)
    with pytest.raises(VerifyError, match="SHA-256"):
        verify(copy / "sample-a-0.1.0.json")


def test_changed_manifest_is_rejected_by_release(copy):
    edit(copy / WEST / "manifest.json", lambda d: d.update(engine_build="x"))
    with pytest.raises(VerifyError, match="清單摘要"):
        verify(copy / "sample-a-0.1.0.json")
