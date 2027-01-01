"""由 OpenStreetMap 與 20 m DTM 產生小琉球的地形、環島路線、房屋與海岸，供 export.py --island 使用。

道路、海岸線、房屋輪廓與沙灘位置取自 OpenStreetMap（© OpenStreetMap contributors，ODbL），高程取自內政部 DTM。
房屋的樓層、外牆與門窗，礁岩的起伏與漁船的位置都是推估，不是現場實況。原始檔只讀不改。
"""

import argparse
import heapq
import json
import math
from pathlib import Path

import numpy as np
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import transform
from scipy.ndimage import distance_transform_edt, gaussian_filter, gaussian_filter1d, label, map_coordinates, uniform_filter
from scipy.spatial import cKDTree

import landcover
import town
from tir_gis import dtm, glb, package

WEST, SOUTH, WIDE = 182000, 2468000, 6  # 6 × 6 km，四周都留有海面
SIZE, M = 1000, 6001
BEND = 6.0  # 路線平滑的公尺數，街角最小半徑約 8 m
RELIEF = 25.0  # 縱坡平滑的公尺數
QUAY = 1.6  # 碼頭離海面的最低高度
STREETS = "residential", "unclassified", "service", "tertiary", "pedestrian", "living_street"
# 負責人 2026-12-26 指定的靠海路線，取代屏 202 的三段。各為依序經過的 OSM 節點，全程走真實道路
COASTAL = {
    "三民路海側": [476662480, 2406619052, 476662404, 2406618946, 2406618927],
    "大福漁港": [2406736705, 2406736675, 2406569031, 940496117, 11027974693, 940496710, 940496673],
    "肚仔坪路": [940496728, 6318436860, 2406736154, 940496713],
}
LAYERS = "street", "sand", "quay", "reef", "roof", "view", "flat", "deep"
DEEP = 25.5  # deep 圖層 255 代表的水深（公尺）
# 媒體描述沿海行駛、車窗外整片礁岩與海的路段（微笑台灣〈前方到站是厚石裙礁〉），兩端為 OSM 節點：厚石裙礁、老鼠石
SEASIDE = (2406822529, 2406822543),
EYE, CANOPY = 1.5, 7.0  # 騎車的眼高；樹冠大約的高度
TEMPLE = "宮", "寺", "廟", "堂", "壇", "府", "殿"


class Source:
    def __init__(self, path: Path):
        self.items = json.loads(path.read_text("utf-8"))["elements"]

    def ways(self, test):
        for x in self.items:
            if x["type"] == "way" and test(x.get("tags", {})):
                e, n = transform("EPSG:4326", "EPSG:3826", [p["lon"] for p in x["geometry"]], [p["lat"] for p in x["geometry"]])
                yield x, np.column_stack([e, n])


def basins(source: Source) -> list[np.ndarray]:
    """港口水面：遊艇港與漁港的範圍。杉福漁港在 OpenStreetMap 是由外圈組成的關係。"""
    test = lambda t: t.get("leisure") == "marina" or t.get("landuse") == "harbour" and t.get("natural") == "water"
    out = [p for x, p in source.ways(test) if len(p) > 3 and x["nodes"][0] == x["nodes"][-1]]
    for x in source.items:
        if x["type"] != "relation" or not test(x.get("tags", {})):
            continue
        for m in x["members"]:
            g = m.get("geometry") or []
            if m.get("role") == "outer" and len(g) > 3 and g[0] == g[-1]:
                out.append(np.column_stack(transform("EPSG:4326", "EPSG:3826", [q["lon"] for q in g], [q["lat"] for q in g])))
    return out


def bank(h: np.ndarray, land: np.ndarray, away: np.ndarray, level: np.ndarray) -> np.ndarray:
    """環島公路兩側的地面高。away 為離中線的距離，level 為最近的路面高。

    岸上以 1:1.4 的邊坡接回原地形；水面上只留路肩的邊坡，坡腳以外維持水面（0）。"""
    spare = np.maximum(away - 5.0, 0) * 0.7
    shaped = np.clip(np.where(land, h, 0), level - spare, level + spare)
    return np.where(land | (away < 5) | (shaped > 0.3), shaped, 0)


def wharf(h: np.ndarray, quay: np.ndarray, harbour: np.ndarray, away: np.ndarray, level: np.ndarray) -> np.ndarray:
    """碼頭鋪面：離水 14 m 內是平的，再往內以邊坡接回原地形。harbour 為離港口水面的距離，away、level 為離環島公路的距離與路面高。"""
    top = QUAY + 0.7 * np.maximum(harbour - 14, 0)
    top = np.maximum(top, level - 0.03 - 1.0 * np.maximum(away - 5, 0))  # 路肩以外才降到碼頭
    return np.where(quay & (away > 4.5), np.minimum(h, top), h)


def walls(rings: list, ground, hard, line: np.ndarray) -> list:
    """碼頭臨水的邊界，用來立直立的岸壁。rings 為 (外框, 水在不在裡面)，ground(xy) 為地面高度，hard(xy) 為是不是碼頭，line 為環島公路，離它太近的往水面移，不壓到路面。

    每段記兩端位置與各自朝水面的方向。轉角兩側共用同一個方向，牆面才接得起來。"""
    road, out = cKDTree(line), []
    for p, wet in rings:
        p = p[:-1] if (p[0] == p[-1]).all() else p
        p = p if area(p) > 0 else p[::-1]
        p = p[np.hypot(*(p - np.roll(p, 1, axis=0)).T) > 0.5]
        q = np.roll(p, -1, axis=0)
        long = np.hypot(*(q - p).T)
        along = (q - p) / long[:, None]
        water = np.column_stack([-along[:, 1], along[:, 0]]) * (1 if wet else -1)  # 逆時針時，左手邊是裡面
        count = np.ceil(long / 0.5).astype(int)
        edge = np.repeat(np.arange(len(p)), count)
        part = np.concatenate([np.arange(k) / k for k in count])
        spot = p[edge] + (q - p)[edge] * part[:, None]
        behind = spot - water[edge] * 1.6
        push = np.maximum(4.9 - road.query(spot)[0], 0)
        ok = fill((ground(behind) > 0.8) & hard(behind) & (ground(spot + water[edge] * (1.6 + push[:, None])) < 0.05), 8)
        spot = spot + water[edge] * push[:, None]
        if not ok.any():
            continue
        # 轉角的方向：兩邊法線的平分線，伸長到兩面牆剛好相接
        turn = np.roll(water, 1, axis=0) + water
        turn = turn * np.minimum(2 / np.maximum((turn**2).sum(axis=1), 1e-6), 2.2 / np.maximum(np.hypot(*turn.T), 1e-6))[:, None]
        for run in stretches(ok):
            if len(run) < 5:
                continue
            closed = len(run) == len(ok)
            stops, last = [], 0.0
            for n, k in enumerate(run):
                corner = part[k] == 0
                last = 0.0 if corner else last + long[edge[k]] / count[edge[k]]
                if n == 0 or corner or n == len(run) - 1 or last >= (1 if push[k] else 4):
                    stops.append((spot[k], turn[edge[k]] if corner else water[edge[k]], edge[k], corner))
                    last = 0.0
            k = 0
            while k < len(stops) - 1 and len(stops) > 2:  # 太短或往回走的一小段，牆頂的四角會交叉，併進隔壁
                (a, f, m, _), (b, g, _, _) = stops[k], stops[k + 1]
                if sound(a, f, b, g, along[m], water[m]):
                    k += 1
                    continue
                inner = [j for j in (k, k + 1) if 0 < j < len(stops) - 1]
                del stops[min(inner, key=lambda j: stops[j][3])]  # 先拿掉不是轉角的
                k = max(k - 1, 0)
            if closed:
                stops.append(stops[0])
            else:  # 兩頭多伸一點，和另一道牆或岸邊的地面疊在一起
                (a, _, m, _), (b, _, n, _) = stops[0], stops[-1]
                stops[0], stops[-1] = (a - along[m] * 0.9, water[m], m, False), (b + along[n] * 0.9, water[n], n, False)
            for n, ((a, f, m, _), (b, g, *_)) in enumerate(zip(stops, stops[1:])):
                if math.dist(a, b) > 0.05:
                    out.append({"kind": "quay", "at": ((a + b) / 2).round(3).tolist(), "ends": [a.round(3).tolist(), b.round(3).tolist()], "out": [f.round(4).tolist(), g.round(4).tolist()],
                                "face": water[m].round(5).tolist(), "caps": [not closed and n == 0, not closed and n == len(stops) - 2]})
    return out


def sound(a, f, b, g, along, water) -> bool:
    """一段牆頂的四角（臨水 0.9 m、靠岸 1.2 m）依序轉同一個方向，沒有交叉，也不會窄到看不見。"""
    cross = lambda p, q: p[0] * q[1] - p[1] * q[0]
    four = [a + f * 0.9, b + g * 0.9, b - g * 1.2, a - f * 1.2]
    turn = [cross(four[k - 2] - four[k - 3], four[k - 1] - four[k - 2]) for k in range(4)]
    return bool((b - a) @ along > 0 and max(np.array(turn) * np.sign(cross(along, water))) < -0.1)


def fill(ok: np.ndarray, most: int) -> np.ndarray:
    """補上環狀序列裡不超過 most 個的缺口。轉角附近的取樣點會落到另一邊，不算真的缺口。"""
    out = ok.copy()
    if ok.any():
        for run in stretches(~ok):
            if len(run) <= most:
                out[run] = True
    return out


def stretches(ok: np.ndarray) -> list:
    """環狀序列裡連續為真的各段，以位置列出。"""
    if ok.all():
        return [np.arange(len(ok))]
    start = int(np.argmin(ok))
    order = np.roll(np.arange(len(ok)), -start)
    cut = np.flatnonzero(np.diff(ok[order].astype(int))) + 1
    return [x for x in np.split(order, cut) if len(x) and ok[x[0]]]


def seabed(sea: np.ndarray, lined: np.ndarray) -> np.ndarray:
    """水深（公尺）。離岸越遠越深，最深 8 m；lined 為岸壁所在的格子，牆前直接有 3 m。"""
    if not sea.any():
        return np.zeros(sea.shape, "f4")
    far = distance_transform_edt(sea)
    deep = np.clip(0.12 * far, 0.1, 8)
    if lined.any():
        wall = distance_transform_edt(~lined)
        deep = np.where((wall < far + 2) & (wall < 40), np.maximum(deep, 3), deep)
    return np.where(sea, deep, 0).astype("f4")


def lookouts(source: Source, line: np.ndarray) -> np.ndarray:
    """路旁真有觀景點或涼亭的路段，對應 line 的每一點。海景只在這些地方打開，其餘維持樹林。"""
    test = lambda t: t.get("tourism") == "viewpoint" or t.get("amenity") == "shelter" or t.get("name", "").endswith("亭")
    ends = [k for pair in SEASIDE for k in pair]
    spots, marks = [p.mean(axis=0) for _, p in source.ways(test)], {}
    for x in source.items:
        if x["type"] == "node" and (test(x.get("tags", {})) or x["id"] in ends):
            marks[x["id"]] = np.array([v[0] for v in transform("EPSG:4326", "EPSG:3826", [x["lon"]], [x["lat"]])])
    spots += [p for k, p in marks.items() if k not in ends]
    far, tree = np.append(0, np.cumsum(np.hypot(*(np.roll(line, -1, axis=0) - line).T))), cKDTree(line)
    ring, out = mask([polygon(line)]), np.zeros(len(line), bool)
    for spot in spots:
        gap, k = tree.query(spot)
        c, r = np.rint(spot - [WEST, SOUTH]).astype(int)
        if gap < 12 or gap < 40 and not ring[r, c]:  # 離路遠一點的要在靠海側
            along = np.abs(far[:-1] - far[k])
            out |= np.minimum(along, far[-1] - along) < 75
    for a, b in SEASIDE:
        a, b = sorted(tree.query(marks[k])[1] for k in (a, b))
        turn = np.arange(len(line))
        out |= (turn >= a) & (turn <= b) if b - a < len(line) / 2 else (turn >= b) | (turn <= a)
    return out


def outlook(h: np.ndarray, land: np.ndarray, line: np.ndarray, level: np.ndarray, wide: np.ndarray) -> np.ndarray:
    """要留出海景的範圍：wide 路段靠海側 120 m 內，樹冠會擋到視線的地方。崖下夠低的樹照留，地形不動。"""
    n, e = np.mgrid[:M, :M].astype("<f4")
    c, r = np.rint(line[wide] - [WEST, SOUTH]).astype(int).T
    near = np.ones((M, M), bool)
    near[r, c] = False
    near = (distance_transform_edt(near) < 120) & land & ~mask([polygon(line)])
    away, k = cKDTree(line).query(np.column_stack([e[near] + WEST, n[near] + SOUTH]), workers=4)
    out = np.zeros((M, M), "<f4")
    out[near] = wide[k] & (h[near] + CANOPY > level[k] + EYE - 0.08 * away)
    return np.clip(gaussian_filter(out, 2) * 1.5, 0, 1) * land


def seaward(shore: np.ndarray, land: np.ndarray, dem: np.ndarray, block: np.ndarray) -> np.ndarray:
    """沙灘與潮間帶到海岸線之間的低地。OpenStreetMap 的海岸線畫在礁盤外緣，這一段是退潮會露出的礁岩，不是草地。"""
    low = land & ~shore & ~block & (gaussian_filter(dem, 6) < 1.0) & (distance_transform_edt(land) < 100) & (distance_transform_edt(~shore) < 70)
    part, _ = label(low)
    keep = np.intersect1d(part[distance_transform_edt(~shore) < 2], part[distance_transform_edt(land) < 2])
    return np.isin(part, keep[keep > 0])


def platform(dem: np.ndarray, flat: np.ndarray, away: np.ndarray, rng) -> np.ndarray:
    """潮間帶的礁岩平台：依實際高程，低平，分成一階一階的岩面，中間有溝槽，低窪處是和海相通的潮池（高度 0）。away 為離平台邊緣的公尺數。"""
    noise = lambda s: (lambda g: g / g.std())(gaussian_filter(rng.standard_normal(dem.shape).astype("<f4"), s))
    bump = 0.10 * noise(1.5) + 0.12 * noise(5)
    pool = (noise(4) > 1.1) & (away > 5) & (dem < 0.8)
    level, part = np.divmod(bump / 0.16, 1)
    bump = 0.16 * (level + np.clip(part * 3 - 1, 0, 1))  # 珊瑚礁石灰岩的岩階，邊緣陡
    bump -= 0.24 * np.clip(1.8 - np.abs(noise(3)) / 0.09, 0, 1)  # 海水沖出的溝槽
    h = np.clip(np.maximum(gaussian_filter(dem, 3), 0) * 0.8 + 0.36 + bump, 0.1, 1.6)
    return np.where(flat, np.where(pool, 0, h), 0).astype("<f4")


def chain(pieces: list) -> tuple[list, np.ndarray]:
    """把 (節點編號, 座標) 的各段接成一條封閉線，不重複列出起點。回傳節點編號與座標。"""
    place, link = {}, {}
    for ids, xy in pieces:
        place |= dict(zip(ids, xy))
        for a, b in zip(ids, ids[1:]):
            link.setdefault(a, set()).add(b)
            link.setdefault(b, set()).add(a)
    odd = [k for k, v in link.items() if len(v) != 2]
    if odd:
        raise ValueError(f"路線沒有接成單一圈：{odd[:5]}")
    start = min(link)
    seq, last = [start], None
    while True:
        step = min(k for k in link[seq[-1]] if k != last)
        if step == start:
            break
        last = seq[-1]
        seq.append(step)
    if len(seq) != len(link):
        raise ValueError("路線不只一圈")
    return seq, np.array([place[k] for k in seq])


def shortest(link: dict, place: dict, a, b) -> list:
    """道路網上的最短路徑，回傳節點編號。"""
    far, back, queue = {a: 0.0}, {}, [(0.0, a)]
    while queue:
        d, k = heapq.heappop(queue)
        if k == b:
            out = [b]
            while out[-1] != a:
                out.append(back[out[-1]])
            return out[::-1]
        if d > far[k]:
            continue
        for m in link.get(k, ()):
            g = d + math.dist(place[k], place[m])
            if g < far.get(m, math.inf):
                far[m], back[m] = g, k
                heapq.heappush(queue, (g, m))
    raise ValueError(f"道路不相通：{a} 到 {b}")


def detour(ids: list, xy: np.ndarray, via: list, link: dict, place: dict) -> tuple[list, np.ndarray]:
    """環線上 via 頭尾兩點之間較短的一段，改走 via 依序經過的道路節點。"""
    seq = [via[0]]
    points = [place[via[0]]]
    for a, b in zip(via, via[1:]):
        step = shortest(link, place, a, b)[1:]
        seq += step
        points += [place[k] for k in step]
    i, j = ids.index(via[0]), ids.index(via[-1])
    ids, xy = ids[i:] + ids[:i], np.roll(xy, -i, axis=0)
    j = (j - i) % len(ids)
    closed = np.vstack([xy, xy[:1]])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(closed, axis=0).T))])
    if s[j] <= s[-1] / 2:
        return seq + ids[j + 1 :], np.vstack([points, xy[j + 1 :]])
    return ids[: j + 1] + seq[1:-1][::-1], np.vstack([xy[: j + 1], np.array(points[1:-1][::-1]).reshape(-1, 2)])


def network(source: Source) -> tuple[dict, dict]:
    """車子能走的道路網：相鄰節點與座標。"""
    link, place = {}, {}
    for x, p in source.ways(lambda t: t.get("highway") in (*STREETS, "track")):
        place |= dict(zip(x["nodes"], p))
        for a, b in zip(x["nodes"], x["nodes"][1:]):
            link.setdefault(a, set()).add(b)
            link.setdefault(b, set()).add(a)
    return link, place


def trim(p: np.ndarray, line: np.ndarray, tree: cKDTree, room: float) -> np.ndarray | None:
    """房屋壓到路面時，沿路緣切掉。剩不到四成就不要。"""
    whole = area(p)
    for _ in range(8):
        dense = np.vstack([np.linspace(a, b, max(2, int(2 * math.dist(a, b)) + 1)) for a, b in zip(p, np.roll(p, -1, axis=0))])
        far, k = tree.query(dense)
        if far.min() >= room - 0.05:
            return p
        k = int(k[far.argmin()])
        ahead = line[(k + 1) % len(line)] - line[k - 1]
        side = np.array([ahead[1], -ahead[0]]) / np.hypot(*ahead)
        side = side if (p.mean(axis=0) - line[k]) @ side > 0 else -side
        d = (p - line[k]) @ side - room
        out = []
        for a, b, x, y in zip(p, np.roll(p, -1, axis=0), d, np.roll(d, -1)):
            if x >= 0:
                out.append(a)
            if (x >= 0) != (y >= 0):
                out.append(a + (b - a) * x / (x - y))
        if len(out) < 3:
            return None
        p = np.array(out)
        p = p[np.hypot(*(p - np.roll(p, 1, axis=0)).T) > 0.05]
        if len(p) < 3 or area(p) < 0.4 * whole:
            return None
    return None


def area(p: np.ndarray) -> float:
    """逆時針為正。"""
    q = np.roll(p, -1, axis=0)
    return float((p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]).sum() / 2)


def smooth_ring(p: np.ndarray, step: float) -> np.ndarray:
    """封閉線等距取樣並磨圓轉角，逆時針排列。"""
    p = p if area(p) > 0 else p[::-1]
    closed = np.vstack([p, p[:1]])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(closed, axis=0).T))])
    at = np.linspace(0, s[-1], round(s[-1] / step) + 1)[:-1]
    q = np.column_stack([np.interp(at, s, closed[:, k]) for k in (0, 1)])
    return gaussian_filter1d(q, BEND / step, axis=0, mode="wrap")


def mask(shapes: list) -> np.ndarray:
    """多邊形或折線轉成每公尺一點的 [北, 東] 圖。"""
    if not shapes:
        return np.zeros((M, M), bool)
    where = from_origin(WEST - 0.5, SOUTH + M - 0.5, 1, 1)
    return rasterize(shapes, (M, M), transform=where, all_touched=False, dtype="uint8")[::-1] > 0


def polygon(p: np.ndarray) -> dict:
    return {"type": "Polygon", "coordinates": [np.vstack([p, p[:1]]).tolist()]}


def at(grid: np.ndarray, xy: np.ndarray, order: int = 1) -> np.ndarray:
    return map_coordinates(grid, [xy[:, 1] - SOUTH, xy[:, 0] - WEST], order=order, mode="nearest")


def relief(folder: Path) -> np.ndarray:
    """1 m 高程。沒有資料的海面先以最近的陸地補上，海岸線另外決定。"""
    grid = np.full((WIDE * 50 + 1, WIDE * 50 + 1), np.nan)
    for path in sorted(folder.glob("9417*dem.grd")):
        p = dtm.read_points(path)
        c, r = ((p[:, :2] - [WEST, SOUTH]) // dtm.STEP).astype(int).T
        ok = (c >= 0) & (r >= 0) & (c < grid.shape[1]) & (r < grid.shape[0])
        grid[r[ok], c[ok]] = p[ok, 2]
    if np.isfinite(grid).sum() < 15000:
        raise ValueError("小琉球的地形資料不足")
    near = distance_transform_edt(np.isnan(grid), return_distances=False, return_indices=True)
    grid = grid[tuple(near)]
    q = np.arange(M) / dtm.STEP
    return map_coordinates(grid, np.meshgrid(q, q, indexing="ij"), order=3, mode="nearest").astype("<f4")


def box_of(p: np.ndarray) -> dict:
    """最小外接矩形。"""
    best = None
    for a, b in zip(p, np.roll(p, -1, axis=0)):
        d = b - a
        long = math.hypot(*d)
        if long < 0.5:
            continue
        u = d / long
        v = np.array([-u[1], u[0]])
        x, y = p @ u, p @ v
        size = np.ptp(x) * np.ptp(y)
        if best is None or size < best[0]:
            best = size, u, v, (x.max() + x.min()) / 2, (y.max() + y.min()) / 2, np.ptp(x), np.ptp(y)
    size, u, v, x, y, wide, deep = best
    return {"middle": (u * x + v * y).tolist(), "facing": v.tolist(), "wide": float(wide), "deep": float(deep), "fill": abs(area(p)) / size}


def buildings(source: Source, line: np.ndarray, front: np.ndarray, busy: np.ndarray) -> tuple[list, int, int]:
    """各房屋的輪廓、樓層與樣式。壓到環島公路的沿路緣切掉，切掉太多的不放。front 為離最近街道的距離。"""
    tree, out, dropped, cuts = cKDTree(line), [], 0, 0
    for x, p in source.ways(lambda t: "building" in t):
        tags = x["tags"]
        p = p[:-1] if (p[0] == p[-1]).all() else p
        p = p[np.hypot(*(p - np.roll(p, 1, axis=0)).T) > 0.05]
        if len(p) < 3 or abs(area(p)) < 8:
            continue
        p = p if area(p) > 0 else p[::-1]
        whole = p
        p = trim(p, line, tree, 4.6)
        if p is None:
            dropped += 1
            continue
        cuts += p is not whole
        roll = np.random.default_rng(x["id"]).random(8)
        size, name = area(p), tags.get("name", "")
        temple = tags["building"] == "temple" or tags.get("amenity") == "place_of_worship" or name.endswith(TEMPLE)
        floors = 1 if temple or tags["building"] in ("roof", "bunker", "hut") or size < 35 else 1 + int(roll[0] * 1.7) if size < 60 else 2 + int(roll[0] * 2.4)
        if tags["building"] in ("industrial", "school"):
            floors = 1 if tags["building"] == "industrial" else 3
        if str(tags.get("building:levels", "")).isdigit():
            floors = int(tags["building:levels"])
        side = np.roll(p, -1, axis=0) - p
        long = np.hypot(*side.T)
        outward = (p + np.roll(p, -1, axis=0)) / 2 + np.column_stack([side[:, 1], -side[:, 0]]) / long[:, None] * 1.5
        reach = at(front, outward) + np.where(long < 3, 50, 0)
        out.append({"p": p.round(3).tolist(), "floors": floors, "temple": bool(temple), "tin": bool(tags["building"] == "industrial" or roll[1] < 0.28), "open": tags["building"] == "roof",
                    "front": int(reach.argmin()), "shop": bool(reach.min() < 9 and roll[2] < 0.25 + 0.5 * float(at(busy, outward[:1])[0])), "roll": roll.round(4).tolist(), "kind": "house", **box_of(p)})
    return out, dropped, cuts


def triangles(p: np.ndarray) -> list:
    """逆時針多邊形切成三角形。"""
    ring, out = list(range(len(p))), []
    turn = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    while len(ring) > 3:
        for k in range(len(ring)):
            i, j, m = ring[k - 1], ring[k], ring[(k + 1) % len(ring)]
            a, b, c = p[i], p[j], p[m]
            if turn(a, b, c) <= 1e-9:
                continue
            if any(turn(a, b, p[q]) >= 0 and turn(b, c, p[q]) >= 0 and turn(c, a, p[q]) >= 0 for q in ring if q not in (i, j, m)):
                continue
            out.append((i, j, m))
            ring.pop(k)
            break
        else:
            ring.pop(min(range(len(ring)), key=lambda k: abs(turn(p[ring[k - 1]], p[ring[k]], p[ring[(k + 1) % len(ring)]]))))
    return out + [tuple(ring)]


class Mesh(town.Build):
    """同 town.Build，另可加三角形，一種外觀的面太多時分成幾份。"""

    def tri(self, look, a, b, c):
        p = np.array([a, b, c], float)
        n = np.cross(p[1] - p[0], p[2] - p[0])
        size = np.linalg.norm(n)
        if size > 1e-6:
            self.rows.setdefault(look, []).append((np.vstack([p, p[2:]]), n / size, np.zeros((4, 2))))

    def pack(self, name) -> bytes:
        parts = []
        for (material, colour, rough), rows in self.rows.items():
            for i in range(0, len(rows), 16000):
                items = rows[i : i + 16000]
                xyz = np.stack([x[0] for x in items]).reshape(-1, 3).astype("<f4")
                tri = (np.arange(len(items))[:, None] * 4 + [0, 1, 2, 0, 2, 3]).reshape(-1, 3)
                tri = tri[np.linalg.norm(np.cross(xyz[tri[:, 1]] - xyz[tri[:, 0]], xyz[tri[:, 2]] - xyz[tri[:, 0]]), axis=1) > 1e-6]
                parts.append(glb.Part(material, (*colour, 1.0), xyz, np.vstack([np.broadcast_to(x[1], (4, 3)) for x in items]).astype("<f4"),
                                      np.vstack([x[2] for x in items]).astype("<f4"), tri.reshape(-1).astype("<u2"), rough))
        return glb.pack(name, parts)


def inside(b: Mesh, panel, block, at, spot, hole, r):
    """營業中的店面：往內 1.4 m 的空間，裡面有貨架、商品與櫃台。用天黑會發光的三種材質混著擺，不必另外打光。"""
    x0, x1, z0, z1 = hole
    deep, rng = 1.4, np.random.default_rng([int(v * 10000) for v in r])
    glow, warm, cool = (town.look(k, c, 0.5) for k, c in (("LitShop", (0.42, 0.38, 0.30)), ("LitWarm", town.GLASS), ("LitCool", town.GLASS)))
    dull = [town.look("Wall_" + k, town.WALLS[k]) for k in ("brick", "mint", "ochre", "grey", "pink")]
    frame, plain, dark = town.look("Frame", town.FRAME, 0.6), town.look("Concrete", town.WALLS["grey"]), town.look("Dark", town.DARK)
    panel(glow, x0, x1, z0, z1, -deep)
    b.quad(plain, spot(at(x0, 0), z0), spot(at(x1, 0), z0), spot(at(x1, -deep), z0), spot(at(x0, -deep), z0))
    b.quad(glow, spot(at(x0, -deep), z1), spot(at(x1, -deep), z1), spot(at(x1, 0), z1), spot(at(x0, 0), z1))
    b.quad(plain, spot(at(x0, 0), z0), spot(at(x0, -deep), z0), spot(at(x0, -deep), z1), spot(at(x0, 0), z1))
    b.quad(plain, spot(at(x1, -deep), z0), spot(at(x1, 0), z0), spot(at(x1, 0), z1), spot(at(x1, -deep), z1))
    for x in (x0, x1):  # 門框
        block(frame, x - 0.05, x + 0.05, z0, z1 + 0.05, -0.05, 0.05)
    x = x0 + 0.15
    while x + 0.9 < x1:  # 靠牆的貨架，中間偶爾留空
        wide = min(rng.uniform(0.9, 1.6), x1 - 0.1 - x)
        if rng.random() < 0.8:
            for shelf in np.arange(0.25, 1.9, 0.42):
                block(dark, x, x + wide, z0 + shelf - 0.03, z0 + shelf, -deep + 0.05, -deep + 0.42)
                q = x + 0.03
                while q < x + wide - 0.12:
                    w = min(rng.uniform(0.09, 0.3), x + wide - q)
                    if rng.random() < 0.9:
                        roll = rng.random()
                        look = warm if roll < 0.16 else cool if roll < 0.28 else dull[int(rng.integers(len(dull)))]
                        block(look, q, q + w - 0.02, z0 + shelf, z0 + shelf + rng.uniform(0.14, 0.34), -deep + 0.08, -deep + 0.38)
                    q += w
        x += wide + 0.12
    if x1 - x0 > 2.6:  # 櫃台
        a = x0 + 0.3 + rng.random() * (x1 - x0 - 2.0)
        block(dull[int(rng.integers(len(dull)))], a, a + 1.3, z0, z0 + 0.95, -0.75, -0.3)
        block(dark, a + 0.5, a + 0.85, z0 + 0.95, z0 + 1.2, -0.6, -0.45)
    for lamp in np.arange(x0 + 0.6, x1 - 0.3, 1.4):  # 日光燈管
        block(cool, lamp, min(lamp + 0.9, x1 - 0.1), z1 - 0.12, z1 - 0.07, -0.8, -0.7)


def house(b: Mesh, one: dict, low: float, base: float, west: int, south: int, roofs: np.ndarray):
    """一棟房屋。low 為最低的地面，base 為一樓地板。roofs 為房屋範圍，貼著鄰屋的牆不開窗。"""
    p, r = np.array(one["p"]), one["roll"]
    spot = lambda q, z: (q[0] - west, z, south - q[1])
    if one.get("pavilion"):
        import landmarks

        return landmarks.pavilion(b, spot, one["middle"], one["facing"], one["wide"], one["deep"], low, base)
    if "faces" in one:
        import facades

        return facades.draw(b, one, low, base, west, south, roofs)
    walls = "white", "white", "cream", "cream", "grey", "mint", "pink", "ochre", "brick"
    paint = walls[int(r[3] * len(walls))]
    wall, plain = town.look("Wall_" + paint, town.WALLS[paint]), town.look("Concrete", town.WALLS["grey"])
    frame, glass = town.look("Frame", town.FRAME, 0.6), town.look("Glass", town.GLASS, 0.12)
    top = base + one["floors"] * town.FLOOR + (0.8 if one["temple"] else 0)
    flat = not (one["tin"] or one["temple"] or one["open"]) or one["fill"] < 0.8
    rim = top + (0.9 if flat else 0)
    porch = one.get("porch", 2.1)  # 廟的門廊深度，靠路時較淺
    for k, (i, j) in enumerate(zip(p, np.roll(p, -1, axis=0))):
        long = math.dist(i, j)
        if long < 0.05:
            continue
        u = (j - i) / long
        o = np.array([u[1], -u[0]])

        def panel(look, x0, x1, z0, z1, out, uv=None):
            a, c = i + u * x0 + o * out, i + u * x1 + o * out
            b.quad(look, spot(a, z0), spot(c, z0), spot(c, z1), spot(a, z1), uv)

        def block(look, x0, x1, z0, z1, d0, d1):
            """凸出牆面的方塊。"""
            a0, a1, c0, c1 = (i + u * x + o * d for x, d in ((x0, d0), (x0, d1), (x1, d0), (x1, d1)))
            panel(look, x0, x1, z0, z1, d1)
            b.quad(look, spot(a1, z1), spot(c1, z1), spot(c0, z1), spot(a0, z1))
            b.quad(look, spot(a0, z0), spot(c0, z0), spot(c1, z0), spot(a1, z0))
            b.quad(look, spot(a0, z0), spot(a1, z0), spot(a1, z1), spot(a0, z1))
            b.quad(look, spot(c1, z0), spot(c0, z0), spot(c0, z1), spot(c1, z1))

        if one["open"]:
            for x in np.arange(0.2, long, 4.0):
                block(plain, x - 0.15, x + 0.15, low - 0.5, top, -0.3, 0)
            continue
        middle = i + u * long / 2 + o * 0.9
        c, n = (int(np.clip(round(q), 0, SIZE)) for q in (middle[0] - west, middle[1] - south))
        ahead, blind = k == one["front"], long < 2.2 or roofs[n, c]
        hole = None
        if ahead and not blind and one["shop"] and not one["temple"] and long > 3.2 and min(one["wide"], one["deep"]) > 4 and r[2] * 7 % 1 < 0.7:
            hole = 0.5, max(long * (0.45 + 0.4 * r[4]), 2.4), base + 0.05, base + 2.5
            for x0, x1, z0, z1 in ((0, hole[0], low - 0.5, rim), (hole[1], long, low - 0.5, rim), (hole[0], hole[1], low - 0.5, hole[2]), (hole[0], hole[1], hole[3], rim)):
                panel(wall, x0, x1, z0, z1, 0)
        else:
            panel(wall, 0, long, low - 0.5, rim, 0)
        if blind:
            continue
        for f in range(one["floors"]):
            z = base + f * town.FLOOR
            if ahead and f == 0:
                if one["temple"]:
                    for x in np.linspace(0.6, long - 0.6, max(2, int(long / 3))) if porch > 0.8 else ():
                        block(town.look("Pillar", (0.36, 0.05, 0.03), 0.5), x - 0.2, x + 0.2, low - 0.3, top - 0.1, porch - 0.2, porch + 0.2)
                    shrine(b, one, i, o, long, z, top, spot, porch)
                elif one["shop"] and long > 3.2:
                    panel(town.look("Shutter", town.TIN["silver"], 0.5), hole[1] + 0.12 if hole else 0.3, long - 0.3, z + 0.02, z + 2.7, 0.03)
                    if hole:
                        inside(b, panel, block, lambda x, d: i + u * x + o * d, spot, hole, r)
                    board = min(long - 0.6, 4.6)
                    block(frame, long / 2 - board / 2, long / 2 + board / 2, z + 2.75, z + 3.75, 0, 0.16)
                    panel(town.look("Sign", (1, 1, 1), 0.5), long / 2 - board / 2, long / 2 + board / 2, z + 2.75, z + 3.75, 0.18, town.sign(int(r[5] * 16), 1))
                else:
                    panel(town.look("Door", (0.20, 0.10, 0.05), 0.5), 0.5, 1.5, z + 0.02, z + 2.15, 0.03)
                    if long > 4.5:
                        panel(town.look("Shutter", town.TIN["silver"], 0.5), 2.0, min(long - 0.4, 5.2), z + 0.02, z + 2.5, 0.03)
                    block(plain, 0.3, min(long - 0.2, 5.4), z + 2.6, z + 2.7, 0, 0.9)
                continue
            if one["temple"]:
                continue
            count = max(1, int(long / 3.4))
            for w in range(count):
                x = (w + 0.5) * long / count
                half = 0.75 if (w + f) % 3 else 0.55
                panel(frame, x - half - 0.08, x + half + 0.08, z + 0.92, z + 2.33, 0.02)
                panel(glass, x - half, x - 0.03, z + 1.0, z + 2.25, 0.04)
                panel(glass, x + 0.03, x + half, z + 1.0, z + 2.25, 0.04)
                if ahead or w == 0:
                    block(plain, x - half - 0.2, x + half + 0.2, z + 2.45, z + 2.53, 0, 0.45)
                if (w * 7 + f * 3 + int(r[6] * 10)) % 4 == 0:
                    block(town.look("Machine", (0.58, 0.58, 0.55), 0.6), x + half + 0.15, x + half + 0.85, z + 0.9, z + 1.45, 0.05, 0.38)
            if ahead and f and r[7] < 0.55 and long > 3:
                block(wall, 0.15, long - 0.15, z - 0.12, z, 0, 1.1)
                block(wall, 0.15, long - 0.15, z, z + 0.95, 1.0, 1.1)
    for i, j, m in triangles(p):
        b.tri(plain, spot(p[i], top), spot(p[j], top), spot(p[m], top))
    middle, v = np.array(one["middle"]), np.array(one["facing"])
    u, x, y = np.array([v[1], -v[0]]), one["wide"] / 2, one["deep"] / 2
    if x < y:
        u, v, x, y = v, -u, y, x  # u 沿長邊
    if one["temple"]:  # 廟的屋脊與正面平行
        side = p[(one["front"] + 1) % len(p)] - p[one["front"]]
        if abs(side @ u) < 0.7 * np.hypot(*side):
            u, v, x, y = v, -u, y, x
    hand = u[0] * v[1] - u[1] * v[0]
    put = lambda a, c, z: spot(middle + u * a + v * c, z)
    if flat:
        if one["floors"] > 1 and x * y > 12 and one["fill"] > 0.75:
            a0, a1, c0, c1 = -x + 0.4, -x + min(3.2, x), -y + 0.4, y - 0.4
            q = [(a0, c0), (a1, c0), (a1, c1), (a0, c1)]
            q = q if hand > 0 else q[::-1]
            for g, h in zip(q, q[1:] + q[:1]):
                b.quad(wall, put(*g, top), put(*h, top), put(*h, top + 2.6), put(*g, top + 2.6))
            b.quad(plain, *(put(*g, top + 2.6) for g in q))
            e, _, n = put(x * 0.45, 0, 0)
            b.drum(town.look("Tank", (0.55, 0.57, 0.58), 0.25), e, n, top + 0.4, top + 2.1, 0.62, 0.6, 8)
        return
    if one["open"]:
        shade, eave, ridge, spread = ("blue", town.TIN["blue"]), top, top + min(1.0, y * 0.3), 0.3
    elif one["temple"]:
        shade, eave, ridge, spread = ("tile", (0.42, 0.13, 0.025)), top - 0.1, top + max(1.6, y * 0.55), porch + 0.1
    else:
        key = ("blue", "green", "red", "silver")[int(r[4] * 4)]
        lift = 2.2 if one["floors"] > 1 else 0.0
        shade, eave, ridge, spread = (key, town.TIN[key]), top + lift, top + lift + min(1.6, 0.25 * y), 0.35
        if lift:
            q = [(-x, -y), (x, -y), (x, y), (-x, y)]
            q = q if hand > 0 else q[::-1]
            for g, h in zip(q, q[1:] + q[:1]):
                b.quad(town.look("Tin_" + key, town.TIN[key], 0.55), put(*g, top), put(*h, top), put(*h, eave), put(*g, eave))
    tin = town.look("Tin_" + shade[0], shade[1], 0.55)
    long, half = x + spread * 0.6, y + spread
    if one["temple"] and y > 3.5:  # 正殿較高的第二層屋頂
        crown(b, put, hand, tin, x * 0.55, y * 0.5, eave, ridge + 0.7)
    for s in (-1, 1):
        q = [put(-long, s * half, eave), put(long, s * half, eave), put(long, 0, ridge), put(-long, 0, ridge)]
        n = np.cross(np.subtract(q[1], q[0]), np.subtract(q[3], q[0]))
        slope = math.hypot(half, ridge - eave)
        uv = [(0, slope), (2 * long, slope), (2 * long, 0), (0, 0)]
        b.quad(tin, *(q if n[1] > 0 else q[::-1]), uv if n[1] > 0 else uv[::-1])
        end = [put(s * x, -y, eave), put(s * x, y, eave), put(s * x, 0, ridge)]
        b.tri(wall if one["temple"] else tin, *end)
    if one["temple"]:  # 兩端翹起的屋脊
        green = town.look("Ridge", (0.05, 0.20, 0.13), 0.4)
        steps = np.linspace(-long - 0.4, long + 0.4, 13)
        rise = lambda g: ridge + 1.5 * abs(g / long) ** 4
        for g, h in zip(steps, steps[1:]):
            for s in (-1, 1):
                q = [put(g, s * 0.15, rise(g) - 0.3), put(h, s * 0.15, rise(h) - 0.3), put(h, s * 0.15, rise(h) + 0.5), put(g, s * 0.15, rise(g) + 0.5)]
                b.quad(green, *(q if s * hand < 0 else q[::-1]))
            b.quad(green, put(g, -0.15, rise(g) + 0.5), put(h, -0.15, rise(h) + 0.5), put(h, 0.15, rise(h) + 0.5), put(g, 0.15, rise(g) + 0.5))


def crown(b: Mesh, put, hand: float, tin, x: float, y: float, low: float, eave: float):
    """廟頂中央高起的一層：矮牆、兩斜屋面、翹脊與三顆寶珠。"""
    red, gold, green = town.look("Pillar", (0.36, 0.05, 0.03), 0.5), town.look("Gold", (0.62, 0.36, 0.05), 0.35), town.look("Ridge", (0.05, 0.20, 0.13), 0.4)
    q = [(-x, -y), (x, -y), (x, y), (-x, y)]
    q = q if hand > 0 else q[::-1]
    for g, h in zip(q, q[1:] + q[:1]):
        b.quad(red, put(*g, low), put(*h, low), put(*h, eave), put(*g, eave))
    long, half, ridge = x + 0.9, y + 1.0, eave + max(1.1, y * 0.5)
    for s in (-1, 1):
        q = [put(-long, s * half, eave - 0.1), put(long, s * half, eave - 0.1), put(long, 0, ridge), put(-long, 0, ridge)]
        n = np.cross(np.subtract(q[1], q[0]), np.subtract(q[3], q[0]))
        slope = math.hypot(half, ridge - eave)
        uv = [(0, slope), (2 * long, slope), (2 * long, 0), (0, 0)]
        b.quad(tin, *(q if n[1] > 0 else q[::-1]), uv if n[1] > 0 else uv[::-1])
        end = [put(s * x, -y, eave), put(s * x, y, eave), put(s * x, 0, ridge)]
        b.tri(red, *(end if s * hand > 0 else end[::-1]))
    steps = np.linspace(-long - 0.3, long + 0.3, 13)
    rise = lambda g: ridge + 1.1 * abs(g / long) ** 4
    for g, h in zip(steps, steps[1:]):
        for s in (-1, 1):
            q = [put(g, s * 0.13, rise(g) - 0.25), put(h, s * 0.13, rise(h) - 0.25), put(h, s * 0.13, rise(h) + 0.4), put(g, s * 0.13, rise(g) + 0.4)]
            b.quad(green, *(q if s * hand < 0 else q[::-1]))
        q = [put(g, -0.13, rise(g) + 0.4), put(h, -0.13, rise(h) + 0.4), put(h, 0.13, rise(h) + 0.4), put(g, 0.13, rise(g) + 0.4)]
        b.quad(gold, *(q if hand > 0 else q[::-1]))
    for g, size in ((0, 0.34), (-x * 0.45, 0.2), (x * 0.45, 0.2)):
        e, z, n = put(g, 0, ridge + 0.4)
        b.drum(gold, e, n, z - 0.05, z + size, size * 0.6, size, 8)
        b.drum(gold, e, n, z + size, z + 3 * size, size, 0.03, 8)


def shrine(b: Mesh, one: dict, i: np.ndarray, o: np.ndarray, long: float, z: float, top: float, spot, porch: float):
    """廟的正面：發亮的殿門、紅漆門扇、簷下燈籠與匾額。"""
    import landmarks

    s = landmarks.Stand(b, spot, i, o, z)
    red, gold, warm = town.look("Plate", landmarks.RED, 0.5), town.look("Gold", landmarks.GOLD, 0.35), town.look("LitWarm", town.GLASS, 0.12)
    half = min(long * 0.3, 3.2)
    s.panel(town.look("LitShop", (0.42, 0.38, 0.30), 0.5), long / 2 - half * 0.55, long / 2 + half * 0.55, 0.1, 2.75, 0.03)
    for side in (-1, 1):
        a, c = sorted((long / 2 + side * half * 0.55, long / 2 + side * half * 1.45))
        a, c = max(a, 0.15), min(c, long - 0.15)
        if c - a > 0.4:
            s.block(red, a, c, 0.1, 2.8, 0, 0.07)
            for y in (0.7, 1.5, 2.3):
                s.panel(gold, a + 0.12, c - 0.12, y - 0.03, y + 0.03, 0.08)
    s.block(gold, long / 2 - half * 1.45, long / 2 + half * 1.45, 2.8, 2.9, 0, 0.12) if long > half * 3 else None
    if "plate" in one:
        wide = min(long * 0.7, max(1.8, 0.75 * one["plate"]["wide"] + 0.4))
        landmarks.plate(s, one["plate"], long / 2, 3.45, wide, 0.85, 0.1)
    count = max(2, 2 * int(long / 5))
    for x in (np.arange(count) + 0.5) * long / count:
        e, y, n = s.at(x, top - z - 0.55, max(0.35, porch - 0.6))
        b.drum(gold, e, n, y - 0.06, y + 0.35, 0.09, 0.09, 8)
        b.drum(red, e, n, y - 0.3, y - 0.05, 0.27, 0.16, 10)
        b.drum(warm, e, n, y - 0.5, y - 0.3, 0.28, 0.28, 10)
        b.drum(red, e, n, y - 0.75, y - 0.5, 0.15, 0.27, 10)


def houses(name: str, near: list, h: np.ndarray, west: int, south: int, roofs: np.ndarray, marks: list = ()) -> bytes | None:
    """一格的房屋與地標。h 以 [北, 東] 排列。"""
    b, done = Mesh(), 0
    for one in near:
        e, n = one["middle"]
        if not (west <= e < west + SIZE and south <= n < south + SIZE):
            continue
        p = np.array(one["p"]) - [west, south]
        z = map_coordinates(h, np.clip(p, 0, SIZE).T[::-1], order=1)
        if z.max() < 0.3:
            continue
        house(b, one, float(z.min()), float(np.percentile(z, 70)) + 0.12, west, south, roofs)
        done += 1
    ground = lambda xy: map_coordinates(h, np.clip(np.asarray(xy) - [west, south], 0, SIZE).T[::-1], order=1)
    for mark in marks:
        if west <= mark["at"][0] < west + SIZE and south <= mark["at"][1] < south + SIZE:
            import clutter
            import landmarks
            import stalls

            {"stall": stalls, "clutter": clutter}.get(mark["kind"], landmarks).draw(b, mark, ground, lambda q, z: (q[0] - west, z, south - q[1]))
            done += 1
    return town.lit(b.pack(name)) if done else None


def boat(name: str, long: float, trim: tuple) -> bytes:
    """漁船。船頭朝北，原點在水線。"""
    b, half = Mesh(), long * 0.14
    white, band, dark = town.look("Hull", (0.62, 0.64, 0.64), 0.35), town.look("Trim_" + name, trim, 0.4), town.look("Glass", town.GLASS, 0.12)
    at_z = np.linspace(-long / 2, long / 2, 9)
    wide = half * np.array([0.05, 0.5, 0.8, 0.95, 1, 1, 1, 0.97, 0.9])
    deck = 0.9 + 0.9 * np.linspace(1, 0, 9) ** 2
    for s in (-1, 1):
        for i in range(8):
            for look, z0, z1, k0, k1 in ((band, -0.4, 0.35, 0.75, 0.9), (white, 0.35, 1, 0.9, 1.0)):
                y0 = lambda j: z0 if z0 < 1 else deck[j]
                y1 = lambda j: deck[j] if z1 == 1 else z1
                q = [(s * wide[i] * k0, y0(i), at_z[i]), (s * wide[i + 1] * k0, y0(i + 1), at_z[i + 1]), (s * wide[i + 1] * k1, y1(i + 1), at_z[i + 1]), (s * wide[i] * k1, y1(i), at_z[i])]
                b.quad(look, *(q if s < 0 else q[::-1]))
    for i in range(8):
        b.quad(white, (-wide[i], deck[i] - 0.15, at_z[i]), (-wide[i + 1], deck[i + 1] - 0.15, at_z[i + 1]), (wide[i + 1], deck[i + 1] - 0.15, at_z[i + 1]), (wide[i], deck[i] - 0.15, at_z[i]))
    b.quad(white, (-wide[8], -0.4, long / 2), (wide[8], -0.4, long / 2), (wide[8], deck[8], long / 2), (-wide[8], deck[8], long / 2))
    c0, c1 = -long * 0.08, long * 0.25
    b.box(white, (-half * 0.6, 0.8, c0), (half * 0.6, 3.0, c1), "b")
    b.box(dark, (-half * 0.61, 1.9, c0 - 0.02), (half * 0.61, 2.6, c1 * 0.8), "tb")
    b.box(band, (-half * 0.7, 3.0, c0 - 0.4), (half * 0.7, 3.12, c1 + 0.3))
    b.drum(town.look("Steel", town.STEEL, 0.4), 0, c1 * 0.5, 3.1, 5.4, 0.05, 0.03, 6)
    return b.pack(name)


def models() -> dict[str, bytes]:
    import landmarks

    return {name: landmarks.flood(name) for name in ("flood_up", "flood_down")} | {
        "boat_a": boat("boat_a", 11, (0.03, 0.13, 0.32)), "boat_b": boat("boat_b", 8, (0.04, 0.24, 0.18)), "boat_c": boat("boat_c", 16, (0.35, 0.05, 0.04)),
    }


def make(osm: Path, folder: Path, cover: Path, out: Path):
    if out.exists():
        raise ValueError(f"{out} 已存在")
    source = Source(osm)
    ids, xy = chain([(x["nodes"], p) for x, p in source.ways(lambda t: t.get("ref") == "屏202" and "highway" in t)])
    link, place = network(source)
    for via in COASTAL.values():
        ids, xy = detour(ids, xy, via, link, place)
        if len(ids) != len(set(ids)):
            raise ValueError(f"路線重複經過同一點：{via[0]} 到 {via[-1]}")
    line = smooth_ring(xy, 2.0)
    _, coast = chain([(x["nodes"], p) for x, p in source.ways(lambda t: t.get("natural") == "coastline")])
    rings = lambda test: [polygon(p) for x, p in source.ways(test) if len(p) > 3 and x["nodes"][0] == x["nodes"][-1]]
    dock = mask([polygon(p) for p in basins(source)])
    land = mask([polygon(coast)]) & ~dock
    dem = relief(folder)
    inner, outer = distance_transform_edt(land), distance_transform_edt(~land)
    harbour = distance_transform_edt(~dock) if dock.any() else np.full((M, M), 1e6)
    sand = mask(rings(lambda t: t.get("natural") == "beach")) & land
    flat = mask(rings(lambda t: t.get("natural") == "shingle")) & land & ~sand  # 肚仔坪與杉福潮間帶，是礁岩平台
    lane = np.ones((M, M), bool)
    c, r = np.rint(line - [WEST, SOUTH]).astype(int).T
    lane[r, c] = False
    block = (harbour < 30) | (distance_transform_edt(lane) < 20) | (distance_transform_edt(~mask([polygon(p) for _, p in source.ways(lambda t: "building" in t)])) < 8)
    flat |= seaward(sand | flat, land, dem, block)
    beach = distance_transform_edt(~(sand | flat))
    quay = land & (harbour < 45) & (dem < 6) & ~sand & ~flat
    if quay.any():  # 補上碼頭中間的洞，那些是 DTM 掃到船或建物的凸起
        quay |= (distance_transform_edt(distance_transform_edt(~quay) <= 8) > 8) & land & ~sand & ~flat

    # 海岸：沙灘緩、礁岩平台約 10 m 寬後才變陡，碼頭保持直立
    cap = np.where(beach < 6, 0.12 + 0.09 * inner, 0.35 + 0.05 * inner + 1.4 * np.maximum(inner - 10, 0))
    h = np.where(quay, np.maximum(dem, QUAY), np.minimum(np.maximum(dem, 0.8 + 0.02 * np.minimum(inner, 60)), cap))
    rng = np.random.default_rng(202)
    lump = sum(k * gaussian_filter(rng.standard_normal((M, M)).astype("<f4"), s) * s for s, k in ((1.2, 0.35), (3.5, 0.45)))
    reef = land & ~quay & (beach > 8) & (inner < 26) & (h < 6)
    fade = np.clip(np.minimum(inner / 3, (26 - inner) / 8), 0, 1)
    h = np.where(reef, np.maximum(h + fade * (0.25 + 1.6 * lump), 0.12), h)

    if flat.any():
        shelf = platform(dem, flat, distance_transform_edt(flat), np.random.default_rng(966))  # 自己的亂數，其他東西的位置不變
        gap = distance_transform_edt(~flat)
        rise = np.clip(gap / 10, 0, 1)
        h = np.where(sand & (gap < 60), 0.45 * (1 - rise) + np.minimum(np.maximum(dem, 0.6 + 0.02 * np.minimum(gap, 60)), h) * rise, h)  # 平台內側的沙灘由平台高度漸升
        h = np.where(flat, shelf, h)

    # 路面高程沿路平滑，兩側以 1:1.4 的邊坡接回原地形
    level = gaussian_filter1d(np.maximum(at(np.where(land, dem, 0), line), 2.4), RELIEF / 2, mode="wrap")
    level = gaussian_filter1d(np.maximum(level, 2.6), RELIEF / 4, mode="wrap")
    grade = np.abs(np.roll(level, -1) - level) / np.hypot(*(np.roll(line, -1, axis=0) - line).T)
    n, e = np.mgrid[:M, :M].astype("<f4")
    near = np.zeros((M, M), bool)
    c, r = np.rint(line - [WEST, SOUTH]).astype(int).T
    near[r, c] = True
    near = distance_transform_edt(~near) < 45
    spots = np.column_stack([e[near] + WEST, n[near] + SOUTH])
    fine = np.column_stack([line, level])
    fine = np.vstack([fine + (np.roll(fine, -1, axis=0) - fine) * t for t in (0, 0.25, 0.5, 0.75)])
    away, k = cKDTree(fine[:, :2]).query(spots, workers=4)
    wet = int((~land[near] & (away < 5)).sum())
    h[near] = bank(h[near], land[near], away, fine[k, 2])
    h[near] = wharf(h[near], quay[near], harbour[near], away, fine[k, 2])
    h[~near] = wharf(h[~near], quay[~near], harbour[~near], 99.0, 0.0)
    h[near] = np.where(dock[near] & (away >= 5.0), 0, h[near])  # 有岸壁擋著，路肩的土坡不伸進港口水面
    dry = land.copy()
    dry[near] |= h[near] > 0.05
    h = np.where(dry & ~(flat & (h <= 0)), np.maximum(h, 0.05), 0).astype("<f4")

    wide = lookouts(source, line)
    view = outlook(h, land, line, level, wide)

    streets = lambda t: t.get("highway") in STREETS
    strip = np.zeros((M, M), bool)
    for x, p in source.ways(streets):
        long = np.vstack([np.linspace(a, b, max(2, int(2 * math.dist(a, b)))) for a, b in zip(p, p[1:])]) - [WEST, SOUTH]
        c, r = np.rint(long).astype(int).T
        ok = (c >= 0) & (r >= 0) & (c < M) & (r < M)
        strip[r[ok], c[ok]] = True
    front = distance_transform_edt(~strip)
    street = (np.clip(2.6 - front, 0, 1) * land).astype("<f4")

    count = np.zeros((M, M), "<f4")
    shapes = [p for x, p in source.ways(lambda t: "building" in t)]
    for p in shapes:
        a, b = np.rint(p.mean(axis=0) - [WEST, SOUTH]).astype(int)
        if 0 <= a < M and 0 <= b < M:
            count[b, a] += 1
    busy = np.clip(uniform_filter(count, 121) * 121**2 / 45, 0, 1)
    homes, dropped, cuts = buildings(source, line, front, busy)
    roof = mask([polygon(np.array(x["p"])) for x in homes])

    # 地表分類：房屋周圍為建成地，其餘依衛星分類；衛星把島上零星房屋附近都算成市區，改成樹林與草地
    import rasterio

    cells = WIDE * landcover.SIDE
    j, i = np.meshgrid(np.arange(cells), np.arange(cells))  # i 北、j 東
    x, y = transform("EPSG:3826", "EPSG:32651", (WEST + 10 * j.ravel() + 5).tolist(), (SOUTH + 10 * i.ravel() + 5).tolist())
    with rasterio.open(cover) as f:
        a, b = (np.asarray(v) for v in rasterio.transform.rowcol(f.transform, x, y))
        part = f.read(1, window=((a.min(), a.max() + 1), (b.min(), b.max() + 1)))
    kind = part[a - a.min(), b - b.min()].reshape(cells, cells).copy()
    pick = np.ix_(np.arange(cells) * 10 + 5, np.arange(cells) * 10 + 5)
    ground, around = land[pick], distance_transform_edt(~roof)[pick]
    built = ground & ((around < 14) | quay[pick])
    wild = gaussian_filter(rng.standard_normal((cells, cells)), 4)
    kind = np.where(~ground, landcover.WATER, np.where(built, landcover.BUILT, np.where((kind == landcover.WOOD) | (wild > -0.03), landcover.WOOD, landcover.OPEN)))
    for test, value in ((lambda t: t.get("natural") == "wood" or t.get("landuse") == "forest", landcover.WOOD), (lambda t: t.get("landuse") in ("grass", "cemetery", "orchard"), landcover.OPEN)):
        kind = np.where(mask(rings(test))[pick] & ground & ~built, value, kind)
    share = uniform_filter((kind == landcover.BUILT).astype(float), 13) / np.maximum(uniform_filter(ground.astype(float), 13), 0.3)

    # 礁岩與漁船
    objects = {}
    add = lambda name, xy, z, yaw, scale: objects.setdefault(name, []).append([round(float(v), 3) for v in (*xy, z, yaw, scale)])
    rim = np.argwhere(((inner > 0) & (inner < 16) | (outer > 0) & (outer < 14)) & (beach > 14) & (harbour > 90))
    route = cKDTree(line)
    for r, c in rim[rng.choice(len(rim), len(rim) // 95, replace=False)]:
        xy = np.array([c + WEST, r + SOUTH], float)
        if route.query(xy)[0] > 11:
            add(("reef_a", "reef_b", "reef_b", "reef_c")[rng.integers(4)], xy, h[r, c] - 0.25, rng.uniform(0, 360), rng.uniform(0.5, 1.5))
    water = distance_transform_edt(dock & ~dry)  # 路肩邊坡的坡腳不停船
    gn, ge = np.gradient(gaussian_filter(water, 2))
    berth, used = np.argwhere((water > 3.2) & (water < 4.2)), np.empty((0, 2))
    for r, c in berth[rng.permutation(len(berth))]:
        if len(used) and np.hypot(*(used - [c, r]).T).min() < 13:
            continue
        used = np.vstack([used, [c, r]])
        if rng.uniform() < 0.75:
            add(("boat_a", "boat_a", "boat_b", "boat_c")[rng.integers(4)], (c + WEST, r + SOUTH), 0, (math.degrees(math.atan2(ge[r, c], gn[r, c])) + 90) % 360, 1.0)
    for x, p in source.ways(lambda t: t.get("name") == "花瓶岩"):
        add("vase_rock", p[:-1].mean(axis=0), 0.2, 40, 1.0)

    # 起點取白沙港附近的直線路段，接縫不落在彎上
    port = next(p.mean(axis=0) for x, p in source.ways(lambda t: t.get("leisure") == "marina" and "白沙" in t.get("name", "")))
    ahead = np.roll(line, -10, axis=0) - line
    back = line - np.roll(line, 10, axis=0)
    bend = np.abs(np.arctan2(back[:, 0] * ahead[:, 1] - back[:, 1] * ahead[:, 0], (ahead * back).sum(axis=1)))
    start = int((np.hypot(*(line - port).T) + 5000 * (bend > 0.01)).argmin())
    path = np.roll(np.column_stack([line, level]), -start, axis=0).round(4)

    solid = lambda xy: at(h, xy)
    piers = walls([(p, True) for p in basins(source)] + [(coast, False)], solid, lambda xy: at(quay.astype("f4"), xy, 0) > 0.5, fine[:, :2])
    lined = np.zeros((M, M), bool)
    for x in piers:
        a, b = (np.array(v) - [WEST, SOUTH] for v in x["ends"])
        c, r = np.rint(a + (b - a) * np.linspace(0, 1, 10)[:, None]).astype(int).T
        lined[r, c] = True

    out.mkdir(parents=True)
    extra = {"street": street, "sand": sand, "quay": quay, "reef": reef, "roof": roof, "view": view, "flat": flat, "deep": seabed(h <= 0.03, lined) / DEEP}
    tiles = np.array([(WEST // SIZE + a, SOUTH // SIZE + b) for a in range(WIDE) for b in range(WIDE)])
    for a, b in tiles:
        c, r = (a * SIZE - WEST), (b * SIZE - SOUTH)
        cut = np.s_[r : r + SIZE + 1, c : c + SIZE + 1]
        here = out / f"tw121_{a}_{b}"
        here.mkdir()
        package.write_terrain(here / "terrain.tif", h[cut], int(a) * SIZE, int(b + 1) * SIZE)
        np.savez_compressed(here / "extra.npz", **{k: np.rint(np.asarray(extra[k][cut], float) * 255).astype(np.uint8) for k in LAYERS})
    cut = lambda g: np.stack([g.T[(a * SIZE - WEST) // 10 : (a * SIZE - WEST) // 10 + 100, (b * SIZE - SOUTH) // 10 : (b * SIZE - SOUTH) // 10 + 100] for a, b in tiles])
    np.savez_compressed(out / "land.npz", tiles=tiles, kind=cut(kind.astype(np.uint8)), built=cut(np.rint(np.clip(share, 0, 1) * 255).astype(np.uint8)))
    report = {"loop_m": round(float(np.hypot(*(np.roll(line, -1, axis=0) - line).T).sum()), 1), "steepest": round(float(grade.max()), 4), "height_m": [round(float(level.min()), 2), round(float(level.max()), 2)],
              "land_km2": round(float(land.sum()) / 1e6, 3), "road_over_water_m2": wet, "sea_view_m": round(float(np.hypot(*(np.roll(line, -1, axis=0) - line).T)[wide].sum())), "houses": len(homes), "houses_trimmed": cuts, "houses_removed": dropped, "objects": {k: len(v) for k, v in objects.items()}}
    package.write_json(out / "island.json", {
        "source": {"osm": package.digest(osm), "landcover": package.digest(cover), "dtm": {x.name: package.digest(x) for x in sorted(folder.glob("9417*dem.grd"))}},
        "credit": "© OpenStreetMap contributors (ODbL)；內政部 20 公尺網格數值地形模型；Esri / Impact Observatory 10 m Land Cover 2025 (CC BY 4.0)",
        "report": report, "path": path.tolist(), "houses": homes, "objects": objects, "marks": piers})
    print(json.dumps(report, ensure_ascii=False, indent=1))


def read(folder: Path) -> tuple[dict, list, dict]:
    """各格資料夾、順與逆時針兩條路線，以及 island.json 的內容。格式同 export.read_ways。"""
    data = json.loads((folder / "island.json").read_text("utf-8"))
    line = np.array(data["path"])
    line, ids = np.vstack([line, line[:1]]), np.append(np.arange(len(line)), 0)
    bore = np.zeros(len(line) - 1, bool)
    folders = {x.name: x for x in sorted(folder.glob("tw121_*"))}
    return folders, [(ids[::-1], line[::-1].copy(), bore), (ids, line, bore)], data


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--osm", type=Path, required=True)
    a.add_argument("--dtm", type=Path, required=True)
    a.add_argument("--cover", type=Path, required=True, help="Esri 51Q 地表分類")
    a.add_argument("out", type=Path)
    x = a.parse_args()
    make(x.osm, x.dtm, x.cover, x.out)
