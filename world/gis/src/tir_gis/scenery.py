"""樣本 A 0.2.0 的路面、標線、地表分類與植栽。配置為虛構，只作管線與外觀測試。"""

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

from . import glb, package
from .crs import tile_id
from .road import Road, bilinear

PLANTS = Path(__file__).parents[3] / "plants" / "0.1.0"
LIFT = 0.015  # 路面高於地形，避免與地形同高而閃爍
CLASSES = {1: "草地", 2: "碎石路肩", 3: "路面", 4: "茶園", 5: "檳榔園"}
GRASS, GRAVEL, ASPHALT, TEA, ARECA = CLASSES
SHOULDER = 1.5
DASH, PERIOD = 4.0, 10.0  # 行車分向線：線段 4 m、間隔 6 m
MATERIALS = {
    "M_Road_Asphalt": (0.055, 0.056, 0.060, 1.0),
    "M_Road_White": (0.78, 0.78, 0.74, 1.0),
    "M_Road_Yellow": (0.80, 0.47, 0.03, 1.0),
}
# 橫斷面由左至右的分界（公尺，左為正），相鄰兩界之間為一條，互不重疊
EDGES = (3.5, 3.35, 3.20, 0.05, -0.05, -3.20, -3.35, -3.5)
STRIPS = ("Asphalt", "White", "Asphalt", None, "Asphalt", "White", "Asphalt")  # None 為虛線


@dataclass(frozen=True)
class Field:
    """沿道路的帶狀園區。side 1 為前進方向左側，里程與離中線距離單位為公尺。"""

    kind: int
    side: int
    start: float
    stop: float
    near: float
    far: float


FIELDS = (
    Field(TEA, -1, 260, 400, 10, 36),
    Field(ARECA, 1, 300, 420, 11, 40),
    Field(ARECA, -1, 640, 740, 11, 38),
    Field(TEA, 1, 940, 1140, 10, 42),  # 橫跨兩格
    Field(ARECA, -1, 1000, 1130, 11, 40),  # 橫跨兩格
    Field(TEA, -1, 1500, 1640, 10, 34),
    Field(ARECA, 1, 1560, 1690, 11, 40),
)


class Track:
    """中線與連續的左側向量，兩格共用同一份，跨界處不會有落差。"""

    def __init__(self, line: Road):
        self.s, self.enh, self.width = line.mileage, line.enh, line.width
        d = np.gradient(self.enh[:, :2], self.s, axis=0)
        d /= np.sqrt((d * d).sum(axis=1, keepdims=True))
        self.left = np.stack([-d[:, 1], d[:, 0]], axis=1)

    def at(self, s, offset=0.0) -> np.ndarray:
        """里程 s、左偏 offset 處的平面座標。"""
        return np.stack([np.interp(s, self.s, self.enh[:, k]) + offset * np.interp(s, self.s, self.left[:, k]) for k in (0, 1)], axis=-1)

    def height(self, s) -> np.ndarray:
        return np.interp(s, self.s, self.enh[:, 2])


def road_mesh(track: Track, west: int, south: int, size: int) -> bytes:
    """本格的路面與標線。原點為格的西南角、高程 0。"""
    e, n = track.enh[:, 0], track.enh[:, 1]
    inside = np.flatnonzero((e >= west) & (e <= west + size) & (n >= south) & (n <= south + size))
    low, high = track.s[inside[0]], track.s[inside[-1]]
    k = np.arange(math.floor(low / PERIOD), math.ceil(high / PERIOD) + 1) * PERIOD
    cuts = np.concatenate([k, k + DASH])
    near = np.abs(cuts[:, None] - track.s[None, :]).min(axis=1)
    cuts = cuts[(cuts > low) & (cuts < high) & (near > 0.01)]
    s = np.sort(np.concatenate([track.s[inside], cuts]))
    h = track.height(s) + LIFT
    slope = np.interp(s, track.s, np.gradient(track.enh[:, 2], track.s))
    left = np.stack([np.interp(s, track.s, track.left[:, j]) for j in (0, 1)], axis=1)
    up = np.stack([-left[:, 1] * slope, np.ones(len(s)), left[:, 0] * slope], axis=1)  # 前進方向為 (left_n, -left_e)
    up /= np.sqrt((up * up).sum(axis=1, keepdims=True))
    dashed = (s[:-1] + s[1:]) / 2 % PERIOD < DASH

    def line(offset, drop=0.0):
        en = track.at(s, offset) - [west, south]
        return np.stack([en[:, 0], h - drop, -en[:, 1]], axis=1)

    parts = {name: [] for name in MATERIALS}

    def add(name, a, b, normal, pick, u):
        """a 在左、b 在右，沿里程逐段鋪面。"""
        n = len(s)
        i = np.flatnonzero(pick)
        faces = np.stack([i, i + n, i + 1, i + 1, i + n, i + n + 1], axis=1).ravel()
        uv = np.concatenate([np.stack([np.full(n, x), s], axis=1) for x in u])
        points = np.concatenate([a, b])
        used, faces = np.unique(faces, return_inverse=True)
        parts[name].append((points[used], np.concatenate([normal, normal])[used], uv[used], faces))

    every = np.ones(len(s) - 1, bool)
    for a, b, colour in zip(EDGES, EDGES[1:], STRIPS):
        lines = (line(a), line(b), up)
        if colour:
            add(f"M_Road_{colour}", *lines, every, (a, b))
        else:
            add("M_Road_Yellow", *lines, dashed, (a, b))
            add("M_Road_Asphalt", *lines, ~dashed, (a, b))
    # 兩側封邊伸入地面，遮住路面與地形之間的縫
    side = np.stack([left[:, 0], np.zeros(len(s)), -left[:, 1]], axis=1)
    half = track.width / 2
    add("M_Road_Asphalt", line(half, 0.1), line(half), side, every, (half + 0.1, half))
    add("M_Road_Asphalt", line(-half), line(-half, 0.1), -side, every, (-half, -half - 0.1))

    items = []
    for name, chunks in parts.items():
        base, faces = 0, []
        for points, _, _, index in chunks:
            faces.append(index + base)
            base += len(points)
        if base > 65535:
            raise ValueError("單一材質頂點數超過 16 位元索引")
        items.append(glb.Part(
            name, MATERIALS[name], *(np.concatenate([c[j] for c in chunks]).astype("<f4") for j in (0, 1, 2)),
            np.concatenate(faces).astype("<u2"), 0.9,
        ))
    return glb.pack("road", items)


def landcover(track: Track, west: int, south: int, cols: int, rows: int) -> np.ndarray:
    """逐格點分類，row 0 最南。以 0.25 m 間距的中線取最近點。"""
    s = np.linspace(0, track.s[-1], round(track.s[-1] * 4) + 1)
    line, left = track.at(s), track.at(s, 1.0)
    n, e = np.mgrid[south : south + rows, west : west + cols]
    cells = np.stack([e.ravel(), n.ravel()], axis=1).astype(float)
    limit = max(f.far for f in FIELDS) + 2
    distance, index = cKDTree(line).query(cells, distance_upper_bound=limit)
    keep = np.flatnonzero(np.isfinite(distance))
    distance, index = distance[keep], index[keep]
    side = np.sign(((cells[keep] - line[index]) * (left[index] - line[index])).sum(axis=1))
    found = np.full(len(keep), GRASS, np.uint8)
    inner = (index > 0) & (index < len(s) - 1)  # 路線端點以外不屬於道路
    for f in FIELDS:
        found[(side == f.side) & (s[index] >= f.start - 1) & (s[index] <= f.stop + 1) & (distance >= f.near - 1) & (distance <= f.far + 1)] = f.kind
    found[inner & (distance <= track.width / 2 + SHOULDER)] = GRAVEL
    found[distance <= track.width / 2] = ASPHALT
    out = np.full(rows * cols, GRASS, np.uint8)
    out[keep] = found
    return out.reshape(rows, cols)


def _tea(track: Track, f: Field) -> list:
    """順著道路的茶行，每段 2 m，兩端以單株收尾。"""
    out = []
    s = np.linspace(f.start, f.stop, round((f.stop - f.start) * 4) + 1)
    for row in range(int((f.far - f.near) / 1.8) + 1):
        curve = track.at(s, f.side * (f.near + 1.8 * row))
        run = np.concatenate([[0.0], np.cumsum(np.sqrt((np.diff(curve, axis=0) ** 2).sum(axis=1)))])
        count = int(run[-1] // 2)

        def point(distance):
            return np.array([np.interp(distance, run, curve[:, k]) for k in (0, 1)])

        for k in range(count):
            a, b = point(2 * k), point(2 * k + 2)
            yaw = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360
            out.append(("tea_row", (a + b) / 2, yaw, 1.0))
        for end in (0, 2 * count):
            out.append(("tea_bush", point(end), 0.0, 1.0))
    return out


def _areca(track: Track, f: Field, rng: random.Random) -> list:
    """約 2.6 m 間距的檳榔園，加上少量偏移與缺株。"""
    out = []
    for i in range(int((f.stop - f.start) / 2.6) + 1):
        for j in range(int((f.far - f.near) / 2.6) + 1):
            ds, dd, skip, kind, yaw, scale = (rng.random() for _ in range(6))
            if skip < 0.05:
                continue
            name = "areca_a" if kind < 0.45 else "areca_b" if kind < 0.85 else "areca_c"
            offset = f.near + 2.6 * j + 0.5 * dd - 0.25
            place = track.at(f.start + 2.6 * i + 0.5 * ds - 0.25, f.side * offset)
            out.append((name, place, 360 * yaw, 0.9 + 0.2 * scale))
    return out


def plants(track: Track, ground: np.ndarray, e0: int, n0: int) -> list[dict]:
    """全部植栽，錨點高程取自地形。random.Random 在各平台結果相同。"""
    rng, out = random.Random(20261224), []
    for f in FIELDS:
        for name, (e, n), yaw, scale in _tea(track, f) if f.kind == TEA else _areca(track, f, rng):
            e, n = round(float(e), 3), round(float(n), 3)
            h = float(bilinear(ground, e0, n0, np.array([e]), np.array([n]))[0])
            out.append({"asset": f"{name}_lod0.glb", "enh": [e, n, round(h, 3)], "yaw_deg": round(yaw, 2) % 360, "scale": round(scale, 3)})
    return out


def write(folder: Path, meshes: dict[str, bytes], packs: tuple, classes: dict, cover: np.ndarray, planted: list[dict], west: int, south: int, size: int) -> None:
    """把本格的路面、分類、植栽與素材說明寫入套件資料夾。"""
    assets = [{"asset": "axis_marker.glb", "placement": "ground", "lods": ["axis_marker.glb"], "collision": None}]
    for name, data in meshes.items():
        (folder / name).write_bytes(data)
        collision = {"shape": "mesh"} if name == "guardrail.glb" else None
        assets.append({"asset": name, "placement": "tile", "lods": [name], "collision": collision})
    plants = [(pack, x) for pack in packs for x in json.loads((pack / "plants.json").read_text(encoding="utf-8"))["assets"]]
    for pack, plant in plants:
        for lod in plant["lods"]:
            data = (pack / lod["path"]).read_bytes()
            (folder / lod["path"]).write_bytes(data)
            if package.digest(folder / lod["path"]) != lod["sha256"]:
                raise ValueError(f"植物素材摘要不符：{lod['path']}")
        names = [x["path"] for x in plant["lods"]]
        assets.append({"asset": names[0], "placement": "ground", "lods": names, "collision": plant["collision"]})
    package.write_landcover(folder / "landcover.tif", cover, west, south + size)
    package.write_json(folder / "assets.json", {
        "assets": assets, "landcover": [{"value": k, "name": v} for k, v in classes.items()],
    })
    path = folder / "instances.json"
    mine = [x for x in planted if tile_id(*x["enh"][:2]) == folder.parent.name]
    whole = [{"asset": x, "enh": [west, south, 0.0], "yaw_deg": 0, "scale": 1} for x in meshes]
    package.write_json(path, json.loads(path.read_text(encoding="utf-8")) + whole + mine)
