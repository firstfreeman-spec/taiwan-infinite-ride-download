"""舞鶴到瑞穗北側連續十格的交付套件。不需要真實圖資。"""

import json
from pathlib import Path

import numpy as np
import pytest

from tir_gis import link
from tir_gis.verify import verify

GIS = Path(__file__).resolve().parents[1]
TILES = GIS.parent / "tiles"
RECIPE = GIS / "recipes" / "wuhe_ruisui_north.json"
RELEASE = "wuhe-ruisui-north-0.1.0.json"
HERE, THERE = "tw121_287_2599", "tw121_287_2600"


def load(path):
    return json.loads(path.read_text("utf-8"))


def versions(name):
    return {x["path"].split("/")[0]: x["path"].split("/")[1] for x in load(TILES / name)["manifests"]}


OLD = versions("wuhe-ruisui-0.1.0.json") | versions("north-03-0.1.0.json")
NEW = versions(RELEASE)


def test_delivered_release_is_one_continuous_road():
    report = verify(TILES / RELEASE)
    assert report["tiles"] == list(OLD) == list(NEW) and len(NEW) == 10
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert set(report["routes"]) == {"wuhe-ruisui-north", "wuhe-ruisui-north-reverse"}
    assert all(x["crossings"] == 9 and x["length_m"] > 9480 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    assert sorted(report["bridges"]["names"]) == sorted(["紅葉溪橋", "舞鶴陸橋", "虎頭溪橋", "未命名橋"])


def test_only_roads_and_lists_change():
    allowed = {"manifest.json", "route.json", "route_reverse.json"}
    extra = {HERE: {"roads.json", "probes.json"}, THERE: {"roads.json"}}
    for tile, version in NEW.items():
        a, b = TILES / tile / OLD[tile], TILES / tile / version
        marker = {"assets.json"} if tile in (THERE, "tw121_288_2600") else set()  # 明確標示沒有擺場景
        assert {p.name for p in b.iterdir()} - {p.name for p in a.iterdir()} == marker
        assert {p.name for p in a.iterdir() if p.read_bytes() != (b / p.name).read_bytes()} == allowed | extra.get(tile, set())
        before, after = load(a / "manifest.json"), load(b / "manifest.json")
        assert after["unverified"] == before["unverified"] and after["derivation"] == before["derivation"]
        assert after["mileage_basis"].count(link.NOTE) == 1
        assert tile in (HERE, THERE) or after.get("linked_road") == before.get("linked_road")


@pytest.mark.parametrize("file, sign, count", [("route.json", 1, 6), ("route_reverse.json", -1, 5)])
def test_new_piece_is_smooth_and_one_way(file, sign, count):
    nodes, edges = {}, {}
    for tile in (HERE, THERE):
        data = load(TILES / tile / NEW[tile] / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    order = [edges[k] for k in load(TILES / HERE / NEW[HERE] / file)["ordered_edges"] if k in edges]
    fresh = [k for k, x in enumerate(order) if x["id"].startswith("wuhe-ruisui-north-link-")]
    assert len(fresh) == count and fresh == list(range(fresh[0], fresh[0] + count))
    part = order[fresh[0] - 5 : fresh[-1] + 6]
    assert all(x["to"] == y["from"] for x, y in zip(part, part[1:]))
    p = np.array([nodes[part[0]["from"]], *(nodes[x["to"]] for x in part)])
    step = np.diff(p, axis=0) * sign
    run = np.hypot(*step[:, :2].T)
    assert run.max() <= 1.5 and np.abs(step[:, 2] / run).max() < 0.03
    assert np.ptp(np.degrees(np.arctan2(step[:, 0], step[:, 1]))) < 1


def test_rebuild_is_identical(tmp_path):
    link.build(RECIPE, TILES, tmp_path / "out")
    built = [p for p in (tmp_path / "out").rglob("*") if p.is_file()]
    assert len(built) == 1 + sum(len(list((TILES / t / v).iterdir())) for t, v in NEW.items())
    assert all(p.read_bytes() == (TILES / p.relative_to(tmp_path / "out")).read_bytes() for p in built)
