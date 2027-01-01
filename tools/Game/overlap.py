"""找出並錯開重疊在同一平面的面。兩個面完全重疊時，顯示卡每一格選到的不一定相同，看起來會閃爍。"""

import json
import struct

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

NEAR, APART, SMALL = 0.004, 0.012, 0.02  # 視為重疊的距離、錯開的距離（m）、忽略的面積（m²）


def patches(parts: list):
    """parts 為各材質的（位置, 三角形）。回傳大三角形與所屬的平面片。"""
    out = []
    for k, (xyz, tri) in enumerate(parts):
        t = xyz[tri]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        area = np.linalg.norm(n, axis=1) / 2
        keep = np.flatnonzero(area > 1e-4)
        t, n, area, own = t[keep], n[keep] / (2 * area[keep, None]), area[keep], tri[keep]
        if not len(t):
            continue
        # 共用頂點且朝向相同的三角形是同一片
        flat = np.unique(np.column_stack([own.reshape(-1), np.repeat(n.round(2), 3, axis=0) + 0.0]), axis=0, return_inverse=True)[1].reshape(-1, 3)
        size = flat.max() + 1
        label = connected_components(coo_matrix((np.ones(len(flat) * 2), (flat[:, [0, 1]].ravel(), flat[:, [1, 2]].ravel())), shape=(size, size)), directed=False)[1][flat[:, 0]]
        out.append((t, n, area, np.full(len(t), k), label, own))
    base = np.cumsum([0] + [o[4].max() + 1 for o in out])
    t, n, area, k = (np.concatenate([o[i] for o in out]) for i in range(4))
    return t, n, area, k, np.concatenate([o[4] + b for o, b in zip(out, base)]), np.concatenate([o[5] for o in out])


def pairs(parts: list) -> dict:
    """重疊的兩片與重疊面積。"""
    t, n, area, _, label, _ = patches(parts)
    big = area > SMALL
    t, n, area, label = t[big], n[big], area[big], label[big]
    axis = np.abs(n).round(3).argmax(axis=1)
    m = n * np.sign(n[np.arange(len(n)), axis])[:, None]
    away = (m * t[:, 0]).sum(axis=1)
    u = np.random.default_rng(0).uniform(size=(120, 2))
    u[u.sum(axis=1) > 1] = 1 - u[u.sum(axis=1) > 1]
    found = {}
    for key in np.unique(np.column_stack([axis, (m * 50).round()]), axis=0):
        i = np.flatnonzero((axis == key[0]) & (np.abs(m * 50 - key[1:]) < 1.01).all(axis=1))
        i = i[np.argsort(away[i])]
        side = [a for a in range(3) if a != key[0]]
        low, high = t[i][:, :, side].min(axis=1), t[i][:, :, side].max(axis=1)
        for x, p in enumerate(i):
            y = np.arange(x + 1, np.searchsorted(away[i], away[p] + NEAR, "right"))
            y = y[(label[i[y]] != label[p]) & ((np.minimum(high[y], high[x]) - np.maximum(low[y], low[x])) > 0.03).all(axis=1)]
            if not len(y):
                continue
            a = t[p][:, side]
            spot = a[0] + u[:, :1] * (a[1] - a[0]) + u[:, 1:] * (a[2] - a[0])
            c = t[i[y]][:, :, side]
            edge = np.roll(c, -1, axis=1) - c
            turn = edge[:, :, 0, None] * (spot[None, None, :, 1] - c[:, :, 1, None]) - edge[:, :, 1, None] * (spot[None, None, :, 0] - c[:, :, 0, None])
            share = ((turn > 1e-6).all(axis=1) | (turn < -1e-6).all(axis=1)).mean(axis=1) * area[p]
            for r, s in zip(i[y], share):
                if s > 0.005:
                    key2 = tuple(sorted((int(label[p]), int(label[r]))))
                    found[key2] = max(found.get(key2, 0), 0) + float(s)
    return {key: s for key, s in found.items() if s > SMALL}


def separate(parts: list, passes: int = 8) -> tuple[list, int]:
    """面朝相反方向的兩片各自往外移，從哪一側看都是原本該看到的面。朝同方向時，把小的一片往外移。"""
    parts, moved = [(xyz.copy(), tri) for xyz, tri in parts], 0
    for _ in range(passes):
        found = pairs(parts)
        if not found:
            break
        t, n, area, k, label, own = patches(parts)
        size = np.bincount(label, area)
        first = np.unique(label, return_index=True)[1]
        shift = {}
        for a, b in found:
            if n[first[a]] @ n[first[b]] < 0:
                shift[a], shift[b] = max(shift.get(a, 0), APART / 2), max(shift.get(b, 0), APART / 2)
            else:
                small = a if (size[a], a) < (size[b], b) else b
                shift[small] = APART
        for one, far in shift.items():
            rows = np.flatnonzero(label == one)
            parts[k[rows[0]]][0][np.unique(own[rows])] += n[rows[0]] * far
        moved += len(shift)
    else:
        if pairs(parts):
            raise ValueError(f"移動 {passes} 輪後仍有重疊的面")
    return parts, moved


def separate_glb(data: bytes) -> tuple[bytes, int]:
    """直接改寫單一節點 GLB 的頂點位置，其他內容不動。"""
    old = parts_of(data)
    new, moved = separate(old)
    size = struct.unpack_from("<I", data, 12)[0]
    doc, body = json.loads(data[20 : 20 + size]), bytearray(data)
    for p, (xyz, _) in zip(doc["meshes"][0]["primitives"], new):
        a = doc["accessors"][p["attributes"]["POSITION"]]
        at = 28 + size + doc["bufferViews"][a["bufferView"]].get("byteOffset", 0) + a.get("byteOffset", 0)
        body[at : at + len(xyz) * 12] = xyz.astype("<f4").tobytes()
    return bytes(body), moved


def index(doc: dict, data: bytes, start: int, accessor: int) -> np.ndarray:
    a = doc["accessors"][accessor]
    at = start + doc["bufferViews"][a["bufferView"]].get("byteOffset", 0) + a.get("byteOffset", 0)
    return np.frombuffer(data, {5123: "<u2", 5125: "<u4"}[a["componentType"]], a["count"], at).reshape(-1, 3).astype(np.int64)


def parts_of(data: bytes) -> list:
    size = struct.unpack_from("<I", data, 12)[0]
    doc, start = json.loads(data[20 : 20 + size]), 28 + size
    out = []
    for p in doc["meshes"][0]["primitives"]:
        a = doc["accessors"][p["attributes"]["POSITION"]]
        at = start + doc["bufferViews"][a["bufferView"]].get("byteOffset", 0) + a.get("byteOffset", 0)
        out.append((np.frombuffer(data, "<f4", a["count"] * 3, at).reshape(-1, 3).astype(float), index(doc, data, start, p["indices"])))
    return out
