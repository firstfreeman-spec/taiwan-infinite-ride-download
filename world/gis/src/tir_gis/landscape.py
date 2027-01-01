"""樣本 A 0.3.0 的草叢、雜木、樹林與護欄。配置為虛構，只作管線與外觀測試。"""

import math
import random
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.spatial import cKDTree

from . import glb, scenery
from .crs import tile_id
from .road import bilinear
from .scenery import GRASS, Track

PLANTS = Path(__file__).parents[3] / "landscape" / "0.1.0"
FOREST = 6
CLASSES = scenery.CLASSES | {FOREST: "樹林"}
# 護欄：side 1 為前進方向左側，起訖里程（公尺）。第二段橫跨兩格
GUARDS = ((1, 170, 290), (-1, 880, 1090), (1, 1290, 1420))
RAIL = 4.4  # 鋼板背面離中線
POST_GAP, TAPER = 2.0, 4.0
# W 型鋼板斷面：（朝道路凸出, 離地高）。外形為目視估計，未核對公路標準圖
BEAM = np.array([(0, .44), (.02, .455), (.08, .50), (.08, .54), (.01, .585), (.01, .605), (.08, .65), (.08, .69), (.02, .735), (0, .75)])
STEEL = ("M_Guardrail_Steel", (0.42, 0.44, 0.45, 1.0))


def nearest(track: Track, cells: np.ndarray) -> np.ndarray:
    """各點到中線的距離，中線以 0.5 m 取樣。"""
    s = np.linspace(0, track.s[-1], round(track.s[-1] * 2) + 1)
    return cKDTree(track.at(s)).query(cells)[0]


def _wave(e, n, scale, shift):
    x, y = (np.asarray(e) - 250000) / scale + shift, (np.asarray(n) - 2650000) / scale - shift
    return np.sin(x) * np.cos(0.8 * y) + 0.6 * np.sin(1.7 * (x + y) + 1.1) * np.cos(1.3 * x - y)


def add_forest(track: Track, cover: np.ndarray, west: int, south: int) -> np.ndarray:
    """在離路 62–150 m 的草地上劃出樹林，輪廓由正弦函數決定。"""
    n, e = np.mgrid[south : south + cover.shape[0], west : west + cover.shape[1]]
    far = nearest(track, np.stack([e.ravel(), n.ravel()], axis=1).astype(float)).reshape(cover.shape)
    out = cover.copy()
    out[(cover == GRASS) & (far >= 62) & (far <= 150) & (_wave(e, n, 85, 0.6) > 0.1)] = FOREST
    return out


def plants(track: Track, ground: np.ndarray, e0: int, n0: int, cover: np.ndarray, west: int, south: int) -> list[dict]:
    """依地表分類擺放。候選點先用固定亂數產生，再以分類與離路距離篩選。"""
    rng = random.Random(20261225)
    rows, cols = cover.shape
    edge = distance_transform_edt(cover != FOREST)
    chosen = []

    def grid(step, jitter):
        """整個範圍的方格候選點，每點附三個亂數。"""
        spots = []
        for i in range(int((cols - 1) / step)):
            for j in range(int((rows - 1) / step)):
                a, b, *rest = (rng.random() for _ in range(5))
                spots.append((west + (i + 0.5) * step + (2 * a - 1) * jitter, south + (j + 0.5) * step + (2 * b - 1) * jitter, *rest))
        return np.array(spots)

    def keep(spots, kinds, choose, scale):
        """choose(點, 離路距離, 離林距離, 分類) 回傳保留與否；kinds 依亂數選素材。"""
        spots = spots[(spots[:, 0] >= west) & (spots[:, 0] <= west + cols - 1) & (spots[:, 1] >= south) & (spots[:, 1] <= south + rows - 1)]
        spots[:, :2] = np.round(spots[:, :2], 3)  # 先取到 1 mm 再查分類，與寫出的座標一致
        c, r = np.rint(spots[:, 0] - west).astype(int), np.rint(spots[:, 1] - south).astype(int)
        far = nearest(track, spots[:, :2])
        for e, n, kind, turn, size in spots[choose(spots, far, edge[r, c], cover[r, c])]:
            name = next(k for k, limit in kinds if kind < limit)
            chosen.append((name, e, n, 360 * turn, scale[0] + (scale[1] - scale[0]) * size))

    trees = (("tree_a", 0.6), ("tree_b", 1.01))
    shrubs = (("shrub_a", 0.6), ("shrub_b", 1.01))
    keep(grid(7.2, 2.1), trees, lambda p, d, f, c: c == FOREST, (0.8, 1.2))
    keep(grid(29.0, 12.0), trees, lambda p, d, f, c: (c == GRASS) & (d > 28) & (f > 6) & (_wave(p[:, 0], p[:, 1], 60, 2.0) > 0.35), (0.75, 1.1))
    keep(grid(3.4, 1.2), shrubs, lambda p, d, f, c: (c == GRASS) & (f < 6) & (d > 12) & (p[:, 4] < 0.62), (0.8, 1.35))
    keep(grid(2.7, 1.0), shrubs, lambda p, d, f, c: (c == GRASS) & (d > 8.5) & (d < 32) & (_wave(p[:, 0], p[:, 1], 23, 1.0) > 0.95), (0.7, 1.1))
    keep(grid(1.9, 0.8), (("grass_tall", 1.01),), lambda p, d, f, c: (c == GRASS) & (d > 7) & (d < 42) & (_wave(p[:, 0], p[:, 1], 17, 3.0) > 0.72), (0.75, 1.25))
    verge = []
    for k in range(int(track.s[-1] / 1.3)):
        for side in (1, -1):
            for offset, share in ((5.45, 0.75), (6.4, 0.65), (7.5, 0.5), (8.7, 0.4)):
                a, b, take, kind, turn, size = (rng.random() for _ in range(6))
                if take < share:
                    e, n = track.at(1.3 * (k + a), side * (offset + 0.6 * b - 0.3))
                    verge.append((float(e), float(n), kind, turn, size))
    keep(np.array(verge), (("grass_low", 1.01),), lambda p, d, f, c: (c == GRASS) & (d > 5.1), (0.8, 1.35))

    out, used = [], set()
    for name, e, n, yaw, scale in chosen:
        e, n = round(float(e), 3), round(float(n), 3)
        if (name, e, n) in used:
            continue
        used.add((name, e, n))
        h = float(bilinear(ground, e0, n0, np.array([e]), np.array([n]))[0])
        out.append({"asset": f"{name}_lod0.glb", "enh": [e, n, round(h, 3)], "yaw_deg": round(yaw, 2) % 360, "scale": round(scale, 3)})
    return out


def _face(points, normals, faces):
    """讓每個三角形的繞行方向與法線一致。"""
    a, b, c = (points[faces[:, k]] for k in range(3))
    wrong = (np.cross(b - a, c - a) * normals[faces[:, 0]]).sum(axis=1) < 0
    faces[wrong] = faces[wrong][:, ::-1]
    return faces


def _box(centre, along, across, half, low, high):
    """直立方柱，無底面。"""
    points, normals, faces = [], [], []
    up = np.array([0.0, 1.0, 0.0])
    for normal, u in ((along, across), (-along, across), (across, along), (-across, along)):
        k = len(points)
        points += [centre + half * normal + x * half * u + y * up for x, y in ((-1, low), (1, low), (1, high), (-1, high))]
        normals += [normal] * 4
        faces += [(k, k + 1, k + 2), (k, k + 2, k + 3)]
    k = len(points)
    points += [centre + x * half * along + y * half * across + high * up for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    normals += [up] * 4
    faces += [(k, k + 1, k + 2), (k, k + 2, k + 3)]
    return np.array(points), np.array(normals), np.array(faces)


def guardrail_mesh(track: Track, west: int, south: int, size: int) -> bytes:
    """沿道路彎曲與縱坡的連續護欄。兩端 4 m 內降入地面，跨界斷面兩格共用。"""
    inside = np.flatnonzero((track.enh[:, 0] >= west) & (track.enh[:, 0] <= west + size))
    low, high = track.s[inside[0]], track.s[inside[-1]]
    points, normals, faces, uvs, base = [], [], [], [], 0

    def add(p, n, f, uv):
        nonlocal base
        points.append(p), normals.append(n), uvs.append(uv), faces.append(_face(p, n, f) + base)
        base += len(p)

    def frame(s, side):
        """該處的地面點、朝道路方向與沿路方向（GLB 軸向）。"""
        en, left = track.at(s, side * RAIL), track.at(s, 1.0) - track.at(s)
        inward = -side * np.stack([left[..., 0], np.zeros_like(s), -left[..., 1]], axis=-1)
        return np.stack([en[..., 0] - west, track.height(s), south - en[..., 1]], axis=-1), inward

    d = np.gradient(BEAM, axis=0)
    face = np.stack([d[:, 1], -d[:, 0]], axis=1)
    face /= np.sqrt((face * face).sum(axis=1, keepdims=True))
    girth = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(BEAM, axis=0).T))])
    up = np.array([0.0, 1.0, 0.0])
    for side, start, stop in GUARDS:
        ends = np.concatenate([start + np.arange(0, TAPER + 0.1), stop - np.arange(0, TAPER + 0.1)])
        s = np.unique(np.concatenate([ends, track.s[(track.s > start + TAPER) & (track.s < stop - TAPER)], [x for x in (low, high) if start < x < stop]]))
        s = s[(s >= low) & (s <= high)]
        if len(s) < 2:
            continue
        foot, inward = frame(s, side)
        t = np.clip(np.minimum(s - start, stop - s) / TAPER, 0, 1)
        sink = 0.85 * (1 - t * t * (3 - 2 * t))
        rows, cols = len(s), len(BEAM)
        p = foot[:, None] + BEAM[None, :, :1] * inward[:, None] + (BEAM[None, :, 1:] - sink[:, None, None]) * up
        n = face[None, :, :1] * inward[:, None] + face[None, :, 1:] * up
        i, j = (x.ravel() for x in np.mgrid[: rows - 1, : cols - 1])
        k = i * cols + j
        quads = np.concatenate([np.stack([k, k + 1, k + cols + 1], axis=1), np.stack([k, k + cols + 1, k + cols], axis=1)])
        uv = np.stack(np.broadcast_arrays(girth[None, :], s[:, None]), axis=-1).reshape(-1, 2)
        p, n = p.reshape(-1, 3), n.reshape(-1, 3)
        n = n / np.sqrt((n * n).sum(axis=1, keepdims=True))
        add(p, n, quads.copy(), uv)
        add(p - 0.004 * n, -n, quads.copy(), uv)  # 背面
        for at in np.arange(start + TAPER, stop - TAPER + 0.01, POST_GAP):
            if not low <= at <= high or tile_id(*track.at(at, side * RAIL)) != tile_id(west, south):
                continue
            spot, toward = frame(np.array([at]), side)
            toward = toward[0] / np.linalg.norm(toward[0])
            box = _box(spot[0] - 0.07 * toward, np.cross(up, toward), toward, 0.055, -0.3, 0.72)
            add(*box, box[0][:, :2])
    if not points:
        raise ValueError("本格沒有護欄")
    if base > 65535:
        raise ValueError("護欄頂點數超過 16 位元索引")
    return glb.pack("guardrail", [glb.Part(*STEEL, *(np.concatenate(x).astype("<f4") for x in (points, normals, uvs)), np.concatenate(faces).ravel().astype("<u2"), 0.5)])


def summary(planted: list[dict]) -> dict[str, int]:
    names = [x["asset"].split("_lod")[0] for x in planted]
    return {k: names.count(k) for k in sorted(set(names))}
