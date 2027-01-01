"""離線驗證候選套件。只讀交付檔，不使用產生程式的中間結果。"""

import json
import math
import re
from itertools import combinations
from pathlib import Path, PurePosixPath

import numpy as np
import rasterio
from scipy.spatial import cKDTree

from . import glb
from .crs import tile_id
from .package import SIZE, digest
from .profile_check import compare, triangle_heights

HEIGHT_LIMIT = 0.02
NORMAL_LIMIT = 0.1
TANGENT_LIMIT = 1.0
PROBE_LIMIT_CM = 0.1
ROAD_LIFT_LIMIT = 0.03
CLEARANCE = 1.5
REQUIRED = {
    "schema_version", "tile_id", "version", "origin_enh", "crs", "vertical_datum",
    "route_revision", "engine_build", "neighbors", "files",
}
CONTENT = {"terrain.tif", "terrain_ring.tif", "roads.json", "route.json", "instances.json"}
OPPOSITE = {"east": "west", "west": "east", "north": "south", "south": "north"}
SHIFT = {"east": (SIZE, 0), "west": (-SIZE, 0), "north": (0, SIZE), "south": (0, -SIZE)}


class VerifyError(ValueError):
    """套件不合格，整組拒收。"""


def need(ok, message: str) -> None:
    if not ok:
        raise VerifyError(message)


def _load(path: Path):
    def reject(value):
        raise VerifyError(f"{path.name} 含非法數值 {value}")

    def number(text):
        value = float(text)
        need(math.isfinite(value), f"{path.name} 含非法數值 {text}")
        return value

    def unique(pairs):
        need(len({k for k, _ in pairs}) == len(pairs), f"{path.name} 欄位重複")
        return dict(pairs)

    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_constant=reject, parse_float=number, object_pairs_hook=unique)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise VerifyError(f"無法讀取 {path.name}：{error}") from error


def _safe(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return bool(parts) and not re.search(r'[\\:*?"<>|\x00-\x1f]', path) and not path.startswith("/") and all(
        p not in ("..", ".") and p == p.rstrip(". ") for p in path.split("/")
    )


def _provenance(data: dict) -> None:
    """實景套件必須交代年份、來源摘要、授權、推定與未核對項目。"""
    for key in ("source_year", "mileage_basis", "sources", "estimated"):
        need(data.get(key), f"實景套件缺少 {key}")
    need(isinstance(data.get("unverified"), list), "實景套件缺少 unverified")
    for source in data["sources"]:
        need(all(source.get(k) for k in ("title", "url", "license", "attribution", "files")), "來源說明不完整")
        need(all(re.fullmatch(r"[0-9a-f]{64}", x["sha256"]) for x in source["files"]), "來源摘要無效")


def _manifest(folder: Path) -> dict:
    data = _load(folder / "manifest.json")
    need(isinstance(data, dict) and REQUIRED <= data.keys(), "manifest 缺少必要欄位")
    need(data["schema_version"] == "0.1", "schema 版本不相容")
    need(re.fullmatch(r"\d+\.\d+\.\d+", data["version"]), "version 不是 SemVer")
    need(data["crs"] == "EPSG:3826", "平面座標系不符")
    need(data["vertical_datum"] == "TWVD2001", "高程基準不符")
    need(folder.name == data["version"] and folder.parent.name == data["tile_id"], "目錄與 tile_id 或版本不符")
    need(tile_id(*data["origin_enh"][:2]) == data["tile_id"], "原點與 tile_id 不符")
    need(all(v % SIZE == 0 for v in data["origin_enh"][:2]), "原點不在格線上")
    if data.get("synthetic") is not True:
        _provenance(data)
    seen = set()
    for item in data["files"]:
        name = item["path"]
        need(_safe(name), f"路徑不安全：{name}")
        need(name.casefold() not in seen, f"檔名重複：{name}")
        seen.add(name.casefold())
        path = folder / name
        need(path.is_file() and not path.is_symlink(), f"缺少檔案：{name}")
        need(path.stat().st_size == item["bytes"], f"大小不符：{name}")
        need(digest(path) == item["sha256"], f"SHA-256 不符：{name}")
        need(item.get("license"), f"缺少授權：{name}")
    listed = {item["path"] for item in data["files"]}
    need(CONTENT <= listed, f"缺少必要檔案：{sorted(CONTENT - listed)}")
    actual = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} - {"manifest.json"}
    need(actual == listed, f"有未列入清單的檔案：{sorted(actual - listed)}")
    return data


def _terrain(path: Path, west: int, north: int, size: int, kind: str = "float32") -> np.ndarray:
    """回傳 row 0 最南的高程或分類。"""
    try:
        with rasterio.open(path) as source:
            need(source.count == 1 and source.dtypes[0] == kind, f"{path.name} 不是單波段 {kind}")
            need((source.width, source.height) == (size, size), f"{path.name} 尺寸不符")
            need(source.crs is not None and source.crs.to_epsg() == 3826, f"{path.name} 座標系不符")
            need(source.tags().get("AREA_OR_POINT") == "Point", f"{path.name} 未標示格點對齊")
            need(tuple(source.transform)[:6] == (1, 0, west - 0.5, 0, -1, north + 0.5), f"{path.name} 位置不符")
            need(source.nodata is None, f"{path.name} 不可宣告缺值")
            data = source.read(1)[::-1].astype(np.float64)
    except rasterio.errors.RasterioError as error:
        raise VerifyError(f"無法讀取 {path.name}：{error}") from error
    need(np.isfinite(data).all(), f"{path.name} 有缺值")
    return data


def _normals(ring: np.ndarray) -> np.ndarray:
    dx = (ring[1:-1, 2:] - ring[1:-1, :-2]) / 2
    dy = (ring[2:, 1:-1] - ring[:-2, 1:-1]) / 2
    n = np.stack([-dx, -dy, np.ones_like(dx)], axis=-1)
    return n / np.sqrt((n * n).sum(axis=-1, keepdims=True))


def _angles(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    cross = np.linalg.norm(np.cross(a, b), axis=-1)
    return np.degrees(np.arctan2(cross, (a * b).sum(axis=-1)))


def _seam(a: dict, b: dict, edge: str) -> dict:
    """比較共用邊全部 1001 點的高差與法線夾角，並記下最大值的位置。"""
    pick = {"east": np.s_[:, -1], "west": np.s_[:, 0], "north": np.s_[-1, :], "south": np.s_[0, :]}
    there = pick[OPPOSITE[edge]]
    height = np.abs(a["main"][pick[edge]] - b["main"][there])
    normal = _angles(_normals(a["ring"])[pick[edge]], _normals(b["ring"])[there])
    west, south = a["manifest"]["origin_enh"][:2]

    def at(k):
        return {"east": [west + SIZE, south + k], "west": [west, south + k],
                "north": [west + k, south + SIZE], "south": [west + k, south]}[edge]

    i, j = int(height.argmax()), int(normal.argmax())
    return {
        "from": a["manifest"]["tile_id"], "edge": edge, "points": len(height),
        "height_m": float(height[i]), "height_at_en": at(i), "normal_deg": float(normal[j]), "normal_at_en": at(j),
    }


def _roads(tiles: list[dict]) -> tuple[dict, dict]:
    nodes, edges, own = {}, {}, {x["manifest"]["tile_id"] for x in tiles}
    for tile in tiles:
        data = tile["roads"]
        ids = [x["id"] for x in data["nodes"]]
        need(len(ids) == len(set(ids)), "同一格內節點 ID 重複")
        for node in data["nodes"]:
            enh = node["enh"]
            need(len(enh) == 3 and all(math.isfinite(v) for v in enh), f"節點座標無效：{node['id']}")
            need(nodes.setdefault(node["id"], enh) == enh, f"共用節點座標不一致：{node['id']}")
        for edge in data["edges"]:
            need(edge["id"] not in edges, f"邊 ID 重複：{edge['id']}")
            need(edge["from"] in ids and edge["to"] in ids, f"邊的端點不存在：{edge['id']}")
            need(edge["speed_mps"] > 0 and edge["width_m"] > 0, f"速限或寬度非正：{edge['id']}")
            a, b = nodes[edge["from"]], nodes[edge["to"]]
            need(math.dist(a[:2], b[:2]) > 0, f"邊長為零：{edge['id']}")
            holder = tile_id(*a[:2])
            if holder not in own and any(v % SIZE == 0 for v in a[:2]):  # 與鄰批在格線上相接，起點依規則屬於鄰批的格
                holder = tile_id(*((x + y) / 2 for x, y in zip(a[:2], b[:2])))
            need(holder == tile["manifest"]["tile_id"], f"有向邊不在起點所屬格：{edge['id']}")
            single = all(math.ceil(max(p) / SIZE) - math.floor(min(p) / SIZE) <= 1 for p in zip(a[:2], b[:2]))
            need(single, f"跨格處缺少共用節點：{edge['id']}")
            edges[edge["id"]] = edge
    return nodes, edges


def _route(route: dict, revision: int, nodes: dict, edges: dict) -> dict:
    name, order = route["route_id"], route["ordered_edges"]
    need(route["revision"] == revision, f"{name} 路線版本不符")
    need(order and len(order) == len(set(order)), f"{name} 為空或有重複邊")
    need(all(x in edges for x in order), f"{name} 引用不存在的邊")
    path = [edges[x] for x in order]
    for a, b in zip(path, path[1:]):
        need(a["to"] == b["from"], f"{name} 斷路：{a['id']} → {b['id']}")
    if route["loop"]:
        need(path[-1]["to"] == path[0]["from"], f"{name} 環線未接回首點")
        path.append(path[0])
    v = np.array([np.subtract(nodes[x["to"]], nodes[x["from"]]) for x in path])
    turns = _angles(v[:-1], v[1:]) if len(v) > 1 else np.zeros(1)
    k = int(turns.argmax())
    where = nodes[path[k]["to"]][:2]
    need(turns[k] <= TANGENT_LIMIT, f"{name} 切線差 {turns[k]:.3f}° 超過 {TANGENT_LIMIT}°，位置 {where}")
    # 節點落在格線上即為跨界點
    border = [i for i, x in enumerate(path[1:]) if any(c % SIZE == 0 for c in nodes[x["from"]][:2])]
    owners = [tile_id(*nodes[x["from"]][:2]) for x in path]
    ends = owners + [tile_id(*nodes[path[-1]["to"]][:2])]
    return {
        "length_m": round(float(np.sqrt((v[: len(order), :2] ** 2).sum(axis=1)).sum()), 3),
        "max_tangent_deg": round(float(turns[k]), 4), "max_tangent_at_en": where,
        "crossing_tangent_deg": round(max((float(turns[i]) for i in border), default=0.0), 4),
        "crossings": sum(a != b for a, b in zip(ends, ends[1:])),
    }


def _profile(edges: dict, nodes: dict, tiles: list[dict]) -> dict:
    """中線與兩側路緣逐段比對地形三角網，含節點之間。"""
    centre, sides = [], []
    for edge in edges.values():
        a, b = np.array(nodes[edge["from"]], float), np.array(nodes[edge["to"]], float)
        d = (b - a)[:2] / math.dist(a[:2], b[:2])
        shift = np.array([-d[1], d[0], 0]) * edge["width_m"] / 2
        centre.append((a, b))
        sides += [(a + shift, b + shift), (a - shift, b - shift)]
    grids = [(t["main"], *t["manifest"]["origin_enh"][:2]) for t in tiles]
    report = {"centre": compare(centre, grids), "side": compare(sides, grids)}
    need(report["centre"]["outside"] == 0, "道路中線超出套件範圍")
    for label, key in (("中線", "centre"), ("路緣", "side")):
        item = report[key]
        need(item["max_m"] <= HEIGHT_LIMIT, f"路面與剖面高差 {item['max_m']:.4f} m 超過 {HEIGHT_LIMIT} m，{label} {item['at_en']}")
    return report


def _bridges(edges: dict, nodes: dict, tiles: list[dict]) -> dict | None:
    """橋面不得低於地形，且本格的橋面模型須與路面節點等高、蓋滿路寬。"""
    spans = [x for x in edges.values() if "bridge" in x]
    if not spans:
        need(not any(t["dressing"] and t["dressing"]["bridge"] for t in tiles), "有橋面模型但沒有橋梁路段")
        return None
    grids = {t["manifest"]["tile_id"]: t for t in tiles}
    trees = {}
    low, high, gap, spot = math.inf, -math.inf, 0.0, None
    for edge in spans:
        need(isinstance(edge["bridge"], str) and edge["bridge"].strip(), f"橋名無效：{edge['id']}")
        a, b = np.array(nodes[edge["from"]], float), np.array(nodes[edge["to"]], float)
        d = (b - a)[:2] / math.dist(a[:2], b[:2])
        shift = np.array([-d[1], d[0], 0]) * edge["width_m"] / 2
        centre = tile_id(*((a + b) / 2)[:2])
        need(centre in grids, "橋梁超出套件範圍")
        if centre not in trees:
            tile = grids[centre]
            need(tile["dressing"] and tile["dressing"]["bridge"], f"{centre} 缺少橋面模型")
            west, south = tile["manifest"]["origin_enh"][:2]
            p = np.concatenate([_faces(x, "橋面") for x in tile["dressing"]["bridge"]])
            trees[centre] = cKDTree(np.stack([p[:, 0] + west, south - p[:, 2], p[:, 1]], axis=1))
        for point in (a, b):
            # 橋面頂緣在路緣外 0.5 m。斷面方向取自前後節點，容許 10 cm 水平差
            edge_points = np.array([point + shift * (1 + 1 / edge["width_m"]), point - shift * (1 + 1 / edge["width_m"])])
            far, k = trees[centre].query(edge_points)
            top = trees[centre].data[k]
            flat = np.hypot(*(top[:, :2] - edge_points[:, :2]).T).max()
            need(flat <= 0.1, f"橋面模型沒有蓋住路面，位置 {point[:2].tolist()}")
            gap = max(gap, float(np.abs(top[:, 2] - point[2]).max()))
        t = np.linspace(0, 1, 5)[:, None]
        line = np.concatenate([p + t * (q - p) for p, q in ((a, b), (a + shift, b + shift), (a - shift, b - shift))])
        for tile in tiles:
            west, south = tile["manifest"]["origin_enh"][:2]
            x, y = line[:, 0] - west, line[:, 1] - south
            k = (x >= 0) & (y >= 0) & (x <= SIZE) & (y <= SIZE)
            if k.any():
                above = line[k, 2] - triangle_heights(tile["main"], x[k], y[k])
                if above.min() < low:
                    spot = [round(float(v), 1) for v in line[k][int(above.min(axis=0).argmin() if above.ndim > 1 else above.argmin())][:2]]
                low, high = min(low, float(above.min())), max(high, float(above.max()))
    need(low >= -HEIGHT_LIMIT, f"地形穿出橋面 {-low:.3f} m，位置 {spot}")
    need(gap <= HEIGHT_LIMIT, f"橋面模型與路面高差 {gap:.3f} m")
    return {"names": sorted({x["bridge"] for x in spans}), "edges": len(spans), "above_ground_m": [round(low, 3), round(high, 3)], "deck_error_m": round(gap, 4)}


def _tunnels(edges: dict, nodes: dict, tiles: list[dict]) -> dict | None:
    """洞內不得有地形。擋在洞裡的地形方格須列入 terrain_holes.json，路面須與洞壁模型的底面等高。"""
    spans = [x for x in edges.values() if "tunnel" in x]
    grids = {t["manifest"]["tile_id"]: t for t in tiles}
    if not spans:
        need(not any(t["dressing"] and t["dressing"].get("tunnel") for t in tiles), "有隧道模型但沒有隧道路段")
        return None
    trees, used, gap, cover = {}, {k: set() for k in grids}, 0.0, -math.inf
    for edge in spans:
        need(isinstance(edge["tunnel"], str) and edge["tunnel"].strip(), f"隧道名無效：{edge['id']}")
        a, b = np.array(nodes[edge["from"]], float), np.array(nodes[edge["to"]], float)
        d = (b - a)[:2] / math.dist(a[:2], b[:2])
        side, centre = np.array([-d[1], d[0]]), tile_id(*((a + b) / 2)[:2])
        need(centre in grids, "隧道超出套件範圍")
        if centre not in trees:
            tile = grids[centre]
            need(tile["dressing"] and tile["dressing"].get("tunnel"), f"{centre} 缺少隧道模型")
            west, south = tile["manifest"]["origin_enh"][:2]
            p = np.concatenate([_faces(x, "隧道") for x in tile["dressing"]["tunnel"]])
            trees[centre] = cKDTree(np.stack([p[:, 0] + west, south - p[:, 2], p[:, 1]], axis=1))
        half = edge["width_m"] / 2
        for point in (a, b):
            for up in (0, 5):  # 路面與淨高 5 m 的四個內角
                corners = np.array([[*(point[:2] + k * side * (half + 0.5)), point[2] + up] for k in (1, -1)])
                far = trees[centre].query(corners)[0].max()
                need(far <= 0.1, f"隧道模型與路面不合 {far:.3f} m，位置 {point[:2].tolist()}")
                gap = max(gap, float(far))
        t = np.linspace(0, 1, 3)
        at = np.array([a + k * (b - a) + [*(side * x), 0] for k in t for x in np.linspace(-half, half, 15)])
        for name, tile in grids.items():
            west, south = tile["manifest"]["origin_enh"][:2]
            x, y = at[:, 0] - west, at[:, 1] - south
            k = (x >= 0) & (y >= 0) & (x < SIZE) & (y < SIZE)
            if k.any():
                rise = triangle_heights(tile["main"], x[k], y[k]) - at[k, 2]
                rise = rise if rise.ndim == 1 else np.stack([rise.min(axis=0), rise.max(axis=0)])
                cover = max(cover, float(rise.max()))
                used[name] |= {(int(p), int(q)) for p, q, bad in zip(x[k], y[k], np.atleast_2d((rise > 0.05) & (rise < 4.95)).any(axis=0)) if bad}
    holes = 0
    line = cKDTree(np.array([nodes[x[k]][:2] for x in spans for k in ("from", "to")], float))
    for name, tile in grids.items():
        listed = {tuple(x) for x in (tile["dressing"] or {}).get("holes", [])}
        west, south = tile["manifest"]["origin_enh"][:2]
        need(used[name] <= listed, f"{name} 隧道內有地形擋住：{sorted(used[name] - listed)[:3]}")
        need(all(0 <= x < SIZE and 0 <= y < SIZE for x, y in listed), f"{name} 挖空方格超出本格")
        if listed:
            need(line.query(np.array(sorted(listed)) + [west + 0.5, south + 0.5])[0].max() <= max(x["width_m"] for x in spans) / 2 + 2.5, f"{name} 挖空方格離隧道太遠")
        holes += len(listed)
    return {"names": sorted({x["tunnel"] for x in spans}), "edges": len(spans), "floor_error_m": round(gap, 4), "cover_max_m": round(cover, 2), "holes": holes}


def _probes(probes: list, main: np.ndarray, west: int, south: int, bridge: dict) -> None:
    """探針須符合 UE 軸向約定，且高程與該處地形相符，可抓出轉置或翻轉。"""
    need(isinstance(probes, list) and probes, "probes.json 沒有探針")
    for probe in probes:
        e, n, h = probe["enh"]
        expected = (100 * (n - south), 100 * (e - west), 100 * h)
        need(len(probe["ue_cm"]) == 3 and all(abs(x - y) <= PROBE_LIMIT_CM for x, y in zip(probe["ue_cm"], expected)), f"探針座標不符：{probe['name']}")
        need(0 <= e - west <= SIZE and 0 <= n - south <= SIZE, f"探針不在本格：{probe['name']}")
        if "node" in probe:  # 橋上的跨界點，地形在橋下
            need(probe["node"] in bridge and np.abs(np.subtract(bridge[probe["node"]], probe["enh"])).max() <= 0.0006, f"橋上探針與節點不符：{probe['name']}")
            continue
        ground = triangle_heights(main, np.array([e - west], float), np.array([n - south], float))
        need(np.abs(ground - h).max() <= HEIGHT_LIMIT, f"探針高程與地形不符：{probe['name']}")


def _dressing(folder: Path, listed: set, west: int, south: int) -> dict | None:
    """讀取 assets.json 與地表分類。0.1.0 沒有這些檔案。"""
    if "assets.json" not in listed:
        return None
    data = _load(folder / "assets.json")
    assets = {x["asset"]: x for x in data["assets"]}
    need(len(assets) == len(data["assets"]), "assets.json 素材重複")
    for item in assets.values():
        need(item["placement"] in ("ground", "tile"), f"擺放方式無效：{item['asset']}")
        need(item["lods"] and item["lods"][0] == item["asset"], f"LOD0 與素材名稱不符：{item['asset']}")
        need(set(item["lods"]) <= listed, f"LOD 未列入清單：{item['asset']}")
    if "landcover" not in data:  # 只有橋面，尚未擺放場景
        need(set(assets) <= {"bridge.glb", "tunnel.glb"}, "只有橋面與隧道模型可以省略地表分類")
        return {"assets": assets, "bridge": glb.read((folder / "bridge.glb").read_bytes()) if "bridge.glb" in assets else None, "bare": True} | (
            {"tunnel": glb.read((folder / "tunnel.glb").read_bytes()), "holes": _load(folder / "terrain_holes.json")["cells"]} if "tunnel.glb" in assets else {})
    need({"landcover.tif", "road.glb"} <= listed, "缺少路面或地表分類")
    cover = _terrain(folder / "landcover.tif", west, south + SIZE, SIZE + 1, "uint8")
    unknown = set(np.unique(cover).astype(int)) - {x["value"] for x in data["landcover"]}
    need(not unknown, f"地表分類未定義：{sorted(unknown)}")
    code = [x["value"] for x in data["landcover"] if x["name"] == "路面"]
    need(len(code) == 1, "地表分類沒有路面")
    return {"bare": False, "bridge": glb.read((folder / "bridge.glb").read_bytes()) if "bridge.glb" in listed else None,
            "assets": assets, "cover": cover, "road_class": code[0], "road": glb.read((folder / "road.glb").read_bytes()),
            "guard": glb.read((folder / "guardrail.glb").read_bytes()) if "guardrail.glb" in listed else None}


def _instances(tile: dict, line: np.ndarray, width: float) -> int:
    """地面素材須貼地、不重疊，並離開路面與路肩。"""
    west, south = tile["manifest"]["origin_enh"][:2]
    assets = tile["dressing"]["assets"] if tile["dressing"] else {}
    ground = []
    for thing in tile["instances"]:
        item = assets.get(thing["asset"])
        need(item is not None or not assets, f"素材沒有說明：{thing['asset']}")
        if item and item["placement"] == "tile":
            need(thing["enh"] == [west, south, 0] and thing["yaw_deg"] == 0 and thing["scale"] == 1, f"整格素材位置不符：{thing['asset']}")
        else:
            ground.append(thing)
    names = [x["asset"] for x in tile["instances"]]
    for name in (k for k, x in assets.items() if x["placement"] == "tile"):
        need(names.count(name) == 1, f"整格素材須恰好擺放一次：{name}")
    if not ground:
        return 0
    enh = np.array([x["enh"] for x in ground], float)
    gap = np.abs(triangle_heights(tile["main"], enh[:, 0] - west, enh[:, 1] - south) - enh[:, 2]).max(axis=0)
    k = int(gap.argmax())
    need(gap[k] <= HEIGHT_LIMIT, f"素材未貼地 {gap[k]:.4f} m：{ground[k]['asset']}，位置 {enh[k, :2].tolist()}")
    need(len({(x["asset"], *x["enh"][:2]) for x in ground}) == len(ground), "同一位置重複擺放素材")
    near = cKDTree(line).query(enh[:, :2])[0]
    k = int(near.argmin())
    need(near[k] >= width / 2 + CLEARANCE, f"素材侵入道路：{ground[k]['asset']}，位置 {enh[k, :2].tolist()}")
    return len(ground)


def _outline(low, high, thing) -> np.ndarray:
    """素材的平面矩形旋轉後的四角。"""
    a = math.radians(thing["yaw_deg"])
    corners = np.array([(low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1])], float) * thing["scale"]
    return corners @ np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]) + thing["enh"][:2]


def _border(corners: np.ndarray) -> np.ndarray:
    """四邊每 0.25 m 以內取一點。"""
    t = np.linspace(0, 1, 81)[:-1, None]
    return np.concatenate([a + t * (b - a) for a, b in zip(corners, np.roll(corners, -1, axis=0))])


def _overlap(a: np.ndarray, b: np.ndarray, slack: float = 0.05) -> bool:
    """兩矩形是否重疊超過 slack（分離軸）。"""
    for box in (a, b):
        for k in (0, 1):
            axis = (box[k + 1] - box[k]) / np.linalg.norm(box[k + 1] - box[k])
            p, q = a @ axis, b @ axis
            if min(p.max(), q.max()) - max(p.min(), q.min()) <= slack:
                return False
    return True


def _buildings(tiles: list[dict], line: np.ndarray, width: float) -> int:
    """建物不得重疊、懸空、埋入地面或侵入道路。含陽台與屋簷的範圍用於道路淨距。"""
    tree, found = cKDTree(line), []
    for tile in tiles:
        for thing in tile["instances"]:
            item = tile["dressing"]["assets"][thing["asset"]]
            if "footprint_m" not in item:
                continue
            half = np.array(item["footprint_m"]) / 2
            base = _outline(-half, half, thing)
            where = f"{thing['asset']}，位置 {thing['enh'][:2]}"
            need(tree.query(_border(_outline(*item["extent_en"], thing)))[0].min() >= width / 2 + CLEARANCE, f"建物侵入道路：{where}")
            ground, seen = _border(base), 0
            for other in tiles:
                west, south = other["manifest"]["origin_enh"][:2]
                x, y = ground[:, 0] - west, ground[:, 1] - south
                k = (x >= 0) & (y >= 0) & (x <= SIZE) & (y <= SIZE)
                seen += int(k.sum())
                if k.any():
                    gap = thing["enh"][2] - triangle_heights(other["main"], x[k], y[k])
                    need(gap.max() <= item["sink_m"], f"建物懸空 {gap.max():.2f} m：{where}")
                    need(-gap.min() <= 0.5, f"建物埋入 {-gap.min():.2f} m：{where}")
            need(seen >= len(ground), f"建物超出套件範圍：{where}")
            for before, name in found:
                need(not _overlap(before, base), f"建物重疊：{where} 與 {name}")
            found.append((base, where))
    return len(found)


def _faces(part: glb.Part, label: str) -> np.ndarray:
    """檢查數值與面向，回傳頂點。"""
    p, i = part.positions.astype(float), part.indices.reshape(-1, 3)
    need(np.isfinite(p).all() and i.max() < len(p), f"{label}模型數值無效")
    face = np.cross(p[i[:, 1]] - p[i[:, 0]], p[i[:, 2]] - p[i[:, 0]])
    need(((face * part.normals[i[:, 0]]).sum(axis=1) > 0).all(), f"{label}法線或面向不符：{part.material}")
    return p


def _guardrail(tiles: list[dict], line: np.ndarray, width: float) -> dict | None:
    """護欄須離開路面、立在地形上，且跨格處鋼板頂點相同。"""
    have = [t["dressing"]["guard"] is not None for t in tiles]
    if not any(have):
        return None
    need(all(have), "部分區塊缺少護欄")
    tree, near, tops, borders, reach = cKDTree(line), math.inf, [], [], width / 2 + CLEARANCE
    for tile in tiles:
        west, south = tile["manifest"]["origin_enh"][:2]
        p = np.concatenate([_faces(x, "護欄") for x in tile["dressing"]["guard"]])
        x, y = p[:, 0], -p[:, 2]
        # 跨界斷面垂直於道路，不與格線平行，因此可略為伸入鄰格
        need((x >= -reach).all() and (x <= SIZE + reach).all() and (y >= 0).all() and (y <= SIZE).all(), "護欄超出本格")
        inside = (x >= 0) & (x <= SIZE)
        near = min(near, float(tree.query(np.stack([x + west, y + south], axis=1))[0].min()))
        above = p[inside, 1] - triangle_heights(tile["main"], x[inside], y[inside])
        tops.append(float(above.max()))
        borders.append({e: {tuple(q) for q in np.round(p[np.abs(x - e) <= reach] + [west, 0, 0], 3)} for e in (0, SIZE)})
    need(near >= width / 2 + 0.5, f"護欄太靠近路面，離中線 {near:.2f} m")
    need(0.6 <= min(tops) and max(tops) <= 0.9, f"護欄高度 {max(tops):.2f} m 不在 0.6–0.9 m")
    for k, tile in enumerate(tiles):
        for link in tile["manifest"]["neighbors"]:
            if link["edge"] == "east":
                other = next((j for j, t in enumerate(tiles) if t["manifest"]["tile_id"] == link["tile_id"]), None)
                if other is None:  # 鄰格未擺場景
                    continue
                a, b = borders[k][SIZE], borders[other][0]
                need((not a and not b) or len(a & b) >= 10, "跨界處護欄沒有接合")
    return {"from_centre_m": round(near, 3), "top_m": round(max(tops), 3)}


def _road_mesh(tiles: list[dict]) -> dict:
    """路面模型須蓋住地形，抬升不超過門檻，且跨格處頂點相同。"""
    grids = [(t["main"], *t["manifest"]["origin_enh"][:2]) for t in tiles]
    low, high, ends = math.inf, -math.inf, []
    for tile in tiles:
        if tile["dressing"]["bare"]:
            ends.append(np.zeros((0, 3)))
            continue
        west, south = tile["manifest"]["origin_enh"][:2]
        rows = []
        for part in tile["dressing"]["road"]:
            p = _faces(part, "路面")
            top = p[part.normals[:, 1] > 0.9]
            rows.append(np.stack([top[:, 0] + west, south - top[:, 2], top[:, 1]], axis=1))
        points = np.concatenate(rows)
        seen = np.zeros(len(points), bool)
        for grid, w, s in grids:
            x, y = points[:, 0] - w, points[:, 1] - s
            inside = (x >= 0) & (y >= 0) & (x <= SIZE) & (y <= SIZE)
            gap = points[inside, 2] - triangle_heights(grid, x[inside], y[inside])
            low, high, seen = min(low, float(gap.min(initial=math.inf))), max(high, float(gap.max(initial=-math.inf))), seen | inside
        need(seen.all(), "路面模型超出套件範圍")
        ends.append(np.unique(points.round(3), axis=0))
    need(low > 0, f"路面模型低於地形 {-low:.4f} m")
    need(high <= ROAD_LIFT_LIMIT, f"路面模型高於地形 {high:.4f} m，超過 {ROAD_LIFT_LIMIT} m")
    return {"above_ground_m": [round(low, 4), round(high, 4)], "points": ends}


def _dressed(tiles: list[dict], nodes: dict, edges: dict) -> dict | None:
    # 只有橋面、明確標示未擺場景的區塊，可與已擺場景的區塊同組
    some = [t["dressing"] is not None for t in tiles]
    have = [ok and not t["dressing"]["bare"] for ok, t in zip(some, tiles)]
    need(all(some) or not any(have), "部分區塊缺少素材說明")
    width = max(x["width_m"] for x in edges.values())
    line = np.array([x[:2] for x in nodes.values()], float)
    counts = [_instances(t, line, width) for t in tiles]
    if not any(have):
        return None
    built = _buildings(tiles, line, width)
    mesh = _road_mesh(tiles)
    points = mesh.pop("points")
    for k, tile in enumerate(tiles):
        if not have[k]:
            continue
        west, south = tile["manifest"]["origin_enh"][:2]
        cover = tile["dressing"]["cover"]
        code = tile["dressing"]["road_class"]
        need((cover == code).any(), "地表分類沒有路面")
        for e, n in line:
            x, y = round(e - west), round(n - south)
            need(not (0 <= x <= SIZE and 0 <= y <= SIZE) or cover[y, x] == code, f"道路中線的地表分類不符，位置 {[e, n]}")
        for link in tile["manifest"]["neighbors"]:
            other = next(j for j, t in enumerate(tiles) if t["manifest"]["tile_id"] == link["tile_id"])
            pick = {"east": np.s_[:, -1], "west": np.s_[:, 0], "north": np.s_[-1, :], "south": np.s_[0, :]}
            need(not have[other] or np.array_equal(cover[pick[link["edge"]]], tiles[other]["dressing"]["cover"][pick[OPPOSITE[link["edge"]]]]), "共用邊地表分類不一致")
            # 跨界斷面的兩側路緣必須在兩格都有同樣的頂點
            # 鄰格沒有路面模型時，本格的斷面仍須鋪到格線
            axis, limit = {"east": (0, west + SIZE), "north": (1, south + SIZE)}.get(link["edge"], (0, None))
            if not have[other]:
                axis, limit = {"west": (0, west), "south": (1, south)}.get(link["edge"], (axis, limit))
            for node in (x for x in nodes.values() if x[axis] == limit):
                pair = [p[np.hypot(p[:, 0] - node[0], p[:, 1] - node[1]) <= width / 2 + 0.01] for p in (points[k], points[other if have[other] else k])]
                shared = {tuple(p) for p in pair[0]} & {tuple(p) for p in pair[1]}
                spread = max((math.dist(a[:2], b[:2]) for a in shared for b in shared), default=0)
                need(abs(spread - width) <= 0.01, "跨界處路面模型沒有接合")
    guard = _guardrail([t for t, ok in zip(tiles, have) if ok], line, width)
    return mesh | {"placed": counts} | ({"buildings": built} if built else {}) | ({"guardrail": guard} if guard else {})


def verify(release_path: Path) -> dict:
    """驗證整組套件。欄位缺漏或型別錯誤一律視為拒收，不讓例外外洩。"""
    try:
        return _verify(release_path)
    except VerifyError:
        raise
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError) as error:
        raise VerifyError(f"內容結構錯誤：{type(error).__name__} {error}") from error


def _verify(release_path: Path) -> dict:
    release = _load(release_path)
    root, tiles = release_path.parent, []
    need(release.get("manifests"), "候選清單沒有區塊")
    for item in release["manifests"]:
        need(_safe(item["path"]) and item["path"].endswith("/manifest.json"), f"路徑不安全：{item['path']}")
        path = root / item["path"]
        need(path.is_file(), f"缺少清單：{item['path']}")
        need(digest(path) == item["sha256"], f"清單摘要不符：{item['path']}")
        folder = path.parent
        manifest = _manifest(folder)
        west, south = manifest["origin_enh"][:2]
        main = _terrain(folder / "terrain.tif", west, south + SIZE, SIZE + 1)
        ring = _terrain(folder / "terrain_ring.tif", west - 1, south + SIZE + 1, SIZE + 3)
        need(np.array_equal(ring[1:-1, 1:-1], main), f"{manifest['tile_id']} 外圈內部與主檔不一致")
        listed = {x["path"] for x in manifest["files"]}
        instances = _load(folder / "instances.json")
        for thing in instances:
            need(thing["asset"] in listed, f"素材未列入清單：{thing['asset']}")
            need(tile_id(*thing["enh"][:2]) == manifest["tile_id"], "素材錨點不在本格")
            need(thing["scale"] > 0, f"素材比例非正：{thing['asset']}")
        probes = _load(folder / "probes.json") if "probes.json" in listed else None
        routes = [_load(folder / x) for x in sorted(listed) if x.startswith("route")]
        tiles.append({"manifest": manifest, "main": main, "ring": ring, "probes": probes, "roads": _load(folder / "roads.json"), "routes": routes,
                      "instances": instances, "dressing": _dressing(folder, listed, west, south)})

    by_id = {t["manifest"]["tile_id"]: t for t in tiles}
    need(len(by_id) == len(tiles), "區塊重複")
    seams = []
    for name, tile in by_id.items():
        for link in tile["manifest"]["neighbors"]:
            other = by_id.get(link["tile_id"])
            need(other is not None, f"缺少相依鄰格：{link['tile_id']}")
            need(other["manifest"]["version"] == link["version"], f"鄰格版本不符：{link['tile_id']}")
            need(link["edge"] in SHIFT, "鄰接方向無效")
            offset = np.subtract(other["manifest"]["origin_enh"][:2], tile["manifest"]["origin_enh"][:2])
            need(tuple(offset) == SHIFT[link["edge"]], f"鄰接方向不符：{name}")
            back = {"tile_id": name, "version": tile["manifest"]["version"], "edge": OPPOSITE[link["edge"]]}
            need(back in other["manifest"]["neighbors"], f"鄰格未互列：{name}")
            seams.append(_seam(tile, other, link["edge"]))
    for a, b in combinations(tiles, 2):
        gap = np.abs(np.subtract(a["manifest"]["origin_enh"][:2], b["manifest"]["origin_enh"][:2]))
        listed = any(x["tile_id"] == b["manifest"]["tile_id"] for x in a["manifest"]["neighbors"])
        need(sorted(gap) != [0, SIZE] or listed, "相鄰區塊未宣告相依")
    for s in seams:
        need(s["height_m"] <= HEIGHT_LIMIT, f"共用邊高差 {s['height_m']:.4f} m 超過 {HEIGHT_LIMIT} m，位置 {s['height_at_en']}")
        need(s["normal_deg"] <= NORMAL_LIMIT, f"共用邊法線差 {s['normal_deg']:.4f}° 超過 {NORMAL_LIMIT}°，位置 {s['normal_at_en']}")

    nodes, edges = _roads(tiles)
    need(all(t["routes"] == tiles[0]["routes"] for t in tiles), "各格路線檔不一致")
    need(len({t["manifest"]["route_revision"] for t in tiles}) == 1, "路線版本混用")
    routes = {}
    for route in tiles[0]["routes"]:
        need(route["route_id"] not in routes, f"路線 ID 重複：{route['route_id']}")
        routes[route["route_id"]] = _route(route, tiles[0]["manifest"]["route_revision"], nodes, edges)
    dry = {k: x for k, x in edges.items() if "bridge" not in x and "tunnel" not in x}
    need(dry, "路線全在橋上")
    profile = _profile(dry, nodes, tiles)
    bridges = _bridges(edges, nodes, tiles)
    tunnels = _tunnels(edges, nodes, tiles)
    raised = {x[k]: nodes[x[k]] for x in edges.values() if "bridge" in x or "tunnel" in x for k in ("from", "to")}
    dressed = _dressed(tiles, nodes, edges)
    for tile in tiles:
        if tile["probes"] is not None:
            _probes(tile["probes"], tile["main"], *tile["manifest"]["origin_enh"][:2], raised)
    return {
        "release": release["release"], "version": release["version"], "tiles": list(by_id),
        "seam_height_m": max((s["height_m"] for s in seams), default=0.0),
        "seam_normal_deg": round(max((s["normal_deg"] for s in seams), default=0.0), 6),
        "road_surface_m": max(profile["centre"]["max_m"], profile["side"]["max_m"]),
        "seams": seams, "road_profile": profile,
        "height_range_m": [round(float(min(t["main"].min() for t in tiles)), 3), round(float(max(t["main"].max() for t in tiles)), 3)],
        "nodes": len(nodes), "edges": len(edges), "routes": routes,
    } | ({"bridges": bridges} if bridges else {}) | ({"tunnels": tunnels} if tunnels else {}) | ({"scenery": dressed} if dressed else {})
