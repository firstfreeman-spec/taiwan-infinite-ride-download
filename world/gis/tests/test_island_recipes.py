"""環島連續切格的設定檔與交付套件：花蓮、臺東（south、north）與其餘縣市（loop）。不需要真實圖資。

區塊檔約 6 GB，未放進儲存庫。沒有區塊檔時只核對設定檔與清單，其餘明確標為略過。
"""

import json
import os
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from tir_gis import package, tiler
from tir_gis.verify import HEIGHT_LIMIT, NORMAL_LIMIT, _seam, _terrain, verify

HERE = Path(__file__).resolve()
TILES = HERE.parents[2] / "tiles"
FIRST = {"south": 6, "north": 5}  # 更早的批次各有自己的測試


def number(path):
    """(路線, 順序)。loop03_07 為第 3 段第 7 批，各段首尾相接。"""
    lane = re.fullmatch(r"loop(\d\d)_(\d\d)", path.stem)
    if lane:
        return "loop", int(lane[1]) * 100 + int(lane[2])
    found = re.fullmatch(r"(south|north)_(\d+)", path.stem)
    return found and int(found[2]) >= FIRST[found[1]] and (found[1], int(found[2]))


RECIPES = {p.stem: p for p in sorted(HERE.parents[1].joinpath("recipes").glob("*.json")) if number(p)}
MISSING = [k for k, p in RECIPES.items() if any(not (TILES / t / "0.1.0/manifest.json").is_file() for t in json.loads(p.read_text("utf-8"))["tiles"])]
needs_tiles = pytest.mark.skipif(bool(MISSING), reason=f"{len(MISSING)} 批的區塊檔不在本機，請先由設定檔產生")
WORKERS = min(6, os.cpu_count() or 1)


def load(path):
    return json.loads(path.read_text("utf-8"))


def check(stem):
    """在子程序執行：完整驗證一批，並比對設定檔。回傳不合之處。"""
    recipe, bad = tiler.read_recipe(RECIPES[stem]), []
    name = recipe["release"]
    report = verify(TILES / f"{name}-{recipe['version']}.json")
    if sorted(report["tiles"]) != sorted(recipe["tiles"]) or report["seam_height_m"] or report["seam_normal_deg"]:
        bad.append("區塊或格間接縫不符")
    lengths = [x["length_m"] for x in report["routes"].values()]
    if len(lengths) != 2 or max(lengths) - min(lengths) > 0.05 * max(lengths) + 30:
        bad.append(f"兩向長度不符 {lengths}")
    for tile in recipe["tiles"]:
        data = load(TILES / tile / recipe["version"] / "manifest.json")
        if data["synthetic"] or data["unverified"] != recipe["unverified"] or not data["unverified"]:
            bad.append(f"{tile} 來源說明不符")
        dates = {x["sheet"] for x in data["derivation"].get("dtm_other_years", [])}
        if dates != {x["sheet"] for x in recipe["dtm"]["other_years"]}:
            bad.append(f"{tile} 其他年份圖幅未記錄")
    for item in recipe["network"]["joins"]:
        if package.digest(TILES / item["tile"] / item["version"] / "manifest.json") != item["sha256"]:
            bad.append(f"接合對象已改變 {item['tile']}")
    return bad


def read(tile, version):
    folder = TILES / tile / version
    west, south = (int(x) * 1000 for x in tile.split("_")[1:])
    return {"manifest": load(folder / "manifest.json"), "main": _terrain(folder / "terrain.tif", west, south + 1000, 1001), "ring": _terrain(folder / "terrain_ring.tif", west - 1, south + 1001, 1003)}


def seam(pair):
    (a, va), (b, vb), side = pair
    found = _seam(read(a, va), read(b, vb), side)
    return a, b, found["height_m"], found["normal_deg"]


@pytest.fixture(scope="module")
def pool():
    with ProcessPoolExecutor(WORKERS) as workers:
        yield workers


def test_recipes_and_release_lists_agree():
    """不需要區塊檔：清單與設定檔的格子相同、不重複，接合對象的摘要與清單一致。"""
    known, joins = {}, []
    for path in RECIPES.values():
        recipe = tiler.read_recipe(path)
        release = load(TILES / f"{recipe['release']}-{recipe['version']}.json")
        assert release["release"] == recipe["release"] and release["status"] == "candidate"
        for item in release["manifests"]:
            assert item["path"] not in known
            known[item["path"]] = item["sha256"]
        assert sorted(x["path"].split("/")[0] for x in release["manifests"]) == sorted(recipe["tiles"])
        joins += recipe["network"]["joins"]
    inside = [x for x in joins if f"{x['tile']}/{x['version']}/manifest.json" in known]
    assert len(inside) > len(RECIPES)
    assert all(known[f"{x['tile']}/{x['version']}/manifest.json"] == x["sha256"] for x in inside)


@needs_tiles
def test_every_batch_passes_and_matches_its_recipe(pool):
    assert RECIPES
    assert {k: v for k, v in zip(RECIPES, pool.map(check, RECIPES)) if v} == {}


@needs_tiles
def test_neighbouring_batches_share_the_same_terrain(pool):
    version, owner = {}, {}
    for stem, path in RECIPES.items():
        recipe = load(path)
        for tile in recipe["tiles"]:
            assert tile not in owner, f"{tile} 重複切格"
            assert version.get(tile, recipe["version"]) == recipe["version"], f"{tile} 接合版本不符"  # 各段平行產生，可能先被別批列為接合對象
            version[tile], owner[tile] = recipe["version"], stem
        for item in recipe["network"]["joins"]:
            version.setdefault(item["tile"], item["version"])
    pairs = []
    for tile in owner:
        e, n = (int(x) for x in tile.split("_")[1:])
        for side, other in (("east", f"tw121_{e + 1}_{n}"), ("north", f"tw121_{e}_{n + 1}"), ("west", f"tw121_{e - 1}_{n}"), ("south", f"tw121_{e}_{n - 1}")):
            if other in version and owner.get(other) != owner[tile]:
                pairs.append(((tile, version[tile]), (other, version[other]), side))
    assert len(pairs) >= len(RECIPES)
    assert [x for x in pool.map(seam, pairs, chunksize=4) if x[2] > HEIGHT_LIMIT or x[3] > NORMAL_LIMIT] == []


def ends(stem):
    """主方向路線頭尾各兩點。"""
    recipe = load(RECIPES[stem])
    nodes, edges = {}, {}
    for tile in recipe["tiles"]:
        data = load(TILES / tile / recipe["version"] / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    out = []
    for file in ("route.json", "route_reverse.json"):
        order = load(TILES / recipe["tiles"][0] / recipe["version"] / file)["ordered_edges"]
        line = np.array([nodes[edges[order[0]]["from"]], *(nodes[edges[k]["to"]] for k in order)])
        s = np.r_[0, np.hypot(*np.diff(line[:, :2], axis=0).T).cumsum()]
        out.append((line[0], line[np.searchsorted(s, 3)], line[np.searchsorted(s, s[-1] - 3) - 1], line[-1]))
    return out


@needs_tiles
def test_roads_line_up_between_batches(pool):
    """道路接頭尚未補上，但缺口要短、方向與高度要接得上。"""
    order = sorted(RECIPES, key=lambda k: number(RECIPES[k]))
    found = dict(zip(order, pool.map(ends, order)))
    bad = []
    for a, b in zip(order, order[1:]):
        if number(RECIPES[a])[0] != number(RECIPES[b])[0]:
            continue
        for before, after in ((found[a][0], found[b][0]), (found[b][1], found[a][1])):
            step = after[0] - before[3]
            gap = float(np.hypot(*step[:2]))
            turn = max(abs((np.degrees(np.arctan2(*step[:2]) - np.arctan2(*d[:2])) + 180) % 360 - 180) for d in (before[3] - before[2], after[1] - after[0]))
            if not (5 < gap < 60 and abs(step[2]) < 0.12 * gap + 0.1 and turn < 60):
                bad.append((a, b, round(gap, 1), round(float(step[2]), 2), round(float(turn), 1)))
    assert bad == []
