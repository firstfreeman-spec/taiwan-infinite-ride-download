"""實景切格：由設定檔、20 m DTM 與官方道路中線產生相鄰區塊。"""

import json
import math
import re
import shutil
import tempfile
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from . import dtm, network, package, road, road_source, terrain
from .crs import tile_id
from .verify import HEIGHT_LIMIT, NORMAL_LIMIT, _load, _manifest, _seam, _terrain, verify

SIZE = package.SIZE
EDGE = 40  # 三次內插在緩衝外圈需要的來源格點
SHOULDER = 1.5
MILEAGE_BASIS = "EPSG:3826 投影距離，由路線進入套件處起算，不是官方里程"
SOURCE = {"title": str, "url": str, "license": str, "attribution": str, "sha256": (str, dict)}
SHAPE = {
    "release": str, "version": str, "source_year": int, "tiles": list, "buffer_m": int, "unverified": list,
    "dtm": {**SOURCE, "sheets": list, "sha256": dict},
    "road": {**SOURCE, "sha256": str, "number": str, "heading": str, "width_m": (int, float), "speed_mps": (int, float),
             "spacing_m": (int, float), "smooth_half_window_m": int, "max_offset_m": (int, float), "profile_half_window_m": int},
}


NETWORK = {"snap_m": (int, float), "bridge_anchor_m": (int, float), "deck_thickness_m": (int, float), "routes": list}
ROUTE = {"id": str, "from": list, "to": list, "via": list}
JOIN = {"tile": str, "version": str, "sha256": str, "terrain_only": bool}
SPAN = {"name": str, "from": list, "to": list, "reason": str}
OTHER_DATUM = {"sheet": str, "datum": str, "reason": str}
OTHER_YEAR = {"sheet": str, "date": str, "reason": str}
LINK = {"from": list, "to": list, "reason": str}
UNITE = {"from": list, "to": list, "taper_m": (int, float), "reason": str}
EASE = {"at": list, "radius_m": (int, float), "half_m": int}


class TileError(dtm.DtmError):
    """設定或來源無法產生合格區塊。"""


def need(ok, message: str) -> None:
    if not ok:
        raise TileError(message)


def _match(value, shape, where: str) -> None:
    if isinstance(shape, dict):
        need(isinstance(value, dict), f"設定檔 {where} 應為物件")
        need(value.keys() == shape.keys(), f"設定檔 {where} 欄位不符：{sorted(value.keys() ^ shape.keys())}")
        for key, inner in shape.items():
            _match(value[key], inner, f"{where}.{key}")
    else:
        need(isinstance(value, shape) and (shape is bool or not isinstance(value, bool)), f"設定檔 {where} 型別不符")
        need(not isinstance(value, str) or value.strip(), f"設定檔 {where} 不可空白")
        need(not isinstance(value, float) or math.isfinite(value), f"設定檔 {where} 不是有限數值")


def read_recipe(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise TileError(f"無法讀取設定檔：{error}") from error
    if isinstance(data, dict) and isinstance(data.get("network"), dict):
        data["network"].setdefault("joins", [])
        data["network"].setdefault("ease", [])
        data["network"].setdefault("spans", [])
        data["network"].setdefault("undivided", [])
        data["network"].setdefault("level_decks", [])
        data["network"].setdefault("surface_tunnels", [])
        data["network"].setdefault("skip_tunnels", [])
        data["network"].setdefault("connectors", [])
        data["network"].setdefault("skip_bridges", [])
        data["network"].setdefault("tunnels", False)
        data["network"].setdefault("roadless_tiles", [])
        data["network"].setdefault("keep_lanes", False)
        data["network"].setdefault("firm_lanes", False)
        data["network"].setdefault("exact_merge", False)
        data["network"].setdefault("fine_nodes", False)
        data["network"].setdefault("min_radius_m", 0)
        data["network"].setdefault("reverse_ends", [])
        data["network"].setdefault("links", [])
        data["network"].setdefault("two_way", [])
        data["network"].setdefault("two_way_areas", [])
        data["network"].setdefault("sloped_ends", False)
    shape = SHAPE
    if isinstance(data, dict) and isinstance(data.get("dtm"), dict):
        data["dtm"].setdefault("other_years", [])
        data["dtm"].setdefault("sea_edge_m", 0)
        data["dtm"].setdefault("other_datums", [])
        data["dtm"].setdefault("filled_cells", [])
        shape = SHAPE | {"dtm": SHAPE["dtm"] | {"other_years": list, "sea_edge_m": (int, float), "other_datums": list, "filled_cells": list}}
    _match(data, shape | ({"network": NETWORK | {"joins": list, "ease": list, "spans": list, "undivided": list, "level_decks": list, "surface_tunnels": list, "skip_tunnels": list, "connectors": list, "skip_bridges": list, "tunnels": bool, "roadless_tiles": list, "keep_lanes": bool, "firm_lanes": bool, "exact_merge": bool, "fine_nodes": bool, "min_radius_m": (int, float), "reverse_ends": list, "links": list, "two_way": list, "two_way_areas": list, "sloped_ends": bool}} if isinstance(data, dict) and "network" in data else {}), "recipe")
    way = data["road"]
    if "network" in data:
        _read_network(data["network"])
    need(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", data["release"]), "release 只可用小寫英數與連字號")
    need(re.fullmatch(r"\d+\.\d+\.\d+", data["version"]), "version 不是 SemVer")
    need(data["tiles"] and all(isinstance(x, str) and re.fullmatch(r"tw121_\d+_\d+", x) for x in data["tiles"]), "tiles 格號無效")
    need(len(set(data["tiles"])) == len(data["tiles"]), "tiles 重複")
    need(data["buffer_m"] % dtm.STEP == 0 and data["buffer_m"] >= 60, "buffer_m 須為 20 的倍數且至少 60")
    need(way["heading"] in ("north", "south", "east", "west"), "heading 須為 north、south、east 或 west")
    for key in ("width_m", "speed_mps", "spacing_m", "smooth_half_window_m", "max_offset_m", "profile_half_window_m"):
        need(way[key] > 0, f"road.{key} 須大於 0")
    need(data["dtm"]["sheets"] and all(isinstance(x, str) and x.isdigit() for x in data["dtm"]["sheets"]), "圖號無效")
    for item in data["dtm"]["other_years"]:  # 年份不符預設拒收，例外須逐幅寫明日期與理由
        _match(item, OTHER_YEAR, "dtm.other_years")
        need(item["sheet"] in data["dtm"]["sheets"], f"dtm.other_years 的圖號不在 sheets：{item['sheet']}")
        need(re.fullmatch(r"\d{8}", item["date"]) and item["date"][:4] != str(data["source_year"]), "dtm.other_years 的日期無效或與 source_year 同年")
    for item in data["dtm"]["other_datums"]:  # 平面基準混用預設拒收，例外須逐幅寫明
        _match(item, OTHER_DATUM, "dtm.other_datums")
        need(item["sheet"] in data["dtm"]["sheets"] and item["datum"] in dtm.HORIZONTAL, "dtm.other_datums 的圖號或基準無效")
    need(all(isinstance(p, list) and len(p) == 2 and all(isinstance(v, int) for v in p) for p in data["dtm"]["filled_cells"]), "dtm.filled_cells 須為整數 [E, N]")
    need(0 <= data["dtm"]["sea_edge_m"] <= 300, "dtm.sea_edge_m 須在 0 到 300 之間")  # 蘇花海崖直落入海
    need(len({x["sheet"] for x in data["dtm"]["other_years"]}) == len(data["dtm"]["other_years"]), "dtm.other_years 圖號重複")
    for item in data["unverified"]:
        _match(item, {"from_m": (int, float), "to_m": (int, float), "reason": str}, "unverified")
        need(0 <= item["from_m"] < item["to_m"], "unverified 里程範圍無效")
    return data


def _read_network(net: dict) -> None:
    need(0 < net["snap_m"] <= 100, "network.snap_m 須在 0 到 100 之間")
    need(net["bridge_anchor_m"] >= 10, "network.bridge_anchor_m 至少 10")
    need(0.3 <= net["deck_thickness_m"] <= 5, "network.deck_thickness_m 須在 0.3 到 5 之間")
    need(net["routes"], "network.routes 不可為空")
    for item in net["routes"]:
        _match(item, ROUTE, "network.routes")
        need(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", item["id"]) and item["id"] != "reverse", f"路線代號無效：{item['id']}")
        for point in (item["from"], item["to"], *item["via"]):
            need(isinstance(point, list) and len(point) == 2, "路線起訖與途經點須為 [E, N]")
            for value in point:
                _match(value, (int, float), "network.routes 座標")
    for item in net["joins"]:
        if isinstance(item, dict):
            item.setdefault("terrain_only", False)  # 只鎖地形與路面高，道路不延伸到格線，留給 link 補
        _match(item, JOIN, "network.joins")
        need(re.fullmatch(r"tw121_\d+_\d+", item["tile"]) and re.fullmatch(r"\d+\.\d+\.\d+", item["version"]), "network.joins 的格號或版本無效")
    for item in net["spans"]:
        _match(item, SPAN, "network.spans")
        for point in (item["from"], item["to"]):
            need(len(point) == 2, "network.spans 的起訖須為 [E, N]")
            for value in point:
                _match(value, (int, float), "network.spans 座標")
    for item in net["level_decks"]:
        need(isinstance(item, str) and item, "network.level_decks 須為橋名")
    need(len(set(net["level_decks"])) == len(net["level_decks"]), "network.level_decks 重複")
    need(all(isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in p) for p in net["two_way"]), "network.two_way 須為 [E, N]")
    need(all(isinstance(p, list) and len(p) == 4 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in p) and p[0] < p[2] <= p[0] + 2000 and p[1] < p[3] <= p[1] + 2000 for p in net["two_way_areas"]), "network.two_way_areas 須為 [E0, N0, E1, N1]，邊長至多 2 km")
    for key in ("surface_tunnels", "skip_tunnels", "connectors", "skip_bridges"):
        need(all(isinstance(x, str) and x for x in net[key]), f"network.{key} 須為名稱")
    need(not {*net["surface_tunnels"]} & {*net["skip_tunnels"]}, "同一隧道不可同時當平面道路又略去")
    for item in net["undivided"]:
        _match(item, UNITE, "network.undivided")
        for point in (item["from"], item["to"]):
            need(len(point) == 2, "network.undivided 的起訖須為 [E, N]")
            for value in point:
                _match(value, (int, float), "network.undivided 座標")
        need(item["taper_m"] >= 30, "network.undivided 的 taper_m 至少 30")
    need(not net["undivided"] or len(net["routes"]) == 1, "network.undivided 只支援單一路線")
    need(not net["reverse_ends"] or len(net["routes"]) == 1 and len(net["reverse_ends"]) == 2 and all(isinstance(p, list) and len(p) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in p) for p in net["reverse_ends"]), "network.reverse_ends 須為反向的起、訖 [E, N]，且只有一條路線")
    need(net["min_radius_m"] == 0 or 8 <= net["min_radius_m"] <= 100, "network.min_radius_m 須為 0 或 8 到 100")
    for item in net["links"]:
        _match(item, LINK, "network.links")
        need(all(len(p) == 2 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in p) for p in (item["from"], item["to"])), "network.links 的兩端須為 [E, N]")
    for item in net["ease"]:
        _match(item, EASE, "network.ease")
        need(len(item["at"]) == 2, "network.ease 的位置須為 [E, N]")
        for value in item["at"]:
            _match(value, (int, float), "network.ease 座標")
        need(item["radius_m"] > 0 and 0 < item["half_m"] <= 50, "network.ease 的位置或範圍無效")
    need(len({x["id"] for x in net["routes"]}) == len(net["routes"]), "路線代號重複")


def _corners(tiles: list[str]) -> dict[str, tuple[int, int]]:
    out = {x: tuple(int(v) * SIZE for v in x.split("_")[1:]) for x in tiles}
    places, reached = set(out.values()), {next(iter(out.values()))}
    while True:  # 由第一格沿共用邊擴張，確認整組相連
        grown = reached | {p for e, n in reached for p in ((e + SIZE, n), (e - SIZE, n), (e, n + SIZE), (e, n - SIZE)) if p in places}
        if grown == reached:
            break
        reached = grown
    need(reached == places, "tiles 沒有全部相鄰")
    return out


def _check_digest(path: Path, expected: str | None) -> dict:
    need(path.is_file(), f"找不到來源檔：{path.name}")
    actual = package.digest(path)
    need(actual == expected, f"來源摘要不符：{path.name}，實際 {actual}")
    return {"path": path.name, "sha256": actual}


def _heights(recipe: dict, folder: Path, box: tuple) -> tuple[np.ndarray, list[dict]]:
    """回傳 box 內的公分整數高程與來源檔摘要。"""
    settings = recipe["dtm"]
    names = [f"{sheet}dem{suffix}" for sheet in settings["sheets"] for suffix in (".hdr", ".grd")]
    need(settings["sha256"].keys() == set(names), "dtm.sha256 須逐一列出所用的 .hdr 與 .grd")
    files = [_check_digest(folder / name, settings["sha256"][name]) for name in names]
    sheets = dtm.read_sheets(folder, settings["sheets"])
    other = {x["sheet"]: x["date"] for x in settings["other_years"]}
    for header, _ in sheets:
        if header.sheet in other:
            need(header.source_date == other[header.sheet], f"{header.sheet} 原始資料日期 {header.source_date} 與 dtm.other_years 所列 {other[header.sheet]} 不符")
            continue
        need(header.source_date[:4] == str(recipe["source_year"]), f"{header.sheet} 原始資料日期 {header.source_date} 不是 {recipe['source_year']} 年")
    odd = {x["sheet"]: x["datum"] for x in settings["other_datums"]}
    rest = {h.horizontal for h, _ in sheets if h.sheet not in odd}
    need(all(h.horizontal == odd[h.sheet] and h.horizontal not in rest for h, _ in sheets if h.sheet in odd), "dtm.other_datums 與檔頭不符")
    need(len(rest) == 1, f"平面基準混用：{'、'.join(sorted(rest))}")
    metres = dtm.build_mosaic(sheets, allow_mixed=bool(odd)).patched(settings["filled_cells"]).window(*box, settings["sea_edge_m"])
    cm = np.round(metres * 100)
    need(np.abs(metres * 100 - cm).max() < 1e-4, "DTM 高程小數超過兩位")
    return cm.astype(np.int64), files


def _resample(points: np.ndarray, spacing: float) -> np.ndarray:
    s = road._cumulative(points)
    at = np.linspace(0, s[-1], round(s[-1] / spacing) + 1)
    return np.stack([np.interp(at, s, points[:, k]) for k in (0, 1)], axis=1)


def smooth(points: np.ndarray, half: int) -> np.ndarray:
    """1 m 重採樣後做兩次移動平均。兩端以點對稱延伸，端點不動。"""
    line = _resample(points, 1.0)
    need(len(line) > 2 * half + 1, "道路太短，無法平滑")
    for _ in range(2):
        padded = np.pad(line, ((half, half), (0, 0)), mode="reflect", reflect_type="odd")
        total = np.concatenate([np.zeros((1, 2)), np.cumsum(padded - line[0], axis=0)])
        line = (total[2 * half + 1 :] - total[: -2 * half - 1]) / (2 * half + 1) + line[0]
    return line


def _split(points: np.ndarray, spacing: float) -> np.ndarray:
    """在每條穿過的 1 km 格線上插入精確節點，並移除過近的鄰點。"""
    out, borders = [points[0]], []
    for a, b in zip(points, points[1:]):
        marks = []
        for k in (0, 1):
            low, high = sorted((a[k], b[k]))
            for line in range(math.floor(low / SIZE) * SIZE, math.ceil(high / SIZE) * SIZE + 1, SIZE):
                if low < line < high:
                    p = np.round(a + (line - a[k]) / (b[k] - a[k]) * (b - a), 3)
                    p[k] = line
                    marks.append(p)
        need(len(marks) <= 1, f"道路穿過格角，位置 {np.round(a, 1).tolist()}")
        for p in marks:
            borders.append(len(out))
            out.append(p)
        out.append(b)
    out = np.array(out)
    keep = np.ones(len(out), bool)
    for k in borders:
        for j in (k - 1, k + 1):
            if 0 < j < len(out) - 1 and math.dist(out[j], out[k]) < spacing / 2 and not (out[j] % SIZE == 0).any():
                keep[j] = False
    return out[keep]


def _inside(points: np.ndarray, tiles: set, margin: float) -> np.ndarray:
    """點及四方 margin 處都在套件範圍內。"""
    moves = [(0, 0), (margin, 0), (-margin, 0), (0, margin), (0, -margin)]
    return np.array([all(tile_id(e + x, n + y) in tiles for x, y in moves) for e, n in points])


def _run(flags: np.ndarray, message: str) -> slice:
    where = np.flatnonzero(flags)
    need(len(where) > 1 and where[-1] - where[0] == len(where) - 1, message)
    return slice(int(where[0]), int(where[-1]) + 1)


def _worst(values: np.ndarray, points: np.ndarray) -> dict:
    k = int(np.abs(values).argmax())
    return {"value": round(float(values[k]), 3), "at_en": points[k, :2].round(3).tolist()}


def _probe(name: str, enh, west: int, south: int) -> dict:
    e, n, h = (round(float(v), 3) for v in enh)
    return {"name": name, "enh": [e, n, h], "ue_cm": [round(100 * (n - south), 3), round(100 * (e - west), 3), round(100 * h, 3)]}


def _joined(recipe: dict, tiles: Path | None, corners: dict) -> dict:
    """讀取要接合的既有區塊。以 manifest 摘要鎖定版本，內容逐檔核對。"""
    out = {}
    for item in recipe.get("network", {}).get("joins", []):
        need(tiles is not None, "設定檔有 joins，須以 --tiles 指定既有區塊的目錄")
        folder = tiles / item["tile"] / item["version"]
        need((folder / "manifest.json").is_file(), f"找不到要接合的區塊：{item['tile']} {item['version']}")
        need(package.digest(folder / "manifest.json") == item["sha256"], f"要接合的區塊摘要不符：{item['tile']}")
        need(item["tile"] not in corners, f"要接合的區塊不可同時重切：{item['tile']}")
        manifest = _manifest(folder)
        west, south = manifest["origin_enh"][:2]
        out[item["tile"]] = {"manifest": manifest, "terrain_only": item["terrain_only"], "main": _terrain(folder / "terrain.tif", west, south + SIZE, SIZE + 1),
                             "ring": _terrain(folder / "terrain_ring.tif", west - 1, south + SIZE + 1, SIZE + 3),
                             "nodes": np.array([x["enh"] for x in _load(folder / "roads.json")["nodes"]], float)}
    return out


def _single(recipe: dict, area: tuple, road_zip: Path, natural: np.ndarray, e: np.ndarray, n: np.ndarray, names: set) -> dict:
    """單一中線，沒有橋梁與岔路。"""
    way = recipe["road"]
    raw, updated = road_source.chain(road_source.read_zip(road_zip, way["number"], area), area)
    axis, sign = {"north": (1, 1), "south": (1, -1), "east": (0, 1), "west": (0, -1)}[way["heading"]]
    if (raw[-1, axis] - raw[0, axis]) * sign < 0:
        raw = raw[::-1]
    curve = smooth(raw, way["smooth_half_window_m"])
    points = _split(np.round(_resample(curve, way["spacing_m"]), 3), way["spacing_m"])
    line = road.Road(np.column_stack([points, road.profile(points, natural, int(e[0]), int(n[0]), way["profile_half_window_m"])]), float(way["width_m"]), float(way["speed_mps"]))
    ground = road.grade_terrain(natural, int(e[0]), int(n[0]), line, SHOULDER)

    within = _run(_inside(points, names, 0), "道路多次進出套件範圍")
    kept = _run(_inside(points, names, line.width / 2 + SHOULDER), "道路太靠近套件外緣")
    near = curve[_inside(curve, names, 0)]
    shift = cKDTree(_resample(raw, 0.1)).query(near)[0]
    offset = _worst(shift, near)
    need(offset["value"] <= way["max_offset_m"], f"平滑後偏離原中線 {offset['value']} m，超過 {way['max_offset_m']} m，位置 {offset['at_en']}")
    # 里程零點為道路進入套件處，不受端點內縮影響
    # 東、北界的格線節點屬於鄰格，因此由北或東進入時零點在前一個節點
    first = within.start
    if not (points[first] % SIZE == 0).any():
        first -= 1
    need(first >= 0 and (points[first] % SIZE == 0).any(), "道路進入套件處沒有格線節點")
    mileage = line.mileage - line.mileage[first]
    route = line.enh[kept]
    marks = np.round(mileage[kept] * 1000).astype(int)

    name, nodes = recipe["release"], []
    for mark, enh in zip(marks, route.tolist()):
        border = "".join(f"{k}{int(v)}-" for k, v in zip("xy", enh) if v % SIZE == 0)
        nodes.append({"id": f"{name}-n-{border}{mark:08d}", "enh": enh})

    def edge(kind, a, b, mark):
        return {"id": f"{name}-{kind}-{mark:08d}", "from": a["id"], "to": b["id"], "width_m": line.width, "speed_mps": line.speed}

    forward = [edge("f", a, b, m) for a, b, m in zip(nodes, nodes[1:], marks)]
    backward = [edge("r", b, a, m) for a, b, m in zip(nodes, nodes[1:], marks)][::-1]

    before = road.bilinear(natural, int(e[0]), int(n[0]), route[:, 0], route[:, 1])
    run = np.sqrt((np.diff(route[:, :2], axis=0) ** 2).sum(axis=1))
    return {
        "ground": ground, "nodes": nodes, "edges": forward + backward,
        "routes": [("route.json", name, [x["id"] for x in forward]), ("route_reverse.json", f"{name}-reverse", [x["id"] for x in backward])],
        "length": mileage[within.stop - 1], "updated": updated, "on_bridge": set(), "deck": lambda west, south: None, "estimated": [],
        "derivation": {
            "start_mileage_m": round(float(mileage[kept][0]), 3), "end_mileage_m": round(float(mileage[kept][-1]), 3),
            "smoothing_offset_m": offset, "road_minus_ground_m": _worst(route[:, 2] - before, route),
            "grade_percent": _worst(np.diff(route[:, 2]) / run * 100, route),
        },
    }


def _pins(net: network.Net, joined: dict) -> dict:
    """落在既有區塊內的陸上節點，高程取自既有路面。"""
    bridge = {k for pair, link in net.links.items() if link["bridge"] for k in pair}
    pins = {}
    for old in joined.values():
        west, south = old["manifest"]["origin_enh"][:2]
        for k, (e, n) in enumerate(net.points):
            if west <= e <= west + SIZE and south <= n <= south + SIZE:
                need(k not in bridge, f"與既有區塊的接縫落在橋上，無法接合：{old['manifest']['tile_id']}")
                pins[k] = float(road.bilinear(old["main"], west, south, e, n))
    return pins


def _structure(title: str | None) -> dict:
    """路段的橋名或隧道名。"""
    return [{}, {"bridge": title}, {"tunnel": (title or "").removeprefix(network.TUNNEL)}][network.kind(title)]


def _network(recipe: dict, area: tuple, road_zip: Path, natural: np.ndarray, e: np.ndarray, n: np.ndarray, names: set, joined: dict) -> dict:
    """含雙向分隔、岔路與橋梁的道路網。"""
    way, plan, name = recipe["road"], recipe["network"], recipe["release"]
    width, speed, e0, n0 = float(way["width_m"]), float(way["speed_mps"]), int(e[0]), int(n[0])
    source = network.read(road_source.read_zip(road_zip, way["number"], area), area, plan["surface_tunnels"], plan["skip_tunnels"] + plan["skip_bridges"], plan["connectors"], plan["tunnels"], plan["links"])
    traced = [x for route in plan["routes"] for x in network.trace(source, route, plan["snap_m"], way["smooth_half_window_m"], way["spacing_m"], plan["ease"], plan["min_radius_m"], plan["reverse_ends"])]
    network.check_direction(source, traced, plan["two_way"], plan["two_way_areas"])
    paths = [path for path, _ in traced]
    network.mark(paths, plan["spans"])
    network.unite(*paths[:2], plan["undivided"])
    axis, sign = {"north": (1, 1), "south": (1, -1), "east": (0, 1), "west": (0, -1)}[way["heading"]]
    need((paths[0].raw[-1, axis] - paths[0].raw[0, axis]) * sign > 0, "第一條路線的方向與 heading 不符")
    net = network.weave(paths, way["spacing_m"], _split, network.EXACT if plan["exact_merge"] else network.SAME, 5 if plan["fine_nodes"] else 3)
    z = network.heights(paths, net, natural, e0, n0, way["profile_half_window_m"], plan["bridge_anchor_m"], width / 2 + SHOULDER, _pins(net, joined), plan["level_decks"], plan["keep_lanes"], plan["firm_lanes"], 5 if plan["fine_nodes"] else 3)
    ground = network.grade(natural, e0, n0, net, z, width, SHOULDER, plan["deck_thickness_m"], plan["keep_lanes"], plan["sloped_ends"])
    for old in joined.values():
        ground = network.stitch(ground, e0, n0, old["ring"], *old["manifest"]["origin_enh"][:2])

    inside = _inside(net.points, names, 0)
    onward = {k for k, v in joined.items() if not v["terrain_only"]}
    clear = inside & _inside(net.points, names | onward, width / 2 + SHOULDER)
    # 東、北界的格線節點屬於鄰格。鄰格是既有區塊時，仍納入為路線端點
    for k, p in enumerate(net.points):
        if not inside[k] and tile_id(*p) in onward and (p % SIZE == 0).any() and _inside([p - [(v % SIZE == 0) * 0.001 for v in p]], names, 0)[0]:
            clear[k] = True
    enh = np.column_stack([net.points, z])
    marks, prefix, labels, zeros = {}, {}, {}, []
    for k, path in enumerate(paths):
        within = _run(inside[path.seq], f"路線 {path.name} 多次進出套件範圍")
        zero = within.start
        if zero and not (net.points[path.seq[zero]] % SIZE == 0).any():
            zero -= 1  # 東、北界的格線節點屬於鄰格
        zeros.append(float(path.at[zero]))
        for i, at in zip(path.seq, path.at):
            if i not in marks:
                marks[i], prefix[i] = round((at - path.at[0]) * 1000), k
    for i in marks:
        border = "".join(f"{axis}{int(v)}-" for axis, v in zip("xy", net.points[i]) if v % SIZE == 0)
        labels[i] = f"{name}-n{prefix[i]}-{border}{marks[i]:08d}"
    edges, files, routes, kept = {}, [], [], set()
    for k, path in enumerate(paths):
        keep = _run(clear[path.seq], f"路線 {path.name} 太靠近套件外緣")
        seq, at = path.seq[keep], path.at[keep]
        kept |= set(seq)
        order = []
        for a, b in zip(seq, seq[1:]):
            link = net.links[min(a, b), max(a, b)]
            kind, start = ("f", a) if (a, b) == link["way"] else ("r", b)
            # 路段起點可能為共用的岔點，因此以兩端編號命名
            other = b if start == a else a
            edge = {"id": f"{name}-{kind}{prefix[start]}-{marks[start]:08d}-{prefix[other]}-{marks[other]:08d}", "from": labels[a], "to": labels[b], "width_m": width, "speed_mps": speed}
            edges.setdefault(edge["id"], edge | (_structure(link["bridge"])))
            order.append(edge["id"])
        suffix = "" if k < 2 else f"_{path.name}"
        route_id = (name if k < 2 else f"{name}-{path.name}") + ("-reverse" if path.reverse else "")
        files.append((f"route{suffix}{'_reverse' if path.reverse else ''}.json", route_id, order))
        near = path.curve[_inside(path.curve, names, 0)]
        offset = _worst(cKDTree(_resample(path.raw, 0.1)).query(near)[0], near)
        need(offset["value"] <= way["max_offset_m"], f"平滑後偏離原中線 {offset['value']} m，超過 {way['max_offset_m']} m，位置 {offset['at_en']}")
        spans = []
        for i, (a, b) in enumerate(zip(seq, seq[1:])):
            title = net.links[min(a, b), max(a, b)]["bridge"]
            low, high = (round(float(v) - zeros[k], 1) for v in at[i : i + 2])
            if title and spans and spans[-1]["name"] == title and abs(spans[-1]["to_m"] - low) < 0.05:
                spans[-1]["to_m"] = high
            elif title:
                spans.append({"name": title, "from_m": low, "to_m": high})
        line = enh[seq]
        run = np.hypot(*np.diff(line[:, :2], axis=0).T)
        routes.append({"route_id": route_id, "start_mileage_m": round(float(at[0]) - zeros[k], 3), "end_mileage_m": round(float(at[-1]) - zeros[k], 3),
                       "smoothing_offset_m": offset, "grade_percent": _worst(np.diff(line[:, 2]) / run * 100, line), "bridges": [x for x in spans if network.kind(x["name"]) == 1]}
                      | ({"tunnels": [x | {"name": x["name"].removeprefix(network.TUNNEL)} for x in spans if network.kind(x["name"]) == 2]} if plan["tunnels"] else {}))
    main = paths[0]
    last = float(main.at[_run(inside[main.seq], "道路多次進出套件範圍").stop - 1]) - zeros[0]
    on_bridge = {x[k] for x in edges.values() if "bridge" in x or "tunnel" in x for k in ("from", "to")}
    before = road.bilinear(natural, e0, n0, net.points[:, 0], net.points[:, 1])
    dry = np.array(sorted(i for i in kept if labels[i] not in on_bridge))
    need(len(dry), "路線全在橋上")
    order = [i for i in range(len(net.points)) if i in kept]
    return {
        "ground": ground, "nodes": [{"id": labels[i], "enh": enh[i].tolist()} for i in order], "edges": list(edges.values()), "routes": files,
        "length": last, "updated": sorted({fact[2] for fact in source.arcs.values()}), "on_bridge": on_bridge,
        "deck": lambda west, south: network.deck(net, z, west, south, SIZE, width, plan["deck_thickness_m"], kept),
        "tunnel": lambda west, south: network.deck(net, z, west, south, SIZE, width, plan["deck_thickness_m"], kept, True) if plan["tunnels"] else None,
        "holes": lambda main, west, south: network.holes(net, z, main, west, south, SIZE, width),
        "estimated": (["bridge.glb 橋面高程、厚度與護欄"] if any("bridge" in x for x in edges.values()) else []) + (["tunnel.glb 隧道高程、斷面與洞口"] if any("tunnel" in x for x in edges.values()) else []),
        "derivation": {"road_minus_ground_m": _worst(z[dry] - before[dry], enh[dry]), "routes": routes, "left_out": network.left_out(source, traced)}
        | ({"added_bridge_spans": plan["spans"]} if plan["spans"] else {})
        | ({"undivided": plan["undivided"]} if plan["undivided"] else {})
        | {k: plan[k] for k in ("level_decks", "surface_tunnels", "skip_tunnels", "connectors", "skip_bridges", "tunnels", "roadless_tiles", "keep_lanes", "firm_lanes", "exact_merge", "fine_nodes", "min_radius_m", "reverse_ends", "links", "two_way", "two_way_areas", "sloped_ends") if plan[k]},
    }


def _write(root: Path, recipe: dict, dtm_folder: Path, road_zip: Path, tiles: Path | None = None) -> Path:
    corners = _corners(recipe["tiles"])
    joined = _joined(recipe, tiles, corners)
    names, version, way, buffer = set(corners), recipe["version"], recipe["road"], recipe["buffer_m"]
    low, high = np.min(list(corners.values()), axis=0), np.max(list(corners.values()), axis=0) + SIZE
    box = (*(int(v) - buffer for v in low), *(int(v) + buffer for v in high))
    source, dtm_files = _heights(recipe, dtm_folder, box)
    road_files = [_check_digest(road_zip, way["sha256"])]

    # 整個聯集含緩衝一次處理完，最後才切格。緩衝內的道路也參與平滑與整地
    e = np.arange(box[0] + EDGE, box[2] - EDGE + 1)
    n = np.arange(box[1] + EDGE, box[3] - EDGE + 1)
    natural = terrain.resample_mm(source, box[0], box[1], e, n) / 1000
    area = tuple(float(v) for v in (e[0], n[0], e[-1], n[-1]))
    given = (recipe, area, road_zip, natural, e, n, names)
    plan = _network(*given, joined) if "network" in recipe else _single(*given)
    ground, nodes, edges_all, on_bridge = plan["ground"], plan["nodes"], plan["edges"], plan["on_bridge"]
    for item in recipe["unverified"]:
        need(item["to_m"] <= plan["length"] + 1, "unverified 里程超出路線")
    name = recipe["release"]
    position = {x["id"]: x["enh"] for x in nodes}
    owners = {tile_id(*x["enh"][:2]) for x in nodes}
    bare = set(recipe.get("network", {}).get("roadless_tiles", []))  # 道路貼近格線時，旁邊只有地形的一格
    need(bare <= names and not bare & owners, f"roadless_tiles 不符：{sorted(bare - names | bare & owners)}")
    need(owners | bare == names, f"有區塊沒有道路：{sorted(names - owners - bare)}")
    describe = lambda part, files: {k: part[k] for k in ("title", "url", "license", "attribution")} | {"files": files}
    facts = {
        "synthetic": False, "source_year": recipe["source_year"], "mileage_basis": MILEAGE_BASIS,
        "sources": [describe(recipe["dtm"], dtm_files), describe(way, road_files) | {"updated": plan["updated"]}],
        "estimated": ["roads.width_m", "roads.speed_mps", "roads.enh.H", "terrain 路基修整", *plan["estimated"]],
        "unverified": recipe["unverified"],
        "derivation": plan["derivation"] | ({"dtm_other_years": recipe["dtm"]["other_years"]} if recipe["dtm"]["other_years"] else {})
        | ({"dtm_other_datums": recipe["dtm"]["other_datums"]} if recipe["dtm"]["other_datums"] else {})
        | ({"dtm_filled_cells": recipe["dtm"]["filled_cells"]} if recipe["dtm"]["filled_cells"] else {})
        | ({"sea_level_fill": {"shore_max_m": recipe["dtm"]["sea_edge_m"]}} if recipe["dtm"]["sea_edge_m"] else {}),
    }
    licence = "；".join(dict.fromkeys([recipe["dtm"]["license"], way["license"]]))
    manifests = []
    for tile in sorted(corners):
        west, south = corners[tile]
        folder = root / tile / version
        folder.mkdir(parents=True)
        r, c = south - int(n[0]), west - int(e[0])
        ring = ground[r - 1 : r + SIZE + 2, c - 1 : c + SIZE + 2]
        main = ring[1:-1, 1:-1]
        package.write_terrain(folder / "terrain.tif", main, west, south + SIZE)
        package.write_terrain(folder / "terrain_ring.tif", ring, west - 1, south + SIZE + 1)
        edges = [x for x in edges_all if tile_id(*position[x["from"]][:2]) == tile]
        used = {x[k] for x in edges for k in ("from", "to")}
        package.write_json(folder / "roads.json", {"nodes": [x for x in nodes if x["id"] in used], "edges": edges})
        for file, route_id, ordered in plan["routes"]:
            package.write_json(folder / file, {"route_id": route_id, "revision": 1, "ordered_edges": ordered, "loop": False})
        model, placed = plan["deck"](west, south), []
        if model:
            (folder / "bridge.glb").write_bytes(model)
            placed.append("bridge.glb")
        bore = plan.get("tunnel", lambda *_: None)(west, south)
        if bore:
            (folder / "tunnel.glb").write_bytes(bore)
            package.write_json(folder / "terrain_holes.json", {"cell_m": 1, "cells": plan["holes"](main, west, south)})
            placed.append("tunnel.glb")
        if placed:
            package.write_json(folder / "assets.json", {"assets": [{"asset": x, "lods": [x], "placement": "tile", "collision": {"shape": "mesh"}} for x in placed]})
            placed = [{"asset": x, "enh": [west, south, 0], "yaw_deg": 0, "scale": 1} for x in placed]
        package.write_json(folder / "instances.json", placed)
        spots = {"southwest": (0, 0), "southeast": (SIZE, 0), "northwest": (0, SIZE), "northeast": (SIZE, SIZE), "centre": (SIZE // 2, SIZE // 2)}
        probes = [_probe(k, (west + x, south + y, main[y, x]), west, south) for k, (x, y) in spots.items()]
        probes += [_probe(f"crossing-{x['id']}", x["enh"], west, south) | ({"node": x["id"]} if x["id"] in on_bridge else {}) for x in nodes
                   if x["id"] in used and any(v % SIZE == 0 for v in x["enh"][:2])
                   and 0 <= x["enh"][0] - west <= SIZE and 0 <= x["enh"][1] - south <= SIZE]  # 道路貼著格角時，相接的節點可能在格外
        package.write_json(folder / "probes.json", probes)
        beside = {"east": (SIZE, 0), "north": (0, SIZE), "south": (0, -SIZE), "west": (-SIZE, 0)}
        links = [{"tile_id": other, "version": version, "edge": side} for side, (x, y) in beside.items()
                 for other in names if corners[other] == (west + x, south + y)]
        meta = {
            "schema_version": "0.1", "tile_id": tile, "version": version, "origin_enh": [west, south, 0], "crs": "EPSG:3826",
            "vertical_datum": "TWVD2001", "route_revision": 1, "engine_build": "unverified", "neighbors": links,
        } | facts
        seams = []
        for side, (x, y) in beside.items():
            old = joined.get(f"tw121_{(west + x) // SIZE}_{(south + y) // SIZE}")
            if old:
                seam = _seam({"manifest": meta, "main": main.astype("float32").astype(float), "ring": ring.astype("float32").astype(float)}, old, side)
                need(seam["height_m"] <= HEIGHT_LIMIT and seam["normal_deg"] <= NORMAL_LIMIT, f"與既有區塊的接縫不合：{old['manifest']['tile_id']}")
                axis, line = {"east": (0, west + SIZE), "west": (0, west), "north": (1, south + SIZE), "south": (1, south)}[side]
                ends = [x["enh"] for x in nodes if x["enh"][axis] == line]
                far = [float(np.hypot(*(old["nodes"][:, :2] - p[:2]).T).min()) for p in ends]
                seams.append({"tile_id": old["manifest"]["tile_id"], "version": old["manifest"]["version"], "edge": side, "height_m": seam["height_m"],
                              "normal_deg": round(seam["normal_deg"], 6), "road_nodes": ends, "road_gap_m": [round(v, 3) for v in far]})
        if seams:
            meta["adjoins"] = seams
        sha = package.write_manifest(folder, meta, dict.fromkeys([p.name for p in folder.iterdir()], licence))
        manifests.append({"path": f"{tile}/{version}/manifest.json", "sha256": sha})
    release = root / f"{name}-{version}.json"
    package.write_json(release, {"release": name, "version": version, "status": "candidate", "manifests": manifests})
    return release


def build(recipe_path: Path, dtm_folder: Path, road_zip: Path, out: Path, tiles: Path | None = None) -> tuple[Path, dict]:
    """在暫存資料夾產生並驗證，全部合格才移到 out。已有同版本時拒絕覆寫。"""
    recipe = read_recipe(recipe_path)
    version = recipe["version"]
    targets = [out / x / version for x in recipe["tiles"]] + [out / f"{recipe['release']}-{version}.json"]
    for path in targets:
        if path.exists():
            raise FileExistsError(f"{path} 已存在，版本不可變")
    out.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".tiler-", dir=out))
    try:
        release = _write(staging, recipe, dtm_folder, road_zip, tiles)
        report = verify(release)
        moved = []
        try:
            for path in targets:
                path.parent.mkdir(parents=True, exist_ok=True)
                (staging / path.relative_to(out)).rename(path)
                moved.append(path)
        except BaseException:
            for path in moved:
                shutil.rmtree(path) if path.is_dir() else path.unlink()
            raise
    finally:
        shutil.rmtree(staging)
    return targets[-1], report
