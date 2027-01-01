"""沙布鐵橋與大南澳陸橋的修正版。需要區塊檔的項目在沒有檔案時明確略過。"""

import json
from pathlib import Path

import numpy as np
import pytest

from tir_gis import package, tiler
from tir_gis.verify import _terrain, verify

GIS = Path(__file__).resolve().parents[1]
TILES = GIS.parent / "tiles"
STEMS = {"fix_loop01_03": "loop01_03", "fix_loop17_02": "loop17_02"}


def load(path):
    return json.loads(path.read_text("utf-8"))


RECIPES = {k: tiler.read_recipe(GIS / "recipes" / f"{k}.json") for k in STEMS}
needed = [(t, r["version"]) for r in RECIPES.values() for t in r["tiles"]] + [(j["tile"], j["version"]) for r in RECIPES.values() for j in r["network"]["joins"]]
needs_tiles = pytest.mark.skipif(any(not (TILES / t / v / "manifest.json").is_file() for t, v in needed), reason="區塊檔不在本機，請先由設定檔產生")


@pytest.mark.parametrize("stem", STEMS)
def test_fix_keeps_tiles_sources_and_ends(stem):
    new, old = RECIPES[stem], tiler.read_recipe(GIS / "recipes" / f"{STEMS[stem]}.json")
    for key in ("release", "tiles", "dtm", "source_year"):
        assert new[key] == old[key]
    assert (old["version"], new["version"]) == ("0.1.0", "0.3.0")
    ends = lambda r: [(x["from"], x["to"]) for x in r["network"]["routes"]]
    assert ends(new) == ends(old)
    release = load(TILES / f"{new['release']}-{new['version']}.json")
    assert [x["path"] for x in release["manifests"]] == [f"{t}/0.3.0/manifest.json" for t in new["tiles"]]


def test_fix_states_what_is_assumed():
    assert "skip_bridges" in load(GIS / "recipes/loop01_03.json")["network"] and not RECIPES["fix_loop01_03"]["network"]["skip_bridges"]
    span = RECIPES["fix_loop17_02"]["network"]["spans"][0]
    assert span["name"] == "大南澳陸橋" and "推定" in span["reason"]


def heights(folder, order):
    nodes, edges = {}, {}
    for f in folder:
        data = load(f / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    return [edges[k] for k in order], np.array([nodes[edges[order[0]]["from"]], *(nodes[edges[k]["to"]] for k in order)], float)


@needs_tiles
@pytest.mark.parametrize("stem, bridge, length, steepest", [("fix_loop01_03", "沙布鐵橋", 990, 8), ("fix_loop17_02", "大南澳陸橋", 1400, 6.5)])
def test_both_ways_use_the_bridge_and_no_steep_ramp(stem, bridge, length, steepest):
    recipe = RECIPES[stem]
    verify(TILES / f"{recipe['release']}-0.3.0.json")
    folders = [TILES / t / "0.3.0" for t in recipe["tiles"]]
    for file in ("route.json", "route_reverse.json"):
        edges, line = heights(folders, load(folders[0] / file)["ordered_edges"])
        run = np.hypot(*np.diff(line[:, :2], axis=0).T)
        assert run[[x.get("bridge") == bridge for x in edges]].sum() > length
        assert np.abs(np.diff(line[:, 2]) / run).max() * 100 < steepest


@needs_tiles
@pytest.mark.parametrize("stem", STEMS)
def test_terrain_still_meets_the_neighbours(stem):
    recipe = RECIPES[stem]
    grid = lambda t, v: _terrain(TILES / t / v / "terrain.tif", *(int(x) * 1000 + d for x, d in zip(t.split("_")[1:], (0, 1000))), 1001)
    place = {t: tuple(map(int, t.split("_")[1:])) for t in recipe["tiles"]}
    seen = 0
    for item in recipe["network"]["joins"]:
        assert package.digest(TILES / item["tile"] / item["version"] / "manifest.json") == item["sha256"]
        e, n = map(int, item["tile"].split("_")[1:])
        for t, (x, y) in place.items():
            if (e - x, n - y) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                a, b = grid(t, "0.3.0"), grid(item["tile"], item["version"])
                mine, other = {(1, 0): (a[:, -1], b[:, 0]), (-1, 0): (a[:, 0], b[:, -1]), (0, 1): (a[-1], b[0]), (0, -1): (a[0], b[-1])}[e - x, n - y]
                assert np.array_equal(mine, other), (t, item["tile"])
                seen += 1
    assert seen
