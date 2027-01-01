"""分隔道路的接合：舞鶴到瑞穗西側連續七格。不需要真實圖資。"""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from tir_gis import link, package
from tir_gis.verify import VerifyError, verify

GIS = Path(__file__).resolve().parents[1]
TILES = GIS.parent / "tiles"
RECIPE = GIS / "recipes" / "wuhe_ruisui.json"
RELEASE = "wuhe-ruisui-0.1.0.json"
HERE, THERE = "tw121_286_2597", "tw121_287_2597"
NEW = {"tw121_286_2594": ("0.3.0", "0.4.0"), "tw121_286_2595": ("0.3.0", "0.4.0"), "tw121_286_2596": ("0.2.0", "0.4.0"), HERE: ("0.2.0", "0.4.0"),
       THERE: ("0.1.0", "0.2.0"), "tw121_287_2598": ("0.1.0", "0.2.0"), "tw121_287_2599": ("0.1.0", "0.2.0")}


def load(path):
    return json.loads(path.read_text("utf-8"))


def way(root, file):
    nodes, edges = {}, {}
    for tile, (_, version) in NEW.items():
        data = load(root / tile / version / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    order = [edges[k] for k in load(root / HERE / "0.4.0" / file)["ordered_edges"]]
    return np.array([nodes[order[0]["from"]], *(nodes[x["to"]] for x in order)]), order


def test_delivered_release_is_one_continuous_road():
    report = verify(TILES / RELEASE)
    assert report["tiles"] == list(NEW)
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert set(report["routes"]) == {"wuhe-ruisui", "wuhe-ruisui-reverse"}
    assert all(x["crossings"] == 6 and x["length_m"] > 7300 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert report["scenery"]["placed"] == [9077, 10049, 0, 0, 0, 0, 0]


def test_only_roads_and_lists_change():
    allowed = {"manifest.json", "route.json", "route_reverse.json"}
    extra = {HERE: {"roads.json", "probes.json"}, THERE: {"roads.json"}}
    for tile, (old, new) in NEW.items():
        a, b = TILES / tile / old, TILES / tile / new
        marker = {"assets.json"} if tile.startswith("tw121_287") else set()  # 明確標示沒有擺場景
        assert {p.name for p in b.iterdir()} - {p.name for p in a.iterdir()} == marker
        changed = {p.name for p in a.iterdir() if p.read_bytes() != (b / p.name).read_bytes()}
        assert changed == allowed | extra.get(tile, set())
        before, after = load(a / "manifest.json"), load(b / "manifest.json")
        assert after["unverified"] == before["unverified"] and after["derivation"] == before["derivation"]
        assert after["mileage_basis"].count(link.NOTE) == 1
        assert tile in (HERE, THERE) or after.get("linked_road") == before.get("linked_road")


@pytest.mark.parametrize("file, sign", [("route.json", 1), ("route_reverse.json", -1)])
def test_no_jump_on_either_carriageway(file, sign):
    p, _ = way(TILES, file)
    p = p[(p[:, 0] > 286988) & (p[:, 0] < 287006) & (p[:, 1] > 2597800) & (p[:, 1] < 2597880)]
    step = np.diff(p, axis=0) * sign
    run = np.hypot(*step[:, :2].T)
    assert len(p) > 20 and run.max() <= 1.5  # 格線旁過近的節點會移除，間距最多 1.5 倍
    assert np.ptp(np.degrees(np.arctan2(step[:, 0], step[:, 1]))) < 1.5
    assert np.abs(step[:, 2] / run).max() < 0.03


def test_carriageways_stay_apart_and_one_way():
    ahead, a = way(TILES, "route.json")
    back, b = way(TILES, "route_reverse.json")
    near = lambda p: {tuple(x) for x in p if 286990 < x[0] < 287010 and x[1] > 2597800}
    assert near(ahead) and near(back) and not near(ahead) & near(back)
    new = [[x for x in order if "-link-" in x["id"] and x["id"].startswith("wuhe-ruisui")] for order in (a, b)]
    assert [len(x) for x in new] == [11, 11]
    pairs = [{(x["from"], x["to"]) for x in part} for part in new]
    assert not {(q, p) for p, q in pairs[0]} & pairs[1]
    detail = load(TILES / HERE / "0.4.0/manifest.json")["linked_road"]["carriageways"]
    assert [x["direction"] for x in detail] == ["forward", "reverse"]


def test_rebuild_is_identical(tmp_path):
    link.build(RECIPE, TILES, tmp_path / "out")
    built = [p for p in (tmp_path / "out").rglob("*") if p.is_file()]
    assert len(built) == 1 + sum(len(list((TILES / t / v).iterdir())) for t, (_, v) in NEW.items())
    assert all(p.read_bytes() == (TILES / p.relative_to(tmp_path / "out")).read_bytes() for p in built)


@pytest.mark.parametrize("change, message", [
    (lambda r: r.update(max_gap_m=10), "道路相隔 10.59 m"),
    (lambda r: r["parts"][0].update(tile_version="0.3.0"), "版本不可變"),
    (lambda r: r["parts"][1].update(tile_version="0.0.9"), "版本不可變"),
])
def test_bad_recipe_is_refused(tmp_path, change, message):
    recipe = load(RECIPE)
    change(recipe)
    path = tmp_path / "recipe.json"
    package.write_json(path, recipe)
    with pytest.raises(link.LinkError, match=message):
        link.build(path, TILES, tmp_path / "out")
    assert not list((tmp_path / "out").iterdir())


def lane(shared):
    """兩小段假路：前一組在 E<0，後一組由 E=0 開始。"""
    a = {"nodes": {"a": [-20.0, 0.0, 5.0], "b": [-5.0, 0.0, 5.0], "c": [-20.0, 9.0, 5.0], "d": [-5.0, 9.0, 5.0]}}
    b = {"nodes": {"e": [0.0, 0.0, 5.0], "f": [20.0, 0.0, 5.0], "g": [0.0, 9.0, 5.0], "h": [20.0, 9.0, 5.0]}}
    edge = lambda k, x, y: {"id": k, "from": x, "to": y, "width_m": 7.0, "speed_mps": 10.0}
    a |= {"edges": {"1": edge("1", "a", "b"), "2": edge("2", *(("b", "a") if shared[0] else ("d", "c")))}, "order": [["1"], ["2"]]}
    b |= {"edges": {"3": edge("3", "e", "f"), "4": edge("4", *(("f", "e") if shared[1] else ("h", "g")))}, "order": [["3"], ["4"]]}
    return a, b


def test_lanes_follow_the_layout():
    one, two = (link.bridge_gap(*lane(x), "t", 6) for x in ((True, True), (False, False)))
    assert len(one) == 1 and len(one[0]["ahead"]) == len(one[0]["back"]) == 5
    assert len(two) == 2 and not two[0]["back"] and not two[1]["ahead"]
    assert (two[1]["back"][0]["from"], two[1]["back"][-1]["to"]) == ("g", "d")
    for x, y in zip(two[1]["back"], two[1]["back"][1:]):
        assert x["to"] == y["from"]
    with pytest.raises(link.LinkError, match="一側共用節點"):
        link.bridge_gap(*lane((True, False)), "t", 6)


def test_unmarked_tile_cannot_join_dressed_ones(tmp_path):
    """少了 assets.json 的格不能與已擺場景的格同組。"""
    root = tmp_path / "tiles"
    for tile, (_, v) in NEW.items():
        shutil.copytree(TILES / tile / v, root / tile / v)
    folder = root / THERE / "0.2.0"
    (folder / "assets.json").unlink()
    data = load(folder / "manifest.json")
    data["files"] = [x for x in data["files"] if x["path"] != "assets.json"]
    package.write_json(folder / "manifest.json", data)
    top = load(TILES / RELEASE)
    for item in top["manifests"]:
        item["sha256"] = package.digest(root / item["path"])
    package.write_json(root / RELEASE, top)
    with pytest.raises(VerifyError, match="部分區塊缺少素材說明"):
        verify(root / RELEASE)
