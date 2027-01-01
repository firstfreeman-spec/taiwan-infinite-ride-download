"""把環島各批的道路接起來。每批把自己的道路延伸到格線，相鄰兩批在格線上共用同一點，各批仍可單獨載入與驗證。

地形逐位元組沿用。輸出每批的新版，以及依順時針列出各批的環線索引。
"""

import json
import math
import os
import re
import shutil
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

from . import glb, package, scenery
from .crs import tile_id
from .link import NOTE, SIZE, _json, _newer, _paint
from .scene import _Line
from .verify import SHIFT, TANGENT_LIMIT, _angles, verify

ROUTES = ("route.json", "route_reverse.json")
SPACINGS = (1.0, 0.5, 0.25, 0.15, 0.1)
MAX_GAP = 45.0
TURN = 0.9 * TANGENT_LIMIT


class RingError(ValueError):
    """環線無法接合。"""


def need(ok, message: str) -> None:
    if not ok:
        raise RingError(message)


def read_recipe(path: Path) -> dict:
    """parts 依順時針排列，頭尾相接。ahead 為順時針方向的路線檔。"""
    data = _json(path)
    need(isinstance(data, dict) and data.keys() - {"previous"} == {"release", "version", "parts"}, "環線設定檔欄位不符")
    before = data.setdefault("previous", None)  # 舊索引。接頭沒有改變的批次直接沿用
    need(before is None or before.keys() == {"version", "sha256"} and _newer(data["version"], before["version"]), "previous 須為較舊的索引版本與摘要")
    need(isinstance(data["parts"], list) and len(data["parts"]) >= 3, "parts 至少三批")
    for item in data["parts"]:
        need(item.keys() == {"release", "version", "sha256", "new_version", "tile_version", "ahead"}, "parts 欄位不符")
        need(item["ahead"] in ROUTES, "ahead 須為 route.json 或 route_reverse.json")
        need(_newer(item["new_version"], item["version"]), f"{item['release']} 的新版號須大於 {item['version']}，版本不可變")
    for name in (data["release"], *(x["release"] for x in data["parts"])):
        need(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", str(name)), f"release 無效：{name}")
    for value in (data["version"], *(x[k] for x in data["parts"] for k in ("version", "new_version", "tile_version"))):
        need(re.fullmatch(r"\d+\.\d+\.\d+", str(value)), f"版本不是 SemVer：{value}")
    need(len({x["release"] for x in data["parts"]}) == len(data["parts"]), "同一批重複列出")
    return data


def _part(tiles: Path, item: dict) -> dict:
    path = tiles / f"{item['release']}-{item['version']}.json"
    need(path.is_file(), f"找不到清單：{path.name}")
    need(package.digest(path) == item["sha256"], f"清單摘要不符：{path.name}")
    folders = {}
    for x in _json(path)["manifests"]:
        file = tiles / x["path"]
        need(file.is_file() and package.digest(file) == x["sha256"], f"區塊不在本機或摘要不符：{x['path']}")
        folders[file.parent.parent.name] = file.parent
    roads = {t: _json(f / "roads.json") for t, f in folders.items()}
    first = next(iter(folders.values()))
    files = (item["ahead"], next(x for x in ROUTES if x != item["ahead"]))
    return {
        "item": item, "folders": folders, "roads": roads, "files": files, "routes": [_json(first / x) for x in files],
        "nodes": {x["id"]: x["enh"] for r in roads.values() for x in r["nodes"]},
        "edges": {x["id"]: x for r in roads.values() for x in r["edges"]},
    }


def _ends(tiles: Path, item: dict) -> dict:
    """一批兩個方向的頭尾，供計算接頭。"""
    part = _part(tiles, item)
    out = []
    for route in part["routes"]:
        first, last = (part["edges"][route["ordered_edges"][k]] for k in (0, -1))
        need(not any(k in x for x in (first, last) for k in ("bridge", "tunnel")), f"{item['release']} 的端點在橋上或隧道內")
        point = lambda key: {"id": key, "enh": part["nodes"][key]}
        out.append({"start": (point(first["from"]), point(first["to"])), "stop": (point(last["from"]), point(last["to"])), "width_m": first["width_m"]})
        need(first["width_m"] == last["width_m"], f"{item['release']} 頭尾路寬不同")
    return {"tiles": sorted(part["folders"]), "ways": out}


def _curve(p0, p1, t0, t1) -> np.ndarray:
    """兩端方向與坡度都相符的三次曲線，密集取點。"""
    size, u = math.dist(p0[:2], p1[:2]), np.linspace(0, 1, 4001)[:, None]
    return (2 * u**3 - 3 * u**2 + 1) * p0 + (u**3 - 2 * u**2 + u) * t0 * size + (3 * u**2 - 2 * u**3) * p1 + (u**3 - u**2) * t1 * size


def bridge(before: tuple, after: tuple, limit: float = MAX_GAP) -> np.ndarray:
    """由前一批最後一段接到後一批第一段。回傳含兩端的節點，跨格線處必有節點。"""
    p00, p0, p1, p11 = (np.array(x["enh"], float) for x in (*before, *after))
    gap = math.dist(p0[:2], p1[:2])
    need(0 < gap <= limit, f"道路相隔 {gap:.2f} m，超過 {limit} m")
    unit = lambda v: v / np.hypot(*v[:2])
    line = _curve(p0, p1, unit(p0 - p00), unit(p11 - p1))
    s = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(line[:, :2], axis=0).T))])
    marks = []
    for axis in (0, 1):
        cell = np.floor(line[:, axis] / SIZE)
        for k in np.flatnonzero(np.diff(cell)):
            wall = max(cell[k], cell[k + 1]) * SIZE
            t = (wall - line[k, axis]) / (line[k + 1, axis] - line[k, axis])
            marks.append((float(s[k] + t * (s[k + 1] - s[k])), axis, wall))
    marks = sorted(m for m in marks if 0.001 < m[0] < s[-1] - 0.001)  # 端點本身已在格線上時不再加點
    need(marks, "缺口沒有跨過格線")
    stops = [0.0, *(m[0] for m in marks), float(s[-1])]
    turn = math.inf
    for spacing in SPACINGS:
        rows, fixed = [0.0], {}
        for k, (a, b) in enumerate(zip(stops, stops[1:])):
            rows += np.linspace(a, b, max(1, round((b - a) / spacing)) + 1)[1:].tolist()
            if k < len(marks):
                fixed[len(rows) - 1] = marks[k][1:]
        points = np.stack([np.interp(rows, s, line[:, k]) for k in range(3)], axis=1).round(5)
        for k, (axis, wall) in fixed.items():
            points[k, axis] = wall
        points[0], points[-1] = p0, p1
        v = np.diff(np.vstack([p00, points, p11]), axis=0)
        turn = float(_angles(v[:-1], v[1:]).max())
        if turn <= TURN:
            return points
    raise RingError(f"接頭轉角 {turn:.2f}° 過大，位置 {p0[:2].tolist()}")


def _tile_of(a, b, own: set) -> str:
    """邊所屬的格。起點在格線上而該格屬於別批時，改看中點。"""
    start = tile_id(*a[:2])
    return start if start in own else tile_id(*((np.array(a) + b) / 2)[:2])


def joint(a: dict, b: dict, x: dict, y: dict) -> list[dict]:
    """a、b 為前後兩批的設定，x、y 為其端點。回傳各車道：順時針與逆時針共用中線時一條，否則兩條。"""
    name, lanes = f"join-{a['release']}-{b['release']}", []
    same = [x["ways"][0]["stop"][1]["id"] == x["ways"][1]["start"][0]["id"], y["ways"][0]["start"][0]["id"] == y["ways"][1]["stop"][1]["id"]]
    need(same[0] == same[1], f"{name} 一側共用中線、另一側分隔，不支援")
    pair = [("f", x["ways"][0]["stop"], y["ways"][0]["start"], x, y)] + ([] if same[0] else [("r", y["ways"][1]["stop"], x["ways"][1]["start"], y, x)])
    need(len({w["width_m"] for e in (x, y) for w in e["ways"]}) == 1, f"{name} 兩邊路寬不同")
    for tag, before, after, first, second in pair:
        points = bridge(before, after)
        ids = [before[1]["id"], *(f"{name}-{tag}{k:03d}" for k in range(1, len(points) - 1)), after[0]["id"]]
        nodes = [before[1], *({"id": i, "enh": p.tolist()} for i, p in zip(ids[1:-1], points[1:-1])), after[0]]
        middle = [tile_id(*((p + q) / 2)[:2]) for p, q in zip(points, points[1:])]
        need(all((t in first["tiles"]) != (t in second["tiles"]) for t in middle), f"{name} 經過兩批以外的格")
        cut = sum(t in first["tiles"] for t in middle)
        need(0 < cut < len(middle) and all(t in first["tiles"] for t in middle[:cut]), f"{name} 在兩批之間來回")
        lanes.append({"tag": tag, "nodes": nodes, "cut": cut, "both": same[0]})
    return lanes


def _pieces(k: int, count: int, joints: list) -> dict:
    """第 k 批要補的四段：順時針的頭尾、逆時針的頭尾。節點依行車順序。"""
    before, after = joints[k - 1], joints[k]
    head = lambda lane: lane["nodes"][: lane["cut"] + 1]
    tail = lambda lane: lane["nodes"][lane["cut"] :]
    return {
        (0, "start"): tail(before[0]), (0, "stop"): head(after[0]),
        (1, "stop"): tail(before[0])[::-1] if before[0]["both"] else head(before[1]),
        (1, "start"): head(after[0])[::-1] if after[0]["both"] else tail(after[1]),
    }


def _copy(source: Path, target: Path) -> None:
    """未改動的檔案用硬連結，不佔空間。跨磁碟時改為複製。"""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _same(args: tuple) -> bool:
    """既有新版的接頭是否與這次算出的完全相同。"""
    tiles, item, entry, pieces = args
    file = tiles / f"{item['release']}-{item['new_version']}.json"
    if entry is None or entry["version"] != item["new_version"] or not file.is_file() or package.digest(file) != entry["sha256"]:
        return False
    nodes = {}
    for x in _json(file)["manifests"]:
        path = tiles / x["path"]
        need(path.is_file() and package.digest(path) == x["sha256"], f"區塊不在本機或摘要不符：{x['path']}")
        base = _json(path).get("base", {})
        need(base.get("version") == item["version"], f"{file.name} 不是由 {item['version']} 產生")
        nodes |= {n["id"]: n["enh"] for n in _json(path.parent / "roads.json")["nodes"]}
    return all(nodes.get(n["id"]) == n["enh"] for chain in pieces.values() for n in chain)


def _build(args: tuple) -> tuple[str, dict]:
    """產生並驗證一批的新版。回傳清單檔名與索引用的資料。"""
    root, tiles, item, pieces, others = args
    part = _part(tiles, item)
    own, version = set(part["folders"]), item["tile_version"]
    for tile, old in part["folders"].items():
        need(_newer(version, old.name), f"{tile} 的新版號須大於 {old.name}，版本不可變")
    more = {t: {"nodes": {}, "edges": []} for t in own}
    orders = [list(r["ordered_edges"]) for r in part["routes"]]
    meets, touched = [], {}
    for (way, side), nodes in pieces.items():
        made, beside = [], part["edges"][part["routes"][way]["ordered_edges"][0 if side == "start" else -1]]
        for a, b in zip(nodes, nodes[1:]):
            tile = _tile_of(a["enh"], b["enh"], own)
            need(tile in own, f"{item['release']} 補的道路超出本批")
            edge = {"id": f"{a['id']}-to-{b['id']}", "from": a["id"], "to": b["id"], "width_m": beside["width_m"], "speed_mps": beside["speed_mps"]}
            made.append(edge["id"])
            more[tile]["edges"].append(edge)
            more[tile]["nodes"] |= {a["id"]: a["enh"], b["id"]: b["enh"]}
        orders[way] = made + orders[way] if side == "start" else orders[way] + made
        k = 0 if side == "start" else -1
        meet, near = nodes[k], nodes[1 if side == "start" else -2]
        tile = tile_id(*((np.array(meet["enh"]) + near["enh"]) / 2)[:2])
        line = np.array([x["enh"] for x in nodes], float)
        meets.append({"tile": tile, "node": meet["id"], "enh": meet["enh"], "direction": ("clockwise", "counterclockwise")[way], "side": side,
                      "with": others[side if way == 0 else {"start": "stop", "stop": "start"}[side]], "length_m": round(float(np.hypot(*np.diff(line[:, :2], axis=0).T).sum()), 3)})
        touched.setdefault(tile, []).append((way, side, nodes))
    manifests = []
    corner = {t: tuple(int(v) * SIZE for v in t.split("_")[1:]) for t in own}
    for tile, old in part["folders"].items():
        west, south = corner[tile]
        folder = root / tile / version
        folder.mkdir(parents=True)
        before = _json(old / "manifest.json")
        rewrite = {*ROUTES} | ({"roads.json"} if more[tile]["edges"] else set()) | ({"probes.json"} if tile in touched else set())
        dressed = tile in touched and (old / "road.glb").exists()
        rewrite |= {"road.glb", "landcover.tif"} if dressed else set()
        for x in before["files"]:
            if x["path"] not in rewrite:
                _copy(old / x["path"], folder / x["path"])
        for file, route, order in zip(part["files"], part["routes"], orders):
            package.write_json(folder / file, route | {"ordered_edges": order})
        if more[tile]["edges"]:
            roads = part["roads"][tile]
            known = {x["id"] for x in roads["nodes"]}
            package.write_json(folder / "roads.json", {"nodes": roads["nodes"] + [{"id": k, "enh": v} for k, v in more[tile]["nodes"].items() if k not in known], "edges": roads["edges"] + more[tile]["edges"]})
        if tile in touched:
            probes, seen = _json(old / "probes.json"), set()
            for m in (m for m in meets if m["tile"] == tile and not (m["node"] in seen or seen.add(m["node"]))):
                e, n, h = m["enh"]
                probes.append({"name": f"meet-{m['node']}", "enh": [e, n, h], "ue_cm": [round(100 * (n - south), 3), round(100 * (e - west), 3), round(100 * h, 3)]})
            package.write_json(folder / "probes.json", probes)
        if dressed:
            _redraw(part, folder, old, touched[tile], beside["width_m"], west, south)
        known = {x["path"]: x["sha256"] for x in before["files"]}
        meta = {k: v for k, v in before.items() if k not in ("files", "adjoins")} | {
            "version": version,
            "neighbors": [{"tile_id": o, "version": version, "edge": side} for side, (dx, dy) in SHIFT.items() for o in own if corner[o] == (west + dx, south + dy)],
            "mileage_basis": before["mileage_basis"] if NOTE in before["mileage_basis"] else f"{before['mileage_basis']}。{NOTE} {item['release']} {item['version']}",
            "base": {"release": item["release"], "version": item["version"], "unchanged": sorted(k for k, v in known.items() if package.digest(folder / k) == v)},
        }
        here = [{k: v for k, v in m.items() if k != "tile"} for m in meets if m["tile"] == tile]
        if here:
            meta["joined_road"] = {"method": "兩端方向與坡度相符的三次曲線，止於格線", "ends": here}
        sha = package.write_manifest(folder, meta, {x["path"]: x["license"] for x in before["files"]})
        manifests.append({"path": f"{tile}/{version}/manifest.json", "sha256": sha})
    path = root / f"{item['release']}-{item['new_version']}.json"
    package.write_json(path, {"release": item["release"], "version": item["new_version"], "status": "candidate", "manifests": manifests})
    report = verify(path)
    ways = {}
    for way, (file, route, key) in enumerate(zip(part["files"], part["routes"], ("clockwise", "counterclockwise"))):
        ends = {m["side"]: m for m in meets if m["direction"] == key}
        ways[key] = {"file": file, "route_id": route["route_id"], "from": {k: ends["start"][k] for k in ("node", "enh")}, "to": {k: ends["stop"][k] for k in ("node", "enh")},
                     "length_m": report["routes"][route["route_id"]]["length_m"], "added_m": round(sum(m["length_m"] for m in ends.values()), 3)}
    return path.name, {"release": item["release"], "version": item["new_version"], "sha256": package.digest(path), "tiles": len(own), **ways}


def _redraw(part: dict, folder: Path, old: Path, ends: list, width: float, west: int, south: int) -> None:
    """已擺場景的格：路面模型與地表分類延伸到格線。只支援共用中線。"""
    need({way for way, _, _ in ends} == {0, 1} and len({n["id"] for _, _, nodes in ends for n in nodes}) == len(ends[0][2]), "已有路面模型的分隔道路尚不支援接合")
    way, side, nodes = next(x for x in ends if x[0] == part["files"].index("route.json"))
    order = part["routes"][way]["ordered_edges"]
    path = [part["nodes"][part["edges"][order[0]]["from"]], *(part["nodes"][part["edges"][k]["to"]] for k in order)]
    chain = [x["enh"] for x in nodes]
    # 跨界斷面要有完整方向，因此沿同方向多延伸一個路寬
    grow = lambda a, b: (np.array(b) + (np.array(b) - a) / math.dist(a[:2], b[:2]) * width).tolist()
    line = [grow(chain[1], chain[0]), *chain[:-1], *path] if side == "start" else [*path, *chain[1:], grow(chain[-2], chain[-1])]
    enh = np.array(line, float)
    mileage = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(enh[:, :2], axis=0).T))])
    mesh = scenery.road_mesh(scenery.Track(_Line(enh, width, mileage)), west, south, SIZE)
    meet = 1 if side == "start" else len(line) - 2
    (folder / "road.glb").write_bytes(glb.pack("road", [_trim(x, enh[meet], enh[meet + 1] - enh[meet], west, south) for x in glb.read(mesh)]))
    shutil.copyfile(old / "landcover.tif", folder / "landcover.tif")
    for a, b in zip(nodes, nodes[1:]):
        _paint(folder / "landcover.tif", [a, b], width, west, south)


def _trim(part: glb.Part, meet: np.ndarray, ahead: np.ndarray, west: int, south: int) -> glb.Part:
    """道路斜交格線時，把最後一個斷面沿道路方向移到格線上，高度依坡度修正。"""
    ahead = ahead / np.hypot(*ahead[:2])
    axis = 0 if meet[0] % SIZE == 0 else 1
    p = part.positions.astype(float)
    en = np.stack([p[:, 0] + west, south - p[:, 2]], axis=1)
    last = np.abs((en - meet[:2]) @ ahead[:2]) < 0.002
    move = np.where(last, (meet[axis] - en[:, axis]) / ahead[axis], 0.0)
    need(np.abs(move).max(initial=0.0) < 0.9, "道路與格線夾角太小，路面模型無法切齊")
    p += move[:, None] * [ahead[0], ahead[2], -ahead[1]]
    return replace(part, positions=p.astype("<f4"))


def check_index(path: Path, tiles: tuple = ()) -> dict:
    """核對環線索引：各批清單摘要相符，兩個方向首尾相接並閉合。tiles 為放區塊的目錄，給定時另查區塊內的路線與接點轉角。"""
    data, root = _json(path), path.parent
    parts = data["parts"]
    for x in parts:
        file = root / f"{x['release']}-{x['version']}.json"
        need(file.is_file() and package.digest(file) == x["sha256"], f"清單摘要不符：{file.name}")
    report, turns = {"parts": len(parts), "tiles": sum(x["tiles"] for x in parts)}, []
    for key, step in (("clockwise", 1), ("counterclockwise", -1)):
        ring = parts[::step]
        for a, b in zip(ring, [*ring[1:], ring[0]]):
            need(a[key]["to"] == b[key]["from"], f"{key} 斷路：{a['release']} → {b['release']}")
        report[f"{key}_m"] = round(sum(x[key]["length_m"] for x in parts), 1)
        if tiles:
            ends = [_way_ends(tiles, x, key) for x in ring]
            for a, b, x in zip(ends, [*ends[1:], ends[0]], ring):
                need(a[3] == x[key]["to"], f"{x['release']} 的路線終點與索引不符")
                v = np.array([np.subtract(q, p) for p, q in (a[1], b[0])])
                turns.append((float(_angles(v[:1], v[1:])[0]), x["release"]))
    if turns:
        worst = max(turns)
        need(worst[0] <= TANGENT_LIMIT, f"接點轉角 {worst[0]:.2f}° 過大：{worst[1]}")
        report["max_joint_tangent_deg"] = round(worst[0], 4)
    return report


def _way_ends(tiles: tuple, item: dict, key: str) -> tuple:
    root = next(x for x in tiles if (x / f"{item['release']}-{item['version']}.json").is_file())
    listed = _json(root / f"{item['release']}-{item['version']}.json")["manifests"]
    folders = [next(r / x["path"] for r in tiles if (r / x["path"]).is_file()).parent for x in listed]
    order = _json(folders[0] / item[key]["file"])["ordered_edges"]
    nodes, edges = {}, {}
    for f in folders:
        data = _json(f / "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"] if x["id"] in (order[0], order[-1])}
    first, last = edges[order[0]], edges[order[-1]]
    pair = lambda x: (nodes[x["from"]], nodes[x["to"]])
    return pair(first), pair(last), first["from"], {"node": last["to"], "enh": nodes[last["to"]]}


def build(recipe_path: Path, tiles: Path, out: Path, workers: int = 4) -> dict:
    """全部批次在暫存資料夾產生並驗證，合格才移到 out。已有同版本時拒絕覆寫。"""
    recipe = read_recipe(recipe_path)
    items = recipe["parts"]
    out.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".ring-", dir=out))
    try:
        with ProcessPoolExecutor(workers) as pool:
            ends = list(pool.map(_ends, [tiles] * len(items), items, chunksize=2))
            owner = [t for x in ends for t in x["tiles"]]
            need(len(owner) == len(set(owner)), "兩批有相同的格")
            joints = [joint(a, b, x, y) for a, b, x, y in zip(items, [*items[1:], items[0]], ends, [*ends[1:], ends[0]])]
            jobs = [(staging, tiles, item, _pieces(k, len(items), joints), {"start": items[k - 1]["release"], "stop": items[(k + 1) % len(items)]["release"]}) for k, item in enumerate(items)]
            known = {}
            if recipe["previous"]:
                old = tiles / f"{recipe['release']}-{recipe['previous']['version']}.json"
                need(old.is_file() and package.digest(old) == recipe["previous"]["sha256"], f"舊索引摘要不符：{old.name}")
                known = {x["release"]: x for x in _json(old)["parts"]}
            keep = list(pool.map(_same, [(tiles, item, known.get(item["release"]), job[3]) for item, job in zip(items, jobs)], chunksize=4))
            fresh = iter(list(pool.map(_build, [job for job, same in zip(jobs, keep) if not same])))
            made = [(None, known[item["release"]]) if same else next(fresh) for item, same in zip(items, keep)]
        index = staging / f"{recipe['release']}-{recipe['version']}.json"
        package.write_json(index, {"ring": recipe["release"], "version": recipe["version"], "status": "candidate", "parts": [x for _, x in made]})
        for item, same in zip(items, keep):  # 沿用的批次只供核對，不再輸出
            if same:
                _copy(tiles / f"{item['release']}-{item['new_version']}.json", staging / f"{item['release']}-{item['new_version']}.json")
        report = check_index(index, (staging, tiles)) | {"rebuilt": [i["release"] for i, same in zip(items, keep) if not same]}
        for item, same in zip(items, keep):
            if same:
                (staging / f"{item['release']}-{item['new_version']}.json").unlink()
        moves = [(p, out / p.relative_to(staging)) for p in [*staging.glob("tw121_*/*"), *staging.glob("*.json")]]
        for _, target in moves:
            if target.exists():
                raise FileExistsError(f"{target} 已存在，版本不可變")
        for source, target in moves:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
    finally:
        shutil.rmtree(staging)
    return report