"""在已驗收的實景區塊上擺放素材，另出新版。地形、道路與路線檔逐位元組沿用舊版。"""

import json
import math
import random
import shutil
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from scipy.spatial import cKDTree

from . import package, scenery
from .crs import tile_id
from .profile_check import triangle_heights
from .verify import verify

WORLD = Path(__file__).parents[3]
PACKS = {
    "plants": WORLD / "plants/0.1.0/plants.json", "mahogany": WORLD / "mahogany/0.1.0/plants.json",
    "houses": WORLD / "houses/0.1.0/houses.json", "signals": WORLD / "signals/0.1.0/signals.json",
}
KEEP = ("terrain.tif", "terrain_ring.tif", "roads.json", "route.json", "route_reverse.json", "probes.json")
SIZE = package.SIZE
SINK = 0.3  # 房屋基礎埋入深度
ROW, AISLE = 2.0, 1.8  # 茶行每段長度與行距
PALM = 2.6
MIX = [["mahogany_a", 0.5, 0.9, 1.05], ["mahogany_b", 0.35, 0.9, 1.05], ["mahogany_c", 0.15, 0.9, 1.05]]  # 素材、比例、最小與最大縮放
FIELD_CLEAR = 6.5  # 園區離道路中線
BASIS = {
    "tea": ("茶園", "2025 年正射影像的條狀紋理，目視判讀", ["作物種類", "範圍", "行向與行距", "2023 年是否相同"]),
    "areca": ("檳榔園", "2025 年正射影像的樹冠紋理，目視判讀", ["作物種類", "範圍", "株距與株高", "2023 年是否相同"]),
    "house": ("房屋", "2025 年正射影像的屋頂位置，目視判讀", ["建物類型與外觀", "樓層與尺寸", "正面朝向", "2023 年是否相同"]),
    "tree": ("行道樹", "依沿線街景研判有路樹，間距與位置由程式排列", ["樹種（暫定大葉桃花心木，未確認）", "位置、數量與間距", "株高"]),
    "signal": ("台 9 線與花 61 路口號誌", "Mapillary 街景與正射影像量測，誤差約 1–2 m，見 world/signals/README.md", ["燈頭 C3 的方向", "燈桿 D 是否有直式燈頭", "時相", "燈桿 A 位置受樹冠遮蔽"]),
}


class SceneError(ValueError):
    """配置不合格，拒絕產生。"""


def inside(points: np.ndarray, outline) -> np.ndarray:
    """點是否在多邊形內（射線法）。"""
    x, y = points[:, 0], points[:, 1]
    hit = np.zeros(len(points), bool)
    for (x0, y0), (x1, y1) in zip(outline, [*outline[1:], outline[0]]):
        cross = (y0 > y) != (y1 > y)
        hit[cross] ^= x[cross] < (x1 - x0) * (y[cross] - y0) / (y1 - y0) + x0
    return hit


def turned(box, at, yaw) -> np.ndarray:
    """素材座標的矩形（東、北範圍）旋轉後的四角。yaw 由北順時針。"""
    (x0, y0), (x1, y1) = box
    a = math.radians(yaw)
    corners = np.array([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], float)
    return corners @ np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]) + at


class Site:
    """兩格合併後的地形與道路，座標為 EPSG:3826。"""

    def __init__(self, folders: dict[str, Path], width: float):
        self.tiles, nodes, edges = {}, {}, {}
        for name, folder in folders.items():
            west, south = (int(v) * SIZE for v in name.split("_")[1:])
            data = json.loads((folder / "roads.json").read_text("utf-8"))
            if (folder / "bridge.glb").exists() or len(list(folder.glob("route*.json"))) > 2 or any("-n0-" in x["id"] for x in data["nodes"]):
                raise SceneError(f"{name} 含道路網，場景工具尚不支援")
            nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
            edges |= {x["id"]: x for x in data["edges"]}
            self.tiles[name] = (west, south, _terrain(folder / "terrain.tif"))
            order = json.loads((folder / "route.json").read_text("utf-8"))["ordered_edges"]
        path = [edges[order[0]]["from"]] + [edges[k]["to"] for k in order]
        enh = np.array([nodes[k] for k in path], float)
        mileage = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(enh[:, :2], axis=0).T))])
        self.width = width
        self.track = scenery.Track(_Line(enh, width, mileage))
        self.tree = cKDTree(self.track.at(np.linspace(0, mileage[-1], round(mileage[-1] * 4) + 1)))

    def height(self, points) -> np.ndarray:
        points = np.atleast_2d(np.asarray(points, float))
        out = np.full(len(points), np.nan)
        for west, south, z in self.tiles.values():
            x, y = points[:, 0] - west, points[:, 1] - south
            k = (x >= 0) & (y >= 0) & (x <= SIZE) & (y <= SIZE)
            if k.any():
                out[k] = triangle_heights(z, x[k], y[k]).mean(axis=0)
        return out

    def steep(self, points, reach=1.0) -> np.ndarray:
        """周圍 reach 公尺的坡度比，範圍外為無限大。"""
        h = [self.height(points + move) for move in ((reach, 0), (-reach, 0), (0, reach), (0, -reach))]
        slope = np.hypot(h[0] - h[1], h[2] - h[3]) / (2 * reach)
        return np.where(np.isnan(slope), np.inf, slope)

    def road(self, points) -> np.ndarray:
        return self.tree.query(np.atleast_2d(points))[0]


class _Line:
    """Track 需要的中線資料。"""

    def __init__(self, enh, width, mileage):
        self.enh, self.width, self.mileage = enh, width, mileage


def _terrain(path: Path) -> np.ndarray:
    with rasterio.open(path) as source:
        return source.read(1)[::-1].astype(float)


def _extent(path: Path) -> tuple:
    """LOD0 的東、北範圍，含陽台與屋簷。"""
    raw = path.read_bytes()
    doc = json.loads(raw[20 : 20 + int.from_bytes(raw[12:16], "little")])
    spans = [doc["accessors"][p["attributes"]["POSITION"]] for m in doc["meshes"] for p in m["primitives"]]
    low, high = np.min([s["min"] for s in spans], axis=0), np.max([s["max"] for s in spans], axis=0)
    return (float(low[0]), float(-high[2])), (float(high[0]), float(-low[2]))


def library() -> dict:
    """四組素材，附來源資料夾與說明。"""
    found = {}
    for pack, path in PACKS.items():
        for item in json.loads(path.read_text("utf-8"))["assets"]:
            found[item["asset"]] = {"folder": path.parent, "pack": pack} | item
    return found


def _tea(site, outline, blocked, reach):
    """平行第一邊的茶行，兩端以單株收尾。"""
    a, b = np.array(outline[0], float), np.array(outline[1], float)
    along = (b - a) / math.dist(a, b)
    across = np.array([-along[1], along[0]])
    yaw = math.degrees(math.atan2(along[0], along[1])) % 360
    q = np.array(outline, float) - a
    s0, s1, t0, t1 = (q @ along).min(), (q @ along).max(), (q @ across).min(), (q @ across).max()
    out = []
    for t in np.arange(t0 + 1.0, t1 - 0.9, AISLE):
        centre = a + along * np.arange(s0 + ROW / 2, s1, ROW)[:, None] + across * t
        ends = np.concatenate([centre - along * 1.4, centre + along * 1.4])
        good = inside(ends, outline).reshape(2, -1).all(axis=0) & (site.road(ends).reshape(2, -1).min(axis=0) >= FIELD_CLEAR)
        good &= (site.road(centre) <= reach) & (site.steep(centre) <= 0.12) & ~blocked(centre, 2.0)
        good &= centre[:, 1] % SIZE > 0
        for k in np.flatnonzero(good):
            out.append(("tea_row", centre[k], yaw, 1.0))
            for side, sign in ((k - 1, -1), (k + 1, 1)):
                if not 0 <= side < len(good) or not good[side]:
                    out.append(("tea_bush", centre[k] + sign * along, 0.0, 1.0))
    return out


def _palms(site, outline, blocked, reach, rng):
    low, high = np.min(outline, axis=0), np.max(outline, axis=0)
    out = []
    for x in np.arange(low[0] + 1, high[0], PALM):
        for y in np.arange(low[1] + 1, high[1], PALM):
            dx, dy, skip, kind, yaw, scale = (rng.random() for _ in range(6))
            p = np.array([[x + 0.5 * dx - 0.25, y + 0.5 * dy - 0.25]])
            if skip < 0.06 or not inside(p, outline)[0] or not FIELD_CLEAR + 0.5 <= site.road(p)[0] <= reach or site.steep(p)[0] > 0.3 or blocked(p, 2.0)[0]:
                continue
            out.append(("areca_a" if kind < 0.45 else "areca_b" if kind < 0.85 else "areca_c", p[0], 360 * yaw, 0.9 + 0.2 * scale))
    return out


def _street(site, plan, blocked, rng):
    """道路兩側的行道樹，避開房屋、路口與跨界處。"""
    out, length, mix = [], site.track.s[-1], plan.get("mix", MIX)
    if abs(sum(x[1] for x in mix) - 1) > 1e-9 or not all(0.5 <= x[2] <= x[3] <= 1.2 for x in mix):
        raise SceneError("trees.mix 的比例或縮放無效")
    for side, name in ((1, "tree-west"), (-1, "tree-east")):
        for s in np.arange(6.0 + (side < 0) * plan["spacing_m"] / 2, length - 5, plan["spacing_m"]):
            skip, kind, yaw, scale, shift = (rng.random() for _ in range(5))
            if any(a <= s <= b for a, b in plan["gaps"]) or skip < 0.12:
                continue
            p = site.track.at(np.array([s + 1.6 * shift - 0.8]), side * plan["offset_m"])
            if site.steep(p)[0] > 0.35 or np.isnan(site.height(p)[0]) or blocked(p, 4.5)[0]:
                continue
            k = min(int(np.searchsorted(np.cumsum([x[1] for x in mix]), kind, side="right")), len(mix) - 1)
            asset, _, low, high = mix[k]
            out.append((name, asset, p[0], 360 * yaw, low + (high - low) * scale))
    return out


def arrange(layout: dict, site: Site, assets: dict) -> list[dict]:
    """全部實例，錨點貼地。同一組配置與素材永遠得到相同結果。"""
    origin, reach, rng = np.array(layout["origin"], float), layout["reach_m"], random.Random(20261225)
    shift = lambda outline: [tuple(np.array(p, float) + origin) for p in outline]
    placed, boxes = [], []

    def put(group, asset, at, yaw, scale=1.0):
        e, n = (round(float(v), 3) for v in at)
        h = site.height([(e, n)])[0]
        if np.isnan(h):
            raise SceneError(f"{group} 在地圖範圍外")
        placed.append({"asset": f"{asset}_lod0.glb", "enh": [e, n, round(float(h), 3)], "yaw_deg": round(float(yaw), 2) % 360,
                       "scale": round(float(scale), 3), "group": group})

    for house in layout["houses"]:
        at = np.array(house["at"], float) + origin
        put(house["group"], house["asset"], at, house["yaw_deg"])
        boxes.append((_extent(assets[house["asset"]]["folder"] / f"{house['asset']}_lod0.glb"), at, house["yaw_deg"]))
    for signal in layout["signals"]:
        at = np.array(signal["at"], float) + origin
        put(signal["group"], signal["asset"], at, 0.0)
        boxes.append((((-1, -1), (1, 1)), at, 0.0))

    def blocked(points, margin):
        """是否落在房屋或燈桿外擴 margin 的範圍內。"""
        hit = np.zeros(len(points), bool)
        for ((x0, y0), (x1, y1)), at, yaw in boxes:
            hit |= inside(points, turned(((x0 - margin, y0 - margin), (x1 + margin, y1 + margin)), at, yaw).tolist())
        return hit

    trees = _street(site, layout["trees"], blocked, rng)
    for tree in trees:
        put(*tree)
    trunks = cKDTree(np.array([t[2] for t in trees]))
    clear = lambda points, margin: blocked(points, margin) | (trunks.query(points)[0] < 3.0)
    for key in ("tea", "areca"):
        for field in layout[key]:
            outline = shift(field["outline"])
            items = _tea(site, outline, clear, reach) if key == "tea" else _palms(site, outline, clear, reach, rng)
            if not items and site.road(outline).min() < reach - 20:
                raise SceneError(f"{field['group']} 在擺放範圍內卻沒有植株")
            for item in items:
                put(field["group"], *item)
    return placed


def landcover(layout: dict, site: Site, west: int, south: int) -> np.ndarray:
    """逐格點分類，row 0 最南。"""
    n, e = np.mgrid[south : south + SIZE + 1, west : west + SIZE + 1]
    cells = np.stack([e.ravel(), n.ravel()], axis=1).astype(float)
    out = np.full(len(cells), 1, np.uint8)
    for key, kind in (("tea", 4), ("areca", 5)):
        for field in layout[key]:
            out[inside(cells, [tuple(np.add(p, layout["origin"])) for p in field["outline"]])] = kind
    distance = site.road(cells)
    out[distance <= site.width / 2 + scenery.SHOULDER] = 2
    out[distance <= site.width / 2] = 3
    return out.reshape(n.shape)


def _placements(mine: list[dict]) -> list[dict]:
    """逐群組說明依據、不確定項目與範圍。"""
    out = []
    for group in dict.fromkeys(x["group"] for x in mine):
        part = [x for x in mine if x["group"] == group]
        label, basis, doubt = BASIS[group.split("-")[0]]
        at = np.array([x["enh"][:2] for x in part])
        names = [x["asset"].split("_lod")[0] for x in part]
        out.append({"group": group, "kind": label, "inferred": True, "basis": basis, "uncertain": doubt,
                    "count": {k: names.count(k) for k in sorted(set(names))},
                    "bounds_en": [at.min(axis=0).tolist(), at.max(axis=0).tolist()]})
    return out


def read_layout(path: Path) -> dict:
    """讀取配置。有 extends 時以同資料夾的配置為底，只覆蓋列出的欄位。"""
    layout = json.loads(path.read_text("utf-8"))
    if "extends" not in layout:
        return layout
    under = json.loads((path.parent / layout.pop("extends")).read_text("utf-8"))
    if "extends" in under or not layout.keys() <= {"version", "trees"}:
        raise SceneError("extends 只能覆蓋 version 與 trees，且不可多層")
    return under | layout | {"trees": under["trees"] | layout.get("trees", {})}


def _write(root: Path, tiles: Path, layout: dict) -> Path:
    base, version, assets = layout["base"], layout["version"], library()
    release = json.loads((tiles / f"{layout['release']}-{base}.json").read_text("utf-8"))
    names = [x["path"].split("/")[0] for x in release["manifests"]]
    old = {name: tiles / name / base for name in names}
    for item in release["manifests"]:
        if package.digest(tiles / item["path"]) != item["sha256"]:
            raise SceneError(f"舊版清單摘要不符：{item['path']}")
    width = json.loads((old[names[0]] / "roads.json").read_text("utf-8"))["edges"][0]["width_m"]
    site = Site(old, width)
    placed = arrange(layout, site, assets)
    manifests = []
    for name in names:
        west, south, _ = site.tiles[name]
        folder, before = root / name / version, json.loads((old[name] / "manifest.json").read_text("utf-8"))
        folder.mkdir(parents=True)
        licenses = {x["path"]: x["license"] for x in before["files"] if x["path"] in KEEP}
        for file in KEEP:
            shutil.copyfile(old[name] / file, folder / file)
        mine = [x for x in placed if tile_id(*x["enh"][:2]) == name]
        listed = [{"asset": "road.glb", "placement": "tile", "lods": ["road.glb"], "collision": None}]
        (folder / "road.glb").write_bytes(scenery.road_mesh(site.track, west, south, SIZE))
        package.write_landcover(folder / "landcover.tif", landcover(layout, site, west, south), west, south + SIZE)
        for asset in sorted({x["asset"].split("_lod")[0] for x in mine}):
            item = assets[asset]
            for lod in item["lods"]:
                shutil.copyfile(item["folder"] / lod["path"], folder / lod["path"])
                if package.digest(folder / lod["path"]) != lod["sha256"]:
                    raise SceneError(f"素材摘要不符：{lod['path']}")
                licenses[lod["path"]] = "project-internal"
            entry = {"asset": f"{asset}_lod0.glb", "placement": "ground", "lods": [x["path"] for x in item["lods"]], "collision": item["collision"]}
            if item["pack"] == "houses":
                (x0, y0), (x1, y1) = _extent(item["folder"] / item["lods"][0]["path"])
                entry |= {"footprint_m": item["footprint_m"], "extent_en": [[round(x0, 3), round(y0, 3)], [round(x1, 3), round(y1, 3)]], "sink_m": SINK}
            if "heads" in item:
                entry["heads"] = item["heads"]
            listed.append(entry)
        package.write_json(folder / "assets.json", {"assets": listed, "landcover": [{"value": k, "name": v} for k, v in scenery.CLASSES.items()]})
        whole = [{"asset": "road.glb", "enh": [west, south, 0.0], "yaw_deg": 0, "scale": 1}]
        package.write_json(folder / "instances.json", whole + mine)
        derived = next(iter(licenses.values()))
        licenses |= dict.fromkeys(("road.glb", "landcover.tif"), derived) | dict.fromkeys(("assets.json", "instances.json"), "project-internal")
        meta = {k: v for k, v in before.items() if k != "files"} | {
            "version": version, "neighbors": [x | {"version": version} for x in before["neighbors"]],
            "base": {"version": base, "unchanged": list(KEEP)},
            "references": [layout["reference"]],
            "estimated": before["estimated"] + ["instances.*（逐群組見 placements）", "landcover.tif 茶園與檳榔園範圍", "road.glb 標線"],
            "placements": _placements(mine),
        }
        sha = package.write_manifest(folder, meta, licenses)
        manifests.append({"path": f"{name}/{version}/manifest.json", "sha256": sha})
    path = root / f"{layout['release']}-{version}.json"
    package.write_json(path, {"release": layout["release"], "version": version, "status": "candidate", "manifests": manifests})
    return path


def build(recipe: Path, tiles: Path, out: Path) -> dict:
    """在暫存資料夾產生並驗證，全部合格才移到 out。已有同版本時拒絕覆寫。"""
    layout = read_layout(recipe)
    out.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".scene-", dir=out))
    try:
        release = _write(staging, tiles, layout)
        report = verify(release)
        moves = [(p, out / p.relative_to(staging)) for p in [*staging.glob(f"tw121_*/{layout['version']}"), release]]
        for _, target in moves:
            if target.exists():
                raise FileExistsError(f"{target} 已存在，版本不可變")
        for source, target in moves:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
    finally:
        shutil.rmtree(staging)
    return report
