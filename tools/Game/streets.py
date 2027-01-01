"""小島上環島公路以外的街道：岔路口、路面、標線、路緣石與分隔島，並在海灘放岩石。

街道的位置取自 OpenStreetMap（© OpenStreetMap contributors，ODbL）。路寬、標線、人孔蓋與岩石是推估，不是現場實況。
先用 python streets.py <island.py 的輸出> --osm <xiaoliuqiu-osm.json> <新資料夾> 整地並記下街道，再由 export.py 鋪面。
"""

import argparse
import json
import math
import os
import shutil
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt, gaussian_filter, gaussian_filter1d, zoom
from scipy.spatial import cKDTree
from scipy.special import ndtr

HALF, LIFT = 3.5, 0.04  # 環島公路半寬與路面高，同 export.py
WIDTH = {"tertiary": 3.0, "unclassified": 2.6, "residential": 2.2, "living_street": 2.0, "service": 1.8}  # 半寬
NEAR = 260.0  # 離環島公路多遠以內鋪出路面，更遠的看不到
FLARE = 3.5  # 路口轉角的半徑
SINK = 0.10  # 地形低於街道路面多少
WORD = "停", "慢"
FONT = Path(os.environ.get("UE_ROOT", "C:/Program Files/Epic Games/UE_5.9")) / "Engine/Content/Slate/Fonts/DroidSansFallback.ttf"  # 裝在別處時設 UE_ROOT


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def even(p: np.ndarray, step: float) -> np.ndarray:
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(p[:, :2], axis=0).T))])
    at = np.linspace(0, s[-1], max(2, round(s[-1] / step) + 1))
    return np.column_stack([np.interp(at, s, p[:, k]) for k in range(p.shape[1])])


class Ring:
    """環島公路的中線與高度。"""

    def __init__(self, path: np.ndarray):
        self.line = even(np.vstack([path, path[:1]])[:, :3], 0.5)[:-1]
        self.tree = cKDTree(self.line[:, :2])
        d = np.roll(self.line[:, :2], -2, axis=0) - np.roll(self.line[:, :2], 2, axis=0)
        self.ahead = d / np.hypot(*d.T)[:, None]

    def near(self, xy):
        far, k = self.tree.query(xy)
        return far, self.line[k, 2], k


def trace(source, ring: Ring, trails: list = ()) -> list[dict]:
    """街道切成路口到路口的各段。每段有中線、半寬、種類、名稱，start 與 end 為真時那一頭接環島公路。trails 為可切換的路線，它們附近的街道也要。"""
    import routes

    beside = cKDTree(np.vstack([even(p, 1.0) for p in trails])) if len(trails) else None
    ways, degree, place = [], {}, {}
    for x, p in source.ways(lambda t: t.get("highway") in WIDTH):
        ids = x["nodes"]
        place |= dict(zip(ids, p))
        ways.append((x, ids, p))
        for a, b in zip(ids, ids[1:]):
            for k in (a, b):
                degree[k] = degree.get(k, 0) + 1
    on = {k for k, v in place.items() if ring.near(v)[0] < 2.5}
    out = []
    for x, ids, p in ways:
        cut = [0] + [k for k in range(1, len(ids) - 1) if degree[ids[k]] > 2 or ids[k] in on] + [len(ids) - 1]
        for a, b in zip(cut, cut[1:]):
            q = p[a : b + 1]
            long = np.hypot(*np.diff(q, axis=0).T).sum()
            dense = even(q, 1.0)
            far = ring.near(dense)[0]
            if long < 6 or np.median(far) < 3 or (far.min() > NEAR and (beside is None or beside.query(dense)[0].min() > routes.SIDE)):  # 太短、就是環島公路本身，或太遠
                continue
            kind = x["tags"]["highway"]
            out.append({"line": q, "kind": kind, "half": WIDTH[kind], "name": x["tags"].get("name", ""), "id": x["id"], "from": ids[a], "to": ids[b], "start": ids[a] in on, "end": ids[b] in on})
    return out


def shape(parts: list[dict], ring: Ring, ground, trails: list = ()) -> list[dict]:
    """磨圓街道並決定高度。ground(xy) 為原本的地面高。環島公路一帶用它的路面高。trails 為可切換的路線，經過的街道與轉角較寬。"""
    import routes

    ends = {}
    for one in parts:
        q = even(one["line"], 1.0)
        keep = q[[0, -1]].copy()
        q = gaussian_filter1d(q, 2.0, axis=0, mode="nearest") if len(q) > 6 else q
        w = np.minimum(1, np.minimum(np.arange(len(q)), np.arange(len(q))[::-1]) / 6)[:, None]
        q = q * w + even(one["line"], 1.0) * (1 - w)
        q[[0, -1]] = keep
        far, level, _ = ring.near(q)
        z = gaussian_filter1d(ground(q), 6.0, mode="nearest") if len(q) > 6 else ground(q)
        z = z + (level - z) * (1 - smooth(far, 5, 15))
        one["q"], one["z"] = q, np.maximum(z, 1.2)
        for key, k, joint in (("from", 0, one["start"]), ("to", -1, one["end"])):
            ends.setdefault(one[key], []).append(level[k] if joint else one["z"][k])
    out = []
    for n, one in enumerate(parts):
        q, z = one.pop("q"), one.pop("z")
        s = np.arange(len(q), dtype=float)
        for k, at in (("from", s), ("to", s[::-1])):
            z = z + (np.mean(ends[one[k]]) - z[0 if k == "from" else -1]) * np.exp(-at / 10)
        p = even(np.column_stack([q, z]), 1.0)
        far, _, _ = ring.near(p[:, :2])
        # 環島公路的路面內不重複鋪，路口附近加密
        keep = np.flatnonzero(far > 2.9)
        for run in np.split(keep, np.flatnonzero(np.diff(keep) > 1) + 1):
            if len(run) < 6:
                continue
            fine = even(p[run], 0.5)
            d = np.gradient(fine[:, :2], axis=0)
            d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
            f, _, _ = ring.near(fine[:, :2])
            open0, open1 = one["start"] and run[0] < 12, one["end"] and run[-1] > len(p) - 13
            count = len(fine)
            mouth = np.full(count, 99.0)
            if open0:
                mouth[: count // 2] = f[: count // 2] - HALF
            if open1:
                mouth[count // 2 :] = f[count // 2 :] - HALF
            u = np.clip(mouth, 0, FLARE)
            half = one["half"] * (1 + 0.06 * math.sin(n * 2.4)) + FLARE - np.sqrt(FLARE**2 - (FLARE - u) ** 2)
            isle = one["kind"] == "tertiary" and count > 60
            if isle:  # 路口的分隔島兩側要多留寬度
                half = half + 0.8 * (1 - smooth(mouth, 9, 16))
            half = routes.widen(fine[:, :2], half, trails)
            out.append({"p": np.column_stack([fine, half]), "d": d, "mouth": mouth, "open": [bool(open0), bool(open1)], "isle": bool(isle), "kind": one["kind"], "name": one["name"], "key": n})
    return out


def grade(h: np.ndarray, west: int, south: int, parts: list[dict], ring: Ring, land: np.ndarray) -> np.ndarray:
    """街道範圍整平到路面下，兩側以 1:1.7 接回原地形。環島公路 5 m 內維持原樣。h 以 [北, 東] 排列。"""
    p = np.vstack([one["p"] for one in parts])
    tree = cKDTree(p[:, :2])
    pad = 16  # 連格外的街道一起算，相鄰兩格的邊才會相同
    mark = np.zeros((h.shape[0] + 2 * pad, h.shape[1] + 2 * pad), bool)
    c, r = np.rint(p[:, :2] - [west, south]).astype(int).T + pad
    ok = (c >= 0) & (r >= 0) & (c < mark.shape[1]) & (r < mark.shape[0])
    mark[r[ok], c[ok]] = True
    r, c = np.nonzero((distance_transform_edt(~mark)[pad:-pad, pad:-pad] < 14) & land if mark.any() else np.zeros(h.shape, bool))
    if not len(r):
        return h
    xy = np.column_stack([c + west, r + south]).astype(float)
    far, k = tree.query(xy, workers=4)
    away, level, _ = ring.near(xy)
    every = levels(parts)
    owner = np.searchsorted(every.first, k, side="right") - 1
    street = np.empty(len(k))
    for n in np.unique(owner):
        street[owner == n] = every.at(n, xy[owner == n])
    z = street + (level - street) * (1 - smooth(away, 4.5, 8))
    spare = np.maximum(far - p[k, 3] - 0.8, 0) * 0.6
    out, use = h.copy(), away > 5.0
    under = spare <= 0
    new = np.where(under, z - SINK, np.clip(h[r, c], z - SINK - spare, z - SINK + spare))
    out[r[use], c[use]] = new[use]
    return out


def bands(parts: list[dict], shape_, west: int, south: int, spare: float = 0.3) -> np.ndarray:
    """街道佔地，0 至 1，每公尺一點，[北, 東]。"""
    mark, wide = np.zeros(shape_, bool), np.zeros(shape_, "f4")
    for one in parts:
        c, r = np.rint(one["p"][:, :2] - [west, south]).astype(int).T
        ok = (c >= 0) & (r >= 0) & (c < shape_[1]) & (r < shape_[0])
        mark[r[ok], c[ok]] = True
        wide[r[ok], c[ok]] = np.maximum(wide[r[ok], c[ok]], one["p"][ok, 3])
    far, near = distance_transform_edt(~mark, return_indices=True)
    return np.clip(wide[tuple(near)] + spare + 0.5 - far, 0, 1).astype("f4")


# ---- 以下由 export.py 使用 ----


def load(rows: list) -> list[dict]:
    return [{**x, "p": np.array(x["p"]), "d": np.array(x["d"]), "mouth": np.array(x["mouth"])} for x in rows]


def save(parts: list[dict]) -> list:
    return [{**x, "p": x["p"].round(3).tolist(), "d": x["d"].round(4).tolist(), "mouth": x["mouth"].round(2).tolist()} for x in parts]


def mouths(parts: list[dict]) -> np.ndarray:
    """各路口接環島公路處：東、北、半寬。"""
    out = []
    for one in parts:
        for k, use in ((0, one["open"][0]), (-1, one["open"][1])):
            if use:
                out.append([*one["p"][k, :2], one["p"][k, 3]])
    return np.array(out).reshape(-1, 3)


def surface(one: dict):
    """街道上任一點的高度，沿坡度內插。"""
    p, d = one["p"], one["d"]
    tree, slope = cKDTree(p[:, :2]), np.gradient(p[:, 2]) / 0.5

    def level(xy):
        k = tree.query(xy)[1]
        return p[k, 2] + slope[k] * np.clip(((xy - p[k, :2]) * d[k]).sum(axis=-1), -0.5, 0.5)

    return level


LEVELS = []


def levels(parts: list[dict]) -> "Levels":
    """同一批街道只算一次，各格共用。"""
    if not LEVELS or LEVELS[0] is not parts:
        LEVELS[:] = [parts, Levels(parts)]
    return LEVELS[1]


class Levels:
    """整片街道共用的高度。路口一帶依離各條街道中線的遠近混合，重疊的路面才會同高，不會露出另一條路的側邊。"""

    REACH = 5.0

    def __init__(self, parts: list[dict]):
        self.each = [surface(one) for one in parts]
        self.trees = [cKDTree(one["p"][:, :2]) for one in parts]
        count = [len(one["p"]) for one in parts]
        owner = np.repeat(np.arange(len(parts)), count)
        every = cKDTree(np.vstack([one["p"][:, :2] for one in parts]))
        self.first = np.concatenate([[0], np.cumsum(count)])
        self.beside = [set() for _ in parts]
        for a, b in every.query_pairs(2 * self.REACH, output_type="ndarray"):
            if owner[a] != owner[b]:
                self.beside[owner[a]].add(owner[b])
                self.beside[owner[b]].add(owner[a])

    def at(self, n: int, xy: np.ndarray) -> np.ndarray:
        """第 n 條街道上各點的高度。附近沒有別的街道時就是它自己的高度。"""
        weigh = lambda d: np.maximum(1 - np.minimum(d, self.REACH) / self.REACH, 0) ** 2 / (d**2 + 0.02)
        own = self.each[n](xy)
        total = np.maximum(weigh(self.trees[n].query(xy)[0]), 1e-9)
        up = own * total
        for m in sorted(self.beside[n]):
            d, _ = self.trees[m].query(xy, distance_upper_bound=self.REACH)
            near = np.isfinite(d)
            if near.any():
                z = self.each[m](xy[near])
                w = np.where(np.abs(z - own[near]) < 1.5, weigh(d[near]), 0)  # 高低差太多的不是同一個路口
                up[near] += z * w
                total[near] += w
        return up / total


class Paver:
    """一格的路面。所有點的高度都由同一條規則決定，相鄰的面才會密合。"""

    def __init__(self, parts: list[dict], ring: Ring, tile: str, stencils: dict):
        self.west, self.south = (int(v) * 1000 for v in tile.split("_")[1:])
        self.parts, self.ring, self.stencils, self.rows = parts, ring, stencils, {}
        self.levels = levels(parts)
        self.order = {id(one): n for n, one in enumerate(parts)}
        self.own = lambda xy: ((xy >= [self.west, self.south]) & (xy < [self.west + 1000, self.south + 1000])).all(axis=-1)

    def level(self, one):
        return lambda xy: self.levels.at(self.order[id(one)], np.asarray(xy, float))

    def z(self, xy, level):
        away, base, _ = self.ring.near(xy)
        return level + (base - level) * (1 - smooth(away, HALF, 8.0))

    def add(self, look, p, uv, index):
        self.rows.setdefault(look, []).append((np.asarray(p, float), np.asarray(uv, float), np.asarray(index).reshape(-1)))

    def quads(self, look, p, uv):
        """p 為 [面, 4, 3]，角的順序為 左下、右下、左上、右上（沿行進方向看）。"""
        k = np.arange(len(p))[:, None] * 4
        self.add(look, p.reshape(-1, 3), uv.reshape(-1, 2), k + [0, 1, 3, 0, 3, 2])

    def flat(self, look, middle, ahead, u0, u1, v0, v1, level, up, on_ring=False):
        """貼在路面上的長方形。u 向右、v 向前，沿路每 0.5 m 分一段才會服貼。"""
        right = np.array([ahead[1], -ahead[0]])
        v = np.linspace(v0, v1, max(2, int(abs(v1 - v0) / 0.5) + 1))
        side = np.linspace(u0, u1, max(2, int(abs(u1 - u0) / 1.0) + 1))
        for a, b in zip(side, side[1:]):
            q = np.stack([np.stack([middle + right * x + ahead * y for x in (a, b)]) for y in v])  # [前後, 左右, 2]
            flat = q.reshape(-1, 2)
            z = (self.ring.near(flat)[1] if on_ring else self.z(flat, level(flat) if callable(level) else level)) + LIFT + up
            q = np.column_stack([flat, z]).reshape(len(v), 2, 3)
            self.quads(look, np.stack([q[:-1, 0], q[:-1, 1], q[1:, 0], q[1:, 1]], axis=1), np.stack([q[:-1, 0], q[:-1, 1], q[1:, 0], q[1:, 1]], axis=1)[..., :2])

    def street(self, one, asphalt, white, yellow, iron, collar):
        p, d = one["p"], one["d"]
        right = np.column_stack([d[:, 1], -d[:, 0]])
        s = np.arange(len(p)) * 0.5 + one["key"] * 97.0
        mine = self.own(p[:, :2])
        seg = np.flatnonzero(mine[:-1])
        if not len(seg):
            return
        lift = LIFT - 0.012 - 0.003 * (one["key"] % 4)  # 重疊處上下錯開
        columns = np.linspace(-1, 1, 7)
        grid = p[:, None, :2] + right[:, None] * (p[:, 3, None] * columns)[..., None]
        level = self.level(one)
        z = self.z(grid.reshape(-1, 2), level(grid.reshape(-1, 2))).reshape(-1, 7) + lift
        grid = np.concatenate([grid, z[..., None]], axis=-1)
        u = np.broadcast_to(columns * HALF, z.shape)
        uv = np.stack([u, np.broadcast_to(s[:, None], z.shape)], axis=-1)
        for a in range(6):
            pick = lambda g: np.stack([g[seg, a], g[seg, a + 1], g[seg + 1, a], g[seg + 1, a + 1]], axis=1)
            self.quads(asphalt, pick(grid), pick(uv))
        from export import VERGE

        for edge, way in ((0, -1), (6, 1)):  # 側邊往外斜下去，遮住與地形的縫
            for (out0, low0), (out1, low1) in zip(VERGE, VERGE[1:]):
                a, b = (grid[:, edge] + np.column_stack([right * way * o, np.full(len(p), -low)]) for o, low in ((out0, low0), (out1, low1)))
                a, b = (a, b) if way > 0 else (b, a)
                self.quads(("M_Road_Side", asphalt[1]), np.stack([a[seg], b[seg], a[seg + 1], b[seg + 1]], axis=1), np.stack([uv[seg, edge]] * 2 + [uv[seg + 1, edge]] * 2, axis=1))
        # 另一頭是街道相交處，補一塊圓的路面
        for k, joined in ((0, one["open"][0]), (-1, one["open"][1])):
            if joined or not self.own(p[k, :2]):
                continue
            a = np.linspace(0, math.tau, 17)[:-1]
            rim = p[k, :2] + p[k, 3] * np.column_stack([np.cos(a), np.sin(a)])
            xy = np.vstack([p[k, :2], rim])
            t = np.arange(16)
            self.add(asphalt, np.column_stack([xy, self.z(xy, level(xy)) + lift - 0.002]), np.column_stack([np.full(17, 1.7), np.full(17, s[k])]), np.stack([np.zeros(16, int), 1 + t, 1 + (t + 1) % 16], axis=1))
        paint = 0.008  # 街道的路面低 1.2 到 2.1 公分，標線要高過它
        for k, use in ((0, one["open"][0]), (-1, one["open"][1])):
            if not use:
                continue
            order = np.arange(len(p)) if k == 0 else np.arange(len(p))[::-1]
            at = lambda gap: order[min(int(np.searchsorted(one["mouth"][order][: len(p) // 2], gap)), len(p) // 2 - 1)]
            i = at(2.4)
            if len(p) > 24 and self.own(p[i, :2]) and one["kind"] != "service":
                ahead = -d[i] if k == 0 else d[i]  # 往環島公路的方向，靠右
                inner = 0.75 if one["isle"] else 0.12
                self.flat(white, p[i, :2], ahead, inner, p[i, 3] - 0.25, -0.2, 0.2, level, paint)
                j = at(5.0)
                ahead = -d[j] if k == 0 else d[j]
                wide = min(p[j, 3] - inner - 0.5, 1.7)
                if wide > 1.0 and one["mouth"][j] < 12:
                    self.word("停", p[j, :2], ahead, (inner + p[j, 3]) / 2, wide, 2.2, level, paint, white)
        if one["kind"] == "tertiary":  # 中央虛線
            for i in range(20, len(p) - 20, 20):
                if self.own(p[i, :2]) and one["mouth"][i] > 16:
                    self.flat(yellow, p[i, :2], d[i], -0.05, 0.05, 0, 4 if i + 8 < len(p) else 2, level, paint)
        rng = np.random.default_rng(one["key"] + 9)
        for i in range(30 + int(rng.integers(40)), len(p) - 10, 90 + int(rng.integers(50))):
            if self.own(p[i, :2]) and one["mouth"][i] > 6:
                self.cover(p[i, :2] + right[i] * rng.uniform(-0.5, 0.5) * p[i, 3], level, iron, collar)

    def cover(self, xy, level, iron, collar, on_ring=False):
        """人孔蓋：鐵蓋外圍一圈新補的水泥。"""
        a = np.linspace(0, math.tau, 21)[:-1]
        t = np.arange(20)
        for look, radius, up in ((collar, 0.46, 0.003), (iron, 0.34, 0.008)):
            q = np.vstack([xy, xy + radius * np.column_stack([np.cos(a), np.sin(a)])])
            z = (self.ring.near(q)[1] if on_ring else self.z(q, level(q))) + LIFT + up
            self.add(look, np.column_stack([q, z]), q, np.stack([np.zeros(20, int), 1 + t, 1 + (t + 1) % 20], axis=1))

    def word(self, text, xy, ahead, off, wide, tall, level, up, look, on_ring=False):
        for x0, x1, y0, y1 in self.stencils.get(text, []):
            self.flat(look, xy, ahead, off + (x0 - 0.5) * wide, off + (x1 - 0.5) * wide, (y0 - 0.5) * tall, (y1 - 0.5) * tall, level, up, on_ring)

    def ring_marks(self, town, spots, white, iron, collar):
        """環島公路上的行人穿越道、「慢」字與人孔蓋。town(xy) 為市鎮程度。"""
        line, ahead = self.ring.line, self.ring.ahead
        n = len(line)
        last = {"walk": -9999, "word": -9999}
        near = np.sort(self.ring.near(spots[:, :2])[2]) if len(spots) else []
        dense = town(line[:, :2])
        for k in near:
            if dense[k] > 0.35 and k - last["walk"] > 260:  # 路口前 9 m
                last["walk"] = k
                j = (k - 26) % n
                if self.own(line[j, :2]):
                    for u in np.arange(-3.0, 3.01, 0.8):
                        self.flat(white, line[j, :2], ahead[j], u - 0.2, u + 0.2, -1.5, 1.5, None, 0.006, True)
                    for left, back in ((0.1, -3.0), (-3.1, 3.0)):  # 兩向各自的停止線
                        self.flat(white, line[j, :2], ahead[j], left, left + 3.0, back - 0.2, back + 0.2, None, 0.006, True)
            if k - last["word"] > 300:
                last["word"] = k
                for way in (1, -1):
                    j = (k - way * 70) % n
                    if self.own(line[j, :2]):
                        self.word("慢", line[j, :2], ahead[j] * way, 1.75, 1.7, 3.0, None, 0.006, white, True)
        rng = np.random.default_rng(31)
        for j in range(0, n, 90):
            r = rng.random(3)
            if r[0] < 0.12 + 0.75 * dense[j] and self.own(line[j, :2]):
                self.cover(line[j, :2] + np.array([ahead[j, 1], -ahead[j, 0]]) * (r[1] * 5.2 - 2.6), None, iron, collar, True)

    def solids(self, strip, rows, concrete, paint, grass, rails):
        """路口轉角的路緣石與分隔島，加進街景模型。strip 同 scenery.strip。"""
        up = np.array([0, 0, 1.0])

        def kerb(path, level, look, close=False, wide=0.18, tall=0.15):
            path = np.vstack([path, path[:1]]) if close else path
            z = self.z(path, level(path)) + LIFT
            d = np.gradient(path, axis=0)
            if close:
                d[0] = d[-1] = path[1] - path[-2]
            d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
            out = np.column_stack([d[:, 1], -d[:, 0], np.zeros(len(d))])  # 朝行進方向的右側
            a, b = (np.column_stack([path + out[:, :2] * x, z]) for x in (0, wide))
            strip(rows, look, a - up * 0.3, a + up * tall, -out)
            strip(rows, look, a + up * tall, b + up * tall, np.broadcast_to(up, a.shape))
            strip(rows, look, b - up * 0.3, b + up * tall, out)
            return b, z

        for one in self.parts:
            p, d = one["p"], one["d"]
            level = self.level(one)
            right = np.column_stack([d[:, 1], -d[:, 0]])
            for k, use in ((0, one["open"][0]), (-1, one["open"][1])):
                if not use:
                    continue
                order = np.arange(len(p)) if k == 0 else np.arange(len(p))[::-1]
                order = order[: len(p) // 2]
                gap = one["mouth"][order]
                if not self.own(p[order[0], :2]) or len(order) < 24:
                    continue
                run = order[(gap > 0.15) & (gap < 7)]
                if len(run) > 4 and one["kind"] != "service":
                    for side in (1, -1):
                        path = p[run, :2] + right[run] * side * (p[run, 3, None] + 0.02)
                        # 路緣石往外長，沿行進方向的右側才是外側
                        path = path if (side > 0) == (k == 0) else path[::-1]
                        if self.ring.near(path)[0].min() < HALF + 0.12:
                            path = path[self.ring.near(path)[0] > HALF + 0.12]
                        if len(path) > 3:
                            kerb(path, level, paint if one["kind"] == "tertiary" and side > 0 else concrete)
                            rails.append(path)
                if one["isle"]:
                    core = order[(gap > 3.2) & (gap < 11)]
                    if len(core) > 10:
                        c = p[core, :2]
                        t = np.linspace(0, 1, len(core))
                        w = 0.55 * np.sqrt(np.clip(np.minimum(t * 3.2, (1 - t) * 1.3), 0, 1)) + 0.04
                        rim = np.vstack([c - right[core] * w[:, None], (c + right[core] * w[:, None])[::-1]])
                        turn = (rim[:, 0] * np.roll(rim[:, 1], -1) - np.roll(rim[:, 0], -1) * rim[:, 1]).sum()
                        rim = rim if turn < 0 else rim[::-1]  # 順時針，右側朝內
                        kerb(rim, level, paint, True)
                        z = self.z(c, level(c)) + LIFT + 0.13
                        a, b = (np.column_stack([c + right[core] * (w * x)[:, None], z]) for x in (-0.95, 0.95))
                        strip(rows, grass, a, b, np.broadcast_to(up, a.shape))
                        rails.append(c)


def stencil(text: str, ffmpeg: Path, size: int = 40) -> list:
    """標字，由點陣拆成 0 到 1 之間的長方形 (x0, x1, y0, y1)，y 向上。"""
    import subprocess

    font = str(FONT).replace("\\", "/").replace(":", "\\:")
    raw = subprocess.run([str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", f"color=black:s={size}x{size}", "-vf", f"drawtext=fontfile='{font}':text='{text}':fontcolor=white:fontsize={size}:x=(w-tw)/2:y=(h-th)/2", "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    on = np.frombuffer(raw, np.uint8).reshape(size, size) > 110
    r, c = np.flatnonzero(on.any(axis=1)), np.flatnonzero(on.any(axis=0))
    return boxes(on[r[0] : r[-1] + 1, c[0] : c[-1] + 1])


def boxes(on: np.ndarray) -> list:
    """點陣拆成 0 到 1 之間的長方形 (x0, x1, y0, y1)，y 向上。"""
    out, live = [], {}
    for y in range(len(on) + 1):
        row = np.concatenate([[0], on[y].astype(int), [0]]) if y < len(on) else np.zeros(on.shape[1] + 2, int)
        now = set(zip(np.flatnonzero(np.diff(row) == 1).tolist(), np.flatnonzero(np.diff(row) == -1).tolist()))
        for span in [k for k in live if k not in now]:
            out.append([span[0] / on.shape[1], span[1] / on.shape[1], 1 - y / len(on), 1 - live.pop(span) / len(on)])
        for span in now - live.keys():
            live[span] = y
    return out


def rocks(sand, h, ring, block, rng) -> dict:
    """海灘上的礁石：零星幾群，大半埋在沙裡，露出不規則的頂部。"""
    from island import SOUTH, WEST

    out, spots = {}, np.argwhere(sand & (h > 0.08) & (h < 3.2) & ~block)
    if not len(spots):
        return out
    seeds = spots[rng.choice(len(spots), max(1, len(spots) // 420), replace=False)]
    for r, c in seeds:
        for k in range(int(rng.integers(2, 6))):
            q = np.array([c, r]) + rng.normal(0, 2.4, 2) * (k > 0)
            i, j = int(round(q[0])), int(round(q[1]))
            xy = q + [WEST, SOUTH]
            if not (0 <= i < h.shape[1] and 0 <= j < h.shape[0]) or h[j, i] < 0.05 or block[j, i] or ring.near(xy)[0] < 8:
                continue
            size = rng.uniform(0.45, 1.0) if k == 0 and rng.random() < 0.35 else rng.uniform(0.12, 0.36)
            out.setdefault(("reef_a", "reef_b")[int(rng.integers(2))], []).append([round(float(v), 3) for v in (*xy, h[j, i] - rng.uniform(0.28, 0.5) * size, rng.uniform(0, 360), size)])
    return out


def ledges(flat, h, ring, block, rng) -> dict:
    """礁岩平台上露出的大片岩盤：寬而扁，大半埋在地裡，成片聚在一起。"""
    from island import SOUTH, WEST

    out, spots = {}, np.argwhere(flat & (h > 0.2) & ~block)
    if not len(spots):
        return out
    for r, c in spots[rng.choice(len(spots), max(1, len(spots) // 260), replace=False)]:
        for k in range(int(rng.integers(2, 6))):
            q = np.array([c, r]) + rng.normal(0, 3.0, 2) * (k > 0)
            i, j = int(round(q[0])), int(round(q[1]))
            xy = q + [WEST, SOUTH]
            if not (0 <= i < h.shape[1] and 0 <= j < h.shape[0]) or not flat[j, i] or h[j, i] < 0.12 or block[j, i] or ring.near(xy)[0] < 8:
                continue
            size = rng.uniform(0.5, 1.5)
            out.setdefault("reef_b", []).append([round(float(v), 3) for v in (*xy, h[j, i] - rng.uniform(0.1, 0.4) * size, rng.uniform(0, 360), size)])
    return out


PLANTS = Path(__file__).resolve().parents[2] / "world" / "thicket" / "0.2.0"  # 引擎植物工具長的樹，還沒有模型時不擺
# 海岸植物：離海多遠（公尺）有多密。依 iNaturalist 島上 48 筆林投、56 筆刺葵的位置：林投中位數離海 48 m，刺葵 64 m，八成分別在 19 到 99 m、35 到 162 m
SHORE = {"pandanus": ([12, 20, 38, 80, 130], [0, 0.8, 1, 0.3, 0], (0.75, 1.1), 4.5, 3.4), "phoenix": ([28, 40, 52, 95, 170], [0, 0.8, 1, 0.35, 0], (0.75, 1.15), 3, 2.2)}
# 草海桐：緊貼沙灘與礁岩後緣，連成一片。離沙灘、礁岩或海多遠（公尺）的地面有幾成被蓋住
HEDGE = "scaevola", [1.5, 5, 14, 28, 45], [0.35, 0.72, 0.70, 0.30, 0]


def coastal(inner, h, ring, block, rng) -> dict:
    """林投與刺葵：成叢長在海岸後方。inner 為離海距離，block 為街道、房屋、沙灘、碼頭與觀景視野。"""
    from island import SOUTH, WEST

    out, room = {}, distance_transform_edt(~block)
    for kind, (far, share, sizes, clear, gap) in SHORE.items():
        free = room > clear  # 樹冠不要伸到路上或屋裡
        spots, taken = np.argwhere(free & (inner > far[0]) & (inner < far[-1]) & (h > 2)), {}  # taken 以間距為格，只比鄰近九格
        if not len(spots):
            continue
        spots = spots[rng.choice(len(spots), max(1, len(spots) // 700), replace=False)]
        for r, c in spots[rng.random(len(spots)) < np.interp(inner[spots[:, 0], spots[:, 1]], far, share)]:
            for k in range(int(rng.integers(2, 7))):
                q = np.array([c, r]) + rng.normal(0, 4.5, 2) * (k > 0)
                i, j = int(round(q[0])), int(round(q[1]))
                xy = q + [WEST, SOUTH]
                if not (0 <= i < h.shape[1] and 0 <= j < h.shape[0]) or not free[j, i] or inner[j, i] < far[0] or h[j, i] < 2 or ring.near(xy)[0] < 5 + clear:
                    continue
                x, y = int(q[0] // gap), int(q[1] // gap)
                if any(np.hypot(*(p - q)) < gap for a in (-1, 0, 1) for b in (-1, 0, 1) for p in taken.get((x + a, y + b), [])):
                    continue
                taken.setdefault((x, y), []).append(q)
                out.setdefault(f"{kind}_{'ab'[int(rng.integers(2))]}", []).append([round(float(v), 3) for v in (*xy, h[j, i] - 0.1, rng.uniform(0, 360), rng.uniform(*sizes))])
    return out


def swell(size, wide, rng):
    """大小約 wide 公尺的起伏，換成 0 到 1 均勻分布。"""
    rough = gaussian_filter(rng.standard_normal((size // 4 + 3, size // 4 + 3)).astype("f4"), wide / 4, mode="wrap")
    return ndtr(zoom(rough / rough.std(), 4, order=1)[:size, :size])


def hedge(edge, h, road, block, rng) -> dict:
    """草海桐：先決定哪幾片地被蓋住，片內叢叢相疊，越靠片的邊緣越小、越散。edge 為離沙灘、礁岩或海的距離，road 為離環島公路的距離。"""
    from island import SOUTH, WEST

    kind, far, share = HEDGE
    lump = swell(h.shape[0], 9, rng) * 0.75 + swell(h.shape[0], 3, rng) * 0.25
    patch = (lump < np.interp(edge, far, share)) & (edge > far[0]) & (edge < far[-1]) & (h > 0.6) & (distance_transform_edt(~block) > 1.8) & (road > 7)
    deep = distance_transform_edt(patch)
    spots = np.argwhere(patch)
    out, taken = {}, np.zeros(h.shape, bool)
    for r, c in spots[rng.permutation(len(spots))]:
        if taken[r, c]:
            continue
        inside = min(deep[r, c] / 3.5, 1)
        gap, size = 1.2 + 1.1 * inside, (0.55 + 0.75 * inside) * rng.uniform(0.82, 1.18)
        k = math.ceil(gap)
        a, b = np.mgrid[-k : k + 1, -k : k + 1]
        a, b = a[near := np.hypot(a, b) < gap] + r, b[near] + c
        ok = (a >= 0) & (b >= 0) & (a < h.shape[0]) & (b < h.shape[1])
        taken[a[ok], b[ok]] = True
        x, y = np.array([c, r]) + rng.uniform(-0.45, 0.45, 2)
        out.setdefault(f"{kind}_{'a' if size > 0.85 else 'b'}", []).append([round(float(v), 3) for v in (x + WEST, y + SOUTH, h[r, c] - 0.12, rng.uniform(0, 360), size)])
    return out


def ease(h, land, shore, block):
    """沙灘與礁岩岸的地面順著岸線斜入水中。原本岸邊第一格就高出水面數十公分，水線會一格一格的。"""
    inner, outer = (np.minimum(distance_transform_edt(x), 9) for x in (land, ~land))
    off = gaussian_filter(np.where(land, inner - 0.5, 0.5 - outer).astype("f4"), 2)  # 離磨順後的岸線多遠
    part = np.clip(off, 0.28, 0.84)
    ok = land & shore & (distance_transform_edt(~block) > 3)
    out = np.where(ok & (inner < 5), np.minimum(h, np.maximum(0.1 + 0.25 * off, 0.12)), h)
    return np.where(ok & (inner < 1.2), 0.1 * part / (1 - part), out)  # 水邊的海床低 0.1 m，依此讓水線落在磨順的岸線上


def bedrock(reef, inner, road, rng):
    """岩岸露出礁岩的範圍，0 到 255。靠海是岩石，往內 10 到 26 m 之間參差地換成草地。"""
    line = 10 + 14 * (0.7 * swell(inner.shape[0], 12, rng) + 0.3 * swell(inner.shape[0], 3, rng))
    return np.rint(reef * np.clip((line - inner) / 2, 0, 1) * np.clip((road - 5) / 2, 0, 1) * 255).astype(np.uint8)


def crown(rock) -> list:
    """花瓶岩頂端的草海桐。岩頂在離原點 8.4 到 9.1 m 高，半徑 3 m 內大致平坦。"""
    e, n, z, _, size = rock
    return [[round(e + size * r * math.cos(a), 3), round(n + size * r * math.sin(a), 3), round(z + 8.72 * size, 3), round(97 * k % 360, 1), s] for k, (r, a, s) in enumerate(((0.3, 0, 1.15), (1.7, 0.6, 1.0), (1.9, 2.3, 1.05), (1.6, 3.7, 0.95), (2.2, 5.1, 0.9), (2.7, 1.5, 0.75), (2.7, 3.0, 0.75)))]


def make(island: Path, osm: Path, out: Path, ffmpeg: Path):
    import export
    import island as islet
    import routes
    from tir_gis import package

    if out.exists():
        raise ValueError(f"{out} 已存在")
    data = json.loads((island / "island.json").read_text("utf-8"))
    west, south, m = islet.WEST, islet.SOUTH, islet.M
    h, extra = np.zeros((m, m), "f4"), {k: np.zeros((m, m), np.uint8) for k in islet.LAYERS}
    tiles = sorted(x for x in island.glob("tw121_*"))
    place = lambda t: np.s_[(b := int(t.name.split("_")[2]) * 1000 - south) : b + 1001, (a := int(t.name.split("_")[1]) * 1000 - west) : a + 1001]
    for t in tiles:
        h[place(t)] = export._terrain(t / "terrain.tif")
        with np.load(t / "extra.npz") as f:
            for k in extra:
                extra[k][place(t)] = f[k]
    ring = Ring(np.array(data["path"]))
    land = h > 0.03
    source = islet.Source(osm)
    trails = routes.trails(source)
    parts = shape(trace(source, ring, [x["line"] for x in trails.values()]), ring, lambda xy: islet.at(h, xy), [x["line"] for x in trails.values()])
    new = grade(h, west, south, parts, ring, land)
    band = bands(parts, h.shape, west, south)
    extra["street"] = np.maximum(extra["street"], np.rint(band * 255).astype(np.uint8))
    rng = np.random.default_rng(2026)
    lane = np.ones(land.shape, bool)
    c, r = np.rint(ring.line[:, :2] - [west, south]).astype(int).T
    lane[r, c] = False
    road = distance_transform_edt(lane)
    new = ease(new, land, np.maximum.reduce([extra[k] for k in ("sand", "flat", "reef")]) > 60, (np.maximum.reduce([extra[k] for k in ("street", "roof", "quay")]) > 20) | (road < 7))
    for kind in ("reef_a", "reef_b", "reef_c"):  # 原有的礁石跟著降低的地面，不浮空
        for x in data["objects"].get(kind, []):
            r, c = round(x[1] - south), round(x[0] - west)
            x[2] = round(x[2] + min(float(new[r, c] - h[r, c]), 0), 3)
    stones = rocks((extra["sand"] > 128) | (extra["flat"] > 128), new, ring, (extra["street"] > 20) | (extra["roof"] > 0), rng)
    slabs = ledges(extra["flat"] > 128, new, ring, (extra["street"] > 20) | (extra["roof"] > 0), np.random.default_rng(967))  # 自己的亂數，其他東西的位置不變
    block = np.maximum.reduce([extra[k] for k in ("street", "roof", "sand", "flat", "quay", "view")]) > 20
    ready = lambda kind: all((PLANTS / f"{kind}_{v}_lod0.glb").exists() for v in "ab")
    strand, inner = np.maximum(extra["sand"], extra["flat"]) > 128, distance_transform_edt(land)
    extra["reef"] = bedrock(extra["reef"] > 128, inner, road, np.random.default_rng(969))
    green = coastal(inner, new, ring, block, np.random.default_rng(968)) if all(map(ready, SHORE)) else {}
    if ready(HEDGE[0]):
        green |= hedge(distance_transform_edt(land & ~strand), new, road, block, np.random.default_rng(970))
        for rock in data["objects"].get("vase_rock", []):
            green.setdefault(f"{HEDGE[0]}_b", []).extend(crown(rock))
    for some in (stones, slabs, green):
        for k, v in some.items():
            data["objects"].setdefault(k, []).extend(v)
    for t in tiles:
        (out / t.name).mkdir(parents=True)
        a, b = (int(v) for v in t.name.split("_")[1:])
        package.write_terrain(out / t.name / "terrain.tif", new[place(t)], a * 1000, (b + 1) * 1000)
        np.savez_compressed(out / t.name / "extra.npz", **{k: v[place(t)] for k, v in extra.items()})
    shutil.copyfile(island / "land.npz", out / "land.npz")
    data["routes"] = routes.save(trails)
    data["streets"], data["stencils"] = save(parts), {k: stencil(k, ffmpeg) for k in WORD}
    report = {"streets": len(parts), "streets_m": round(sum(len(x["p"]) for x in parts) * 0.5), "junctions": len(mouths(parts)), "islands": sum(x["isle"] and any(x["open"]) for x in parts),
              "rocks_added": sum(map(len, stones.values())), "ledges_added": sum(map(len, slabs.values())), "shore_plants": {k: len(v) for k, v in green.items()}, "moved_m": round(float(np.abs(new - h).max()), 2)}
    data["report"] |= report
    package.write_json(out / "island.json", data)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("island", type=Path)
    a.add_argument("--osm", type=Path, required=True)
    a.add_argument("--ffmpeg", type=Path, default=Path("ffmpeg"))
    a.add_argument("out", type=Path)
    x = a.parse_args()
    make(x.island, x.osm, x.out, x.ffmpeg)
