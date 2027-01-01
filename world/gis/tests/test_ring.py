"""環島接成一圈：工具規則、交付的索引與各批清單。需要全部區塊檔的項目在沒有檔案時明確略過。"""

import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from tir_gis import package, ring
from tir_gis.verify import VerifyError, _angles, _roads, verify

GIS = Path(__file__).resolve().parents[1]
TILES = GIS.parent / "tiles"
RECIPE = GIS / "recipes" / "ring.json"
INDEX = TILES / "ring-0.2.0.json"


def load(path):
    return json.loads(path.read_text("utf-8"))


PARTS = load(INDEX)["parts"]
MISSING = [x["release"] for x in PARTS if any(not (TILES / y["path"]).is_file() for y in load(TILES / f"{x['release']}-{x['version']}.json")["manifests"])]
needs_tiles = pytest.mark.skipif(bool(MISSING), reason=f"{len(MISSING)} 批的區塊檔不在本機，請先由設定檔產生")


def way(*points):
    return [{"id": f"p{k}", "enh": list(map(float, x))} for k, x in enumerate(points)]


def ends(tiles, stop, start, back_stop=None, back_start=None, width=7.0):
    """一批的兩個方向。沒有給反向時，兩個方向共用中線。"""
    flip = lambda x: tuple(x[::-1])
    return {"tiles": tiles, "ways": [{"start": start, "stop": stop, "width_m": width}, {"start": back_start or flip(stop), "stop": back_stop or flip(start), "width_m": width}]}


@pytest.mark.parametrize("before, after", [
    (way((-30, 50, 5), (-5, 50, 5)), way((5, 50, 5), (30, 50, 5))),  # 直線
    (way((-30, 50, 3), (-5, 50, 5)), way((5, 51, 5.8), (30, 54, 7.8))),  # 上坡並略偏
    (way((-20, 46, 5), (-6, 50, 5)), way((6, 50, 5), (20, 46, 5))),  # 約 32 度的彎
])
def test_curve_is_smooth_and_meets_the_grid(before, after):
    p = ring.bridge(tuple(before), tuple(after))
    assert p[0].tolist() == before[1]["enh"] and p[-1].tolist() == after[0]["enh"]
    assert (p[:, 0] == 0).sum() == 1  # 格線上恰有一個節點，座標沒有誤差
    v = np.diff(np.vstack([before[0]["enh"], p, after[1]["enh"]]), axis=0)
    assert _angles(v[:-1], v[1:]).max() <= 0.9 and (v[:, 0] > 0).all()


def test_curve_refuses_impossible_gaps():
    with pytest.raises(ring.RingError, match="道路相隔"):
        ring.bridge(tuple(way((-90, 50, 5), (-60, 50, 5))), tuple(way((5, 50, 5), (30, 50, 5))))
    with pytest.raises(ring.RingError, match="沒有跨過格線"):
        ring.bridge(tuple(way((100, 50, 5), (110, 50, 5))), tuple(way((120, 50, 5), (130, 50, 5))))
    with pytest.raises(ring.RingError, match="轉角"):
        ring.bridge(tuple(way((-30, 50, 5), (-0.3, 50, 5))), tuple(way((0.3, 50.2, 5), (0.3, 80, 5))))


def test_shared_and_divided_roads():
    west, east, a, b = ["tw121_-1_0"], ["tw121_0_0"], {"release": "a"}, {"release": "b"}
    start, stop = tuple(way((-500, 50, 5), (-490, 50, 5))), tuple(way((-30, 50, 5), (-5, 50, 5)))
    start2, stop2 = tuple(way((5, 50, 5), (30, 50, 5))), tuple(way((490, 50, 5), (500, 50, 5)))
    one = ring.joint(a, b, ends(west, stop, start), ends(east, stop2, start2))
    assert len(one) == 1 and one[0]["both"]
    assert one[0]["nodes"][one[0]["cut"]]["enh"][0] == 0
    back = [{"id": f"q{k}", "enh": [e, 60.0, 5.0]} for k, e in enumerate((500, 490, 30, 5, -5, -30, -490, -500))]
    x = ends(west, stop, start, tuple(back[6:]), tuple(back[4:6]))
    y = ends(east, stop2, start2, tuple(back[2:4]), tuple(back[:2]))
    two = ring.joint(a, b, x, y)
    assert [t["tag"] for t in two] == ["f", "r"] and not any(t["both"] for t in two)
    assert two[1]["nodes"][0]["id"] == "q3" and two[1]["nodes"][-1]["id"] == "q4"  # 反向由東往西
    with pytest.raises(ring.RingError, match="一側共用中線"):
        ring.joint(a, b, ends(west, stop, start), y)
    with pytest.raises(ring.RingError, match="路寬不同"):
        ring.joint(a, b, x, y | {"ways": [w | {"width_m": 6.0} for w in y["ways"]]})


def test_edge_from_a_shared_border_point():
    """起點在格線上、該格屬於別批時，邊由中點所在的格持有。本批有該格時仍依起點。"""
    nodes = [{"id": "m", "enh": [1000.0, 50.0, 5.0]}, {"id": "n", "enh": [999.0, 50.0, 5.0]}]
    tile = lambda name, edges: {"manifest": {"tile_id": name}, "roads": {"nodes": nodes, "edges": edges}}
    edge = [{"id": "e", "from": "m", "to": "n", "width_m": 7, "speed_mps": 10}]
    assert set(_roads([tile("tw121_0_0", edge)])[1]) == {"e"}
    with pytest.raises(VerifyError, match="起點所屬格"):
        _roads([tile("tw121_0_0", edge), tile("tw121_1_0", [])])
    inside = [{"id": "m", "enh": [1000.5, 50.0, 5.0]}, {"id": "n", "enh": [1001.0, 50.0, 5.0]}]
    with pytest.raises(VerifyError, match="起點所屬格"):
        _roads([{"manifest": {"tile_id": "tw121_0_0"}, "roads": {"nodes": inside, "edges": edge}}])


def test_recipe_covers_every_batch_once():
    parts = ring.read_recipe(RECIPE)["parts"]
    assert len(parts) == 236
    names = [x["release"] for x in parts]
    recipes = {load(p)["release"] for p in GIS.joinpath("recipes").glob("*.json") if p.stem.startswith("loop") or p.stem.startswith("south_") or p.stem.startswith("north_")}
    assert set(names) == recipes - {"north-01", "north-02", "north-03", "north-04"} | {"wuhe-ruibei"}  # 前四批已併入 wuhe-ruibei
    assert all(package.digest(TILES / f"{x['release']}-{x['version']}.json") == x["sha256"] for x in parts)


def test_index_is_one_closed_ring_in_both_directions():
    report = ring.check_index(INDEX)
    assert report["parts"] == 236 and report["tiles"] == 1120
    assert 915_000 < report["clockwise_m"] < 925_000 and 915_000 < report["counterclockwise_m"] < 925_000
    assert [(x["release"], x["version"]) for x in PARTS] == [(x["release"], x["new_version"]) for x in ring.read_recipe(RECIPE)["parts"]]
    tiles = [y["path"].split("/")[0] for x in PARTS for y in load(TILES / f"{x['release']}-{x['version']}.json")["manifests"]]
    assert len(tiles) == len(set(tiles)) == 1120
    for x in PARTS:
        assert all(any(v % 1000 == 0 for v in x[key][end]["enh"][:2]) for key in ("clockwise", "counterclockwise") for end in ("from", "to"))


def test_new_index_changes_only_the_fixed_batches():
    recipe, old = load(RECIPE), TILES / "ring-0.1.0.json"
    assert recipe["previous"] == {"version": "0.1.0", "sha256": package.digest(old)}
    assert ring.check_index(old)["parts"] == 236  # 舊索引仍可使用
    changed = {x["release"] for x, y in zip(PARTS, load(old)["parts"], strict=True) if x != y}
    assert changed == {"loop01-02", "loop01-03", "loop01-04", "loop17-01", "loop17-02", "loop17-03"}


def test_only_identical_joints_are_reused(tmp_path):
    """接頭節點有任何改變，或清單與舊索引不符，就必須重做。"""
    folder = tmp_path / "tw121_0_0" / "0.2.0"
    folder.mkdir(parents=True)
    package.write_json(folder / "roads.json", {"nodes": [{"id": "m", "enh": [0.0, 5.0, 1.0]}], "edges": []})
    package.write_json(folder / "manifest.json", {"base": {"version": "0.1.0"}})
    package.write_json(tmp_path / "a-0.2.0.json", {"manifests": [{"path": "tw121_0_0/0.2.0/manifest.json", "sha256": package.digest(folder / "manifest.json")}]})
    item = {"release": "a", "version": "0.1.0", "new_version": "0.2.0"}
    entry = {"version": "0.2.0", "sha256": package.digest(tmp_path / "a-0.2.0.json")}
    same = lambda enh, e=entry, name="m": ring._same((tmp_path, item, e, {(0, "start"): [{"id": name, "enh": enh}]}))
    assert same([0.0, 5.0, 1.0])
    assert not same([0.0, 5.0, 1.001]) and not same([0.0, 5.0, 1.0], name="n")
    assert not same([0.0, 5.0, 1.0], None) and not same([0.0, 5.0, 1.0], entry | {"sha256": "0"})
    with pytest.raises(ring.RingError, match="不是由"):
        ring._same((tmp_path, item | {"version": "0.1.1"}, entry, {}))


def test_index_with_a_break_is_refused(tmp_path):
    data = load(INDEX)
    for x in data["parts"]:
        name = f"{x['release']}-{x['version']}.json"
        (tmp_path / name).write_bytes((TILES / name).read_bytes())
    data["parts"][5]["clockwise"]["from"]["enh"][2] += 0.01
    package.write_json(tmp_path / INDEX.name, data)
    with pytest.raises(ring.RingError, match="斷路"):
        ring.check_index(tmp_path / INDEX.name)


@pytest.mark.parametrize("change, message", [
    (lambda r: r["parts"][0].update(new_version="0.1.0"), "版本不可變"),
    (lambda r: r["parts"][0].update(ahead="roads.json"), "ahead"),
    (lambda r: r["parts"].append(r["parts"][0]), "重複列出"),
    (lambda r: r["parts"][0].update(note="x"), "欄位不符"),
    (lambda r: r["previous"].update(version="0.2.0"), "previous"),
])
def test_bad_recipe_is_refused(tmp_path, change, message):
    recipe = load(RECIPE)
    change(recipe)
    package.write_json(tmp_path / "ring.json", recipe)
    with pytest.raises(ring.RingError, match=message):
        ring.read_recipe(tmp_path / "ring.json")


def test_rebuild_from_tiles_in_the_repository(tmp_path):
    """south-02 與前後兩批的區塊都在儲存庫內，可以重建並與交付的清單比對。"""
    parts = ring.read_recipe(RECIPE)["parts"]
    k = next(i for i, x in enumerate(parts) if x["release"] == "south-02")
    three = parts[k - 1 : k + 2]
    e = [ring._ends(TILES, x) for x in three]
    joints = [ring.joint(*three[:2], *e[:2]), ring.joint(*three[1:], *e[1:])]
    pieces = ring._pieces(1, 3, joints)
    name, entry = ring._build((tmp_path, TILES, three[1], pieces, {"start": three[0]["release"], "stop": three[2]["release"]}))
    assert (tmp_path / name).read_bytes() == (TILES / name).read_bytes()
    assert entry == PARTS[k]
    for x in load(tmp_path / name)["manifests"]:
        folder = (tmp_path / x["path"]).parent
        old = TILES / folder.parent.name / "0.1.0"
        assert (folder / "terrain.tif").read_bytes() == (old / "terrain.tif").read_bytes()
        assert {p.name for p in folder.iterdir()} == {p.name for p in old.iterdir()}


def check(item):
    report = verify(TILES / f"{item['release']}-{item['version']}.json")
    ok = all(math.isclose(report["routes"][item[k]["route_id"]]["length_m"], item[k]["length_m"]) for k in ("clockwise", "counterclockwise"))
    return item["release"], report["road_surface_m"], ok


@needs_tiles
def test_every_batch_still_passes():
    with ProcessPoolExecutor(min(6, os.cpu_count() or 1)) as pool:
        found = list(pool.map(check, PARTS))
    assert all(ok for _, _, ok in found)


@needs_tiles
def test_no_corner_where_batches_meet():
    assert ring.check_index(INDEX, (TILES,))["max_joint_tangent_deg"] <= 1