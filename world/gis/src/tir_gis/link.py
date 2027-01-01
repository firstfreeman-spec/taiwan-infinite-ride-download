"""把兩組以上已交付的區塊接成一組：補上中間缺的道路、互列鄰格，另出新版。地形與擺放逐位元組沿用。"""

import json
import math
import re
import shutil
import tempfile
from pathlib import Path

import numpy as np

from . import package, scenery
from .crs import tile_id
from .scene import _Line, _terrain
from .verify import SHIFT, verify

SIZE = package.SIZE
ROUTES = ("route.json", "route_reverse.json")
SPACING = 1.0
NOTE = "本格的里程說明沿用"


class LinkError(ValueError):
    """兩組區塊無法接合。"""


def need(ok, message: str) -> None:
    if not ok:
        raise LinkError(message)


def _json(path: Path):
    return json.loads(path.read_text("utf-8"))


def read_recipe(path: Path) -> dict:
    data = _json(path)
    need(isinstance(data, dict) and data.keys() == {"release", "version", "max_gap_m", "parts"}, "接合設定檔欄位不符")
    need(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", str(data["release"])), "release 只可用小寫英數與連字號")
    need(isinstance(data["parts"], list) and len(data["parts"]) >= 2, "parts 至少兩組，依行車方向排列")
    for item in data["parts"]:
        need(item.keys() == {"release", "version", "sha256", "tile_version"}, "parts 欄位不符")
        need(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", str(item["release"])), "parts 的 release 無效")
    for value in (data["version"], *(x[k] for x in data["parts"] for k in ("version", "tile_version"))):
        need(re.fullmatch(r"\d+\.\d+\.\d+", str(value)), f"版本不是 SemVer：{value}")
    need(isinstance(data["max_gap_m"], (int, float)) and 0 < data["max_gap_m"] <= 20, "max_gap_m 須在 0 到 20 之間")
    return data


def _part(tiles: Path, item: dict, check: bool = True) -> dict:
    """讀取一組區塊。先核對清單摘要，再完整驗證，避免接上損壞的舊檔。"""
    path = tiles / f"{item['release']}-{item['version']}.json"
    need(path.is_file(), f"找不到清單：{path.name}")
    need(package.digest(path) == item["sha256"], f"清單摘要不符：{path.name}")
    if check:  # 中間步驟剛由已驗證的組接成，最後整組會再完整驗證
        verify(path)
    folders = [(tiles / x["path"]).parent for x in _json(path)["manifests"]]
    need(all(len(list(f.glob("route*.json"))) == 2 for f in folders), f"{path.name} 有岔路，尚不支援接合")
    roads = {f.parent.name: _json(f / "roads.json") for f in folders}
    nodes = {x["id"]: x["enh"] for r in roads.values() for x in r["nodes"]}
    edges = {x["id"]: x for r in roads.values() for x in r["edges"]}
    order = [_json(folders[0] / name)["ordered_edges"] for name in ROUTES]
    return {"item": item, "folders": {f.parent.name: f for f in folders}, "roads": roads, "nodes": nodes, "edges": edges, "order": order}


def bridge_gap(a: dict, b: dict, name: str, limit: float) -> list[dict]:
    """逐車道補上缺口。雙向共用節點時為一條，分隔道路為兩條，各自只有一個方向。

    每條含節點鏈（由前一組到後一組，含兩端既有節點）、正向邊與反向邊（各依行車順序）。
    """
    first, last = b["edges"][b["order"][0][0]], a["edges"][a["order"][0][-1]]
    leave, enter = a["edges"][a["order"][1][0]], b["edges"][b["order"][1][-1]]
    ends = [(last["to"], first["from"]), (leave["from"], enter["to"])]
    same = [x == y for x, y in zip(*ends)]
    need(all(same) or not any(same), "接合處一側共用節點、另一側分隔，不支援")
    need(not any("bridge" in x for x in (first, last, leave, enter)), "不支援在橋上接合")
    need(len({x["width_m"] for x in (first, last, leave, enter)}) == 1, "兩邊路寬不同")
    lanes = []
    for tag, (start, stop), kinds, speed in [("n", ends[0], "fr" if all(same) else "f", last["speed_mps"]), ("m", ends[1], "r", leave["speed_mps"])][: 1 if all(same) else 2]:
        p, q = np.array(a["nodes"][start], float), np.array(b["nodes"][stop], float)
        gap = math.dist(p[:2], q[:2])
        need(0 < gap <= limit, f"道路相隔 {gap:.2f} m，超過 {limit} m")
        need((q[:2] % SIZE == 0).any(), "後一組的起點不在格線上")
        count = max(1, round(gap / SPACING))
        middle = np.round(p + (q - p) * np.linspace(0, 1, count + 1)[1:-1, None], 3)
        chain = [{"id": start, "enh": a["nodes"][start]}, *({"id": f"{name}-link-{tag}-{k:03d}", "enh": x.tolist()} for k, x in enumerate(middle, 1)),
                 {"id": stop, "enh": b["nodes"][stop]}]
        make = lambda kind, k, x, y: {"id": f"{name}-link-{kind}-{k:03d}", "from": x["id"], "to": y["id"], "width_m": last["width_m"], "speed_mps": speed}
        pairs = list(enumerate(zip(chain, chain[1:])))
        lanes.append({"chain": chain, "ahead": [make("f", k, x, y) for k, (x, y) in pairs] if "f" in kinds else [],
                      "back": [make("r", k, y, x) for k, (x, y) in pairs][::-1] if "r" in kinds else []})
    return lanes


def _newer(new: str, old: str) -> bool:
    return [int(x) for x in new.split(".")] > [int(x) for x in old.split(".")]


def _surface(a: dict, b: dict, chain: list[dict], width: float) -> scenery.Track:
    """整條正向中線。延伸到後一組，跨界斷面的方向才會一致。"""
    path = lambda part: [part["edges"][part["order"][0][0]]["from"], *(part["edges"][k]["to"] for k in part["order"][0])]
    enh = np.array([*(a["nodes"][k] for k in path(a)), *(x["enh"] for x in chain[1:-1]), *(b["nodes"][k] for k in path(b)[:50])], float)
    mileage = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(enh[:, :2], axis=0).T))])
    return scenery.Track(_Line(enh, width, mileage))


def _paint(path: Path, chain: list[dict], width: float, west: int, south: int) -> None:
    """補上缺口處的路面與路肩分類，其餘格點不變。"""
    cover = _terrain(path).astype(np.uint8)
    n, e = np.mgrid[south : south + SIZE + 1, west : west + SIZE + 1]
    cells, a, b = np.stack([e, n], axis=-1), *(np.array(chain[k]["enh"][:2], float) for k in (0, -1))
    b = b + (b - a) / math.dist(a, b) * width  # 延伸過格線，邊界上的分類才完整
    t = np.clip(((cells - a) @ (b - a)) / ((b - a) @ (b - a)), 0, 1)
    far = np.hypot(*np.moveaxis(cells - a - t[..., None] * (b - a), -1, 0))
    cover[(far <= width / 2 + scenery.SHOULDER) & (cover != scenery.ASPHALT)] = scenery.GRAVEL
    cover[far <= width / 2] = scenery.ASPHALT
    package.write_landcover(path, cover, west, south + SIZE)


def _write(root: Path, tiles: Path, recipe: dict) -> Path:
    """依序接合。三組以上時，前面接好的一組放在暫存資料夾，再接下一組。"""
    items = recipe["parts"]
    origin, path = {}, None
    for item in items:
        file = tiles / f"{item['release']}-{item['version']}.json"
        need(file.is_file(), f"找不到清單：{file.name}")
        for x in _json(file)["manifests"]:
            tile = x["path"].split("/")[0]
            need(tile not in origin, "兩組有相同的格")
            origin[tile] = (item, (tiles / x["path"]).parent)
    with tempfile.TemporaryDirectory(prefix=".steps-", dir=root) as steps:
        done = _part(tiles, items[0])
        for k, item in enumerate(items[1:], 1):
            last = k == len(items) - 1
            out = root if last else Path(steps) / str(k)
            out.mkdir(exist_ok=True)
            step = recipe | {"release": recipe["release"] if last else f"{recipe['release']}-{k}"}
            path = _pair(out, step, [done, _part(tiles, item)], origin)
            if not last:
                done = _part(out, {"release": step["release"], "version": recipe["version"], "sha256": package.digest(path), "tile_version": None}, False)
    return path


def _pair(root: Path, recipe: dict, parts: list[dict], origin: dict) -> Path:
    """接合前後兩組。origin 為每格的來源組與資料夾，版號與沿用檔案都以它為準。"""
    name = recipe["release"]
    a, b = parts
    need(not a["folders"].keys() & b["folders"].keys(), "兩組有相同的格")
    versions = {t: origin[t][0]["tile_version"] for p in parts for t in p["folders"]}
    for tile, version in versions.items():
        need(_newer(version, origin[tile][1].name), f"{tile} 的新版號須大於 {origin[tile][1].name}，版本不可變")
    lanes = bridge_gap(a, b, name, recipe["max_gap_m"])
    ahead, back = ([x for lane in lanes for x in lane[k]] for k in ("ahead", "back"))
    place = {x["id"]: x for lane in lanes for x in lane["chain"]}
    where = {k: tile_id(*x["enh"][:2]) for k, x in place.items()}
    tails = {lane["chain"][-1]["id"] for lane in lanes}
    sides = [{where[k] for k in place if (k in tails) == end} for end in (False, True)]
    need(sides[0] <= a["folders"].keys() and sides[1] <= b["folders"].keys(), "缺口不在兩組的交界上")
    need(len(sides[0]) == 1 and len(sides[1]) == 1, "缺口跨越多格")
    (here,), (there,) = sides
    width = (ahead + back)[0]["width_m"]
    need(len(lanes) == 1 or not (a["folders"][here] / "road.glb").exists(), "已有路面模型的分隔道路尚不支援接合")
    routes = {
        ROUTES[0]: (name, a["order"][0] + [x["id"] for x in ahead] + b["order"][0]),
        ROUTES[1]: (f"{name}-reverse", b["order"][1] + [x["id"] for x in back] + a["order"][1]),
    }
    corner = {t: tuple(int(v) * SIZE for v in t.split("_")[1:]) for t in versions}
    manifests = []
    for part in parts:
        for tile, old in part["folders"].items():
            west, south = corner[tile]
            folder = root / tile / versions[tile]
            shutil.copytree(old, folder)
            before = _json(old / "manifest.json")
            (folder / "manifest.json").unlink()
            for file, (route_id, order) in routes.items():
                package.write_json(folder / file, {"route_id": route_id, "revision": 1, "ordered_edges": order, "loop": False})
            mine = [x for x in ahead + back if where[x["from"]] == tile]
            if mine:
                roads = part["roads"][tile]
                known = {x["id"] for x in roads["nodes"]}
                used = {x[k] for x in mine for k in ("from", "to")}
                package.write_json(folder / "roads.json", {"nodes": roads["nodes"] + [x for k, x in place.items() if k in used - known], "edges": roads["edges"] + mine})
            if tile == here:
                probes = _json(old / "probes.json")
                for lane in lanes:
                    e, n, h = lane["chain"][-1]["enh"]
                    probes.append({"name": f"crossing-{lane['chain'][-1]['id']}", "enh": [e, n, h],
                                   "ue_cm": [round(100 * (n - south), 3), round(100 * (e - west), 3), round(100 * h, 3)]})
                package.write_json(folder / "probes.json", probes)
                if (folder / "road.glb").exists():
                    (folder / "road.glb").write_bytes(scenery.road_mesh(_surface(a, b, lanes[0]["chain"], width), west, south, SIZE))
                    _paint(folder / "landcover.tif", lanes[0]["chain"], width, west, south)
            licenses = {x["path"]: x["license"] for x in before["files"]}
            if "assets.json" not in licenses:  # 明確標示本格沒有擺放場景，才能與已擺場景的格同組
                package.write_json(folder / "assets.json", {"assets": []})
                licenses["assets.json"] = "project-internal"
            source, first = origin[tile]
            known = {x["path"]: x["sha256"] for x in _json(first / "manifest.json")["files"]}
            links = [{"tile_id": other, "version": versions[other], "edge": side} for side, (x, y) in SHIFT.items()
                     for other in versions if corner[other] == (west + x, south + y)]
            meta = {k: v for k, v in before.items() if k not in ("files", "adjoins")} | {
                "version": versions[tile], "neighbors": links,
                "mileage_basis": before["mileage_basis"] if NOTE in before["mileage_basis"]  # 已接合過，仍以最初那一組為準
                else f"{before['mileage_basis']}。{NOTE} {part['item']['release']} {part['item']['version']}",
                "base": {"release": source["release"], "version": source["version"],
                         "unchanged": sorted(k for k, v in known.items() if package.digest(folder / k) == v)},
            }
            if tile in (here, there):
                facts = [{"length_m": round(math.dist(c[0]["enh"][:2], c[-1]["enh"][:2]), 3), "from_enh": c[0]["enh"], "to_enh": c[-1]["enh"],
                          "added_nodes": len(c) - 2} for c in (lane["chain"] for lane in lanes)]
                detail = facts[0] if len(lanes) == 1 else {"carriageways": [{"direction": x} | y for x, y in zip(("forward", "reverse"), facts)]}
                if "linked_road" in before:  # 同一格先前補過的另一側
                    meta["linked_road_earlier"] = [*before.get("linked_road_earlier", []), before["linked_road"]]
                meta["linked_road"] = {"tile_id": there if tile == here else here} | detail | {"method": "兩端既有節點之間直線內插"}
            sha = package.write_manifest(folder, meta, licenses)
            manifests.append({"path": f"{tile}/{versions[tile]}/manifest.json", "sha256": sha})
    path = root / f"{name}-{recipe['version']}.json"
    package.write_json(path, {"release": name, "version": recipe["version"], "status": "candidate", "manifests": manifests})
    return path


def build(recipe_path: Path, tiles: Path, out: Path) -> dict:
    """在暫存資料夾產生並驗證，全部合格才移到 out。已有同版本時拒絕覆寫。"""
    recipe = read_recipe(recipe_path)
    out.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".link-", dir=out))
    try:
        release = _write(staging, tiles, recipe)
        report = verify(release)
        moves = [(p, out / p.relative_to(staging)) for p in [*staging.glob("tw121_*/*"), release]]
        for _, target in moves:
            if target.exists():
                raise FileExistsError(f"{target} 已存在，版本不可變")
        for source, target in moves:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
    finally:
        shutil.rmtree(staging)
    return report
