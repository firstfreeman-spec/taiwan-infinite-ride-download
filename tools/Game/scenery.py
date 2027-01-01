"""依 10 m 地表分類、地形與離路距離擺放街屋、農舍、電桿、路燈、護欄，並把農地分成一塊塊田。

市區、農地、樹林、水面的範圍取自 landcover.py；房屋樣式、田界與作物是依規則推估，不是現場的真實配置。同一處每次算出來都相同，相鄰兩格也一致。
"""

import math

import numpy as np
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

import landcover
import town
from tir_gis import glb

SIZE, N, HALF = 1000, 1009, 3.5  # 一格邊長、分布圖點數、路面半寬
SHOP_FRONT = 7.6  # 街屋正面離本向中線
BLOCK, ALLEY = 88.0, 8.0  # 每隔多遠留一條巷子、巷寬
ROWS = (0.0, 31.0, 62.0, 93.0)  # 各排街屋離第一排的距離
PLOT_S, PLOT_D, RIDGE = 27.0, 46.0, 0.9  # 田塊沿路長、離路深、田埂寬
TRACK = 210.0  # 每隔多遠一條農路

# 名稱：寬、深、原點到正面、正面在方位角 0 時的方向
KINDS = {name: (v[0], v[1], 0.0, 0) for name, v in town.SHOPS.items()} | {
    "townhouse_a": (4.6, 13.0, 7.2, 0), "townhouse_b": (8.6, 12.0, 6.3, 0), "metal_a": (10.4, 15.0, 7.7, 0), "metal_b": (7.4, 6.2, 2.9, 0),
    "apartment": (19.0, 23.0, 11.5, 180), "cornershop": (12.0, 14.0, 7.0, 180), "shophouse": (12.0, 15.0, 7.5, 180),
}
STREET = list(town.SHOPS) * 2 + ["townhouse_a", "townhouse_a", "shophouse", "cornershop", "townhouse_b"]
BEHIND = ["townhouse_a", "townhouse_a", "townhouse_b", "shop_c", "shop_g", "shop_e", "shop_j", "apartment", "metal_a"]
FARM = ["townhouse_b", "townhouse_b", "metal_a", "metal_b", "townhouse_a", "metal_a"]


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def noise(*k) -> np.ndarray:
    """由整數得到 0 到 1 的固定亂數。"""
    h = np.full(np.broadcast(*k, [0]).shape, 1469598103, np.uint64)
    for v in k:
        h = (h ^ (np.asarray(v).astype(np.int64).astype(np.uint64) + np.uint64(0x9E3779B97F4A7C15))) * np.uint64(0xBF58476D1CE4E5B9)
        h ^= h >> np.uint64(29)
    out = (h >> np.uint64(12)).astype(float) / 2.0**52
    return out if np.broadcast(*k).ndim else out[0]


class Guide:
    """整段路線的參考資料：兩向的點位、右側方向、里程、是否在橋上或隧道內。"""

    def __init__(self, ways: list, folders: dict, land: landcover.Land):
        self.land = land
        deck = []
        for tile, folder in folders.items():
            if (folder / "bridge.glb").exists():
                west, south = (int(v) * SIZE for v in tile.split("_")[1:])
                deck += [np.column_stack([p.positions[:, 0] + west, south - p.positions[:, 2]]) for p in glb.read((folder / "bridge.glb").read_bytes())]
        deck = cKDTree(np.vstack(deck)[::3]) if deck else None
        self.ways = []
        for _, line, bore in ways:
            s = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(line[:, :2], axis=0).T))])
            at = np.arange(0, s[-1], 2.0)
            p = np.stack([np.interp(at, s, line[:, k]) for k in range(3)], axis=1)
            d = np.gradient(p[:, :2], axis=0)
            d /= np.hypot(*d.T)[:, None]
            up = deck.query(p[:, :2])[0] < 5.0 if deck else np.zeros(len(p), bool)
            hidden = np.interp(at, s[: len(bore)], np.asarray(bore, float)) > 0.01
            self.ways.append({"p": p, "right": np.column_stack([d[:, 1], -d[:, 0]]), "s": at, "bridge": up, "tunnel": hidden})
        self.points = np.vstack([w["p"] for w in self.ways])
        self.right = np.vstack([w["right"] for w in self.ways])
        self.along = np.concatenate([w["s"] for w in self.ways])
        self.lane = np.concatenate([np.full(len(w["s"]), k) for k, w in enumerate(self.ways)])
        self.bridge = np.concatenate([w["bridge"] for w in self.ways])
        self.tree = cKDTree(self.points[:, :2])

    def town(self, xy: np.ndarray) -> np.ndarray:
        """1 為連續街屋，0 為鄉間。"""
        return smooth(self.land.share(xy), 0.55, 0.9)


def homes(guide: Guide) -> list[dict]:
    """所有房屋。z 留到各格依地形決定。"""
    taken, out = {}, []  # 每公里一張 1 m 的佔用圖

    def cells(middle, facing, wide, deep, spare):
        u, v = np.meshgrid(np.arange(-wide / 2 - spare, wide / 2 + spare + 0.99, 1.0), np.arange(-deep / 2, deep / 2 + 0.99, 1.0))
        side = np.array([facing[1], -facing[0]])
        return middle + u.reshape(-1, 1) * side + v.reshape(-1, 1) * facing

    def split(spots):
        at = np.floor(spots).astype(int)
        tile = at // SIZE
        for k in {tuple(v) for v in (tile[[0, -1]] if (tile == tile[0]).all() else tile)}:
            i, j = (at[(tile == k).all(axis=1)] - np.array(k) * SIZE).T
            yield k, i, j

    def put(kind, front, facing, spare, clear):
        wide, deep, reach, turn = KINDS[kind]
        middle = front - facing * deep / 2
        if guide.land.kinds(middle) != landcover.BUILT:
            return False
        spots = cells(middle, facing, wide, deep, spare)
        if guide.tree.query(spots)[0].min() < HALF + clear:
            return False
        if any(taken[k][i, j].any() for k, i, j in split(spots) if k in taken):
            return False
        for k, i, j in split(cells(middle, facing, wide - 1.0, deep, 0)):
            taken.setdefault(k, np.zeros((SIZE, SIZE), bool))[i, j] = True
        e, n = front - facing * reach
        out.append({"kind": kind, "e": e, "n": n, "yaw": (math.degrees(math.atan2(facing[0], facing[1])) + turn) % 360, "middle": middle, "facing": facing, "wide": wide, "deep": deep})
        return True

    for w, way in enumerate(guide.ways):
        p, right, s, off = way["p"], way["right"], way["s"], way["bridge"] | way["tunnel"]
        blocked = np.convolve(off, np.ones(21), "same") > 0  # 橋頭前後 20 m 不擺
        def at(x):  # 點位等距 2 m，直接取用；np.interp 每次都會複製整圈
            k = min(int(x / 2), len(s) - 2)
            return p[k, :2] + (p[k + 1, :2] - p[k, :2]) * (x / 2 - k)

        turn = lambda x: right[min(int(x / 2), len(s) - 1)]
        share, town_at = guide.land.share(p[:, :2]), guide.town(p[:, :2])
        for row, back in enumerate(ROWS):
            x, k = 60.0, 0
            while x < s[-1] - 60:
                k += 1
                r = noise(w, row, k, [1, 2, 3])
                gap = x % BLOCK
                if gap < ALLEY:
                    x += ALLEY - gap
                    continue
                dense = town_at[int(x / 2)]
                if dense == 0:
                    x += 6
                    continue
                kinds = STREET if row == 0 else BEHIND
                kind = kinds[int(r[0] * len(kinds))]
                wide = KINDS[kind][0]
                if gap + wide > BLOCK:
                    x += BLOCK - gap
                    continue
                here = at(x + wide / 2)
                if not blocked[min(int(x / 2), len(s) - 1)] and r[1] < dense * (0.97 if row == 0 else 0.8):
                    put(kind, here + turn(x + wide / 2) * (SHOP_FRONT + back + (r[2] * 3 if row else 0)), -turn(x + wide / 2), 0, 2.5)
                x += wide + 0.05
        # 鄉間：路旁零星農舍，遠處成群，都只蓋在建成的地方
        for k in range(int(s[-1] / 65)):
            r = noise(w, 77, k, [1, 2, 3, 4])
            x = (k + 0.2 + 0.6 * r[0]) * 65
            if x > s[-1] - 80 or blocked[int(x / 2)] or town_at[int(x / 2)] > 0.3:
                continue
            if r[1] < 0.3 + 0.5 * share[int(x / 2)]:
                put(FARM[int(r[2] * len(FARM))], at(x) + turn(x) * (13 + 9 * r[3]), -turn(x), 3, 5)
            middle, facing = at(x) + turn(x) * (70 + 320 * r[2]), -turn(x)
            if guide.tree.query(middle)[0] > 55:
                for j in range(3 + int(r[3] * 6)):
                    q = noise(w, 78, k, j, [1, 2, 3])
                    face = facing if q[2] < 0.6 else np.array([facing[1], -facing[0]])
                    put(FARM[int(q[0] * len(FARM))], middle + np.array([facing[1], -facing[0]]) * (j % 3 - 1) * 17 + facing * (j // 3 * 24 + 4 * q[1]), face, 2, 30)
    return out


def level(h: np.ndarray, west: int, south: int, guide: Guide) -> np.ndarray:
    """市鎮路旁整平到路面高度，街屋與人行道才會齊平。離路 14 m 內全平，30 m 外維持原地形。"""
    n, e = np.mgrid[: h.shape[0], : h.shape[1]].astype(float)
    xy = np.stack([e + west, n + south], axis=-1)
    dense = guide.town(xy)
    if dense.max() <= 0:
        return h
    far, k = guide.tree.query(xy, distance_upper_bound=30.0)
    near = np.isfinite(far)
    k = np.where(near, k, 0)
    rise = guide.points[k, 2] - 0.03 - h
    w = (1 - smooth(np.where(near, far, 30.0), 14, 30)) * smooth(dense, 0.05, 0.4) * (np.abs(rise) < 1.5) * ~guide.bridge[k]
    return h + rise * w


def paint(layers: dict, h: np.ndarray, west: int, south: int, guide: Guide, near: list) -> dict:
    """在分布圖上加入街道、農田、果園、河床。h 與各層同樣以 [東, 北] 排列。"""
    at = np.linspace(0, SIZE, N)
    xy = np.stack(np.meshgrid(at + west, at + south, indexing="ij"), axis=-1)
    far, k = guide.tree.query(xy)
    base, right = guide.points[k], guide.right[k]
    ahead = np.stack([-right[..., 1], right[..., 0]], axis=-1)
    away = xy - base[..., :2]
    s = guide.along[k] + (away * ahead).sum(axis=-1)
    # 逆向的里程由另一端起算，換成同一個方向，兩側田界才會連續
    s = np.where(guide.lane[k] == 1, guide.ways[1]["s"][-1] - s, s)
    dense = guide.town(base[..., :2])  # 以路上的位置判斷，路旁有街屋的地方才鋪面
    drop = base[..., 2] - h
    dn, de = np.gradient(h, at, at)[::-1]
    flat = 1 / np.sqrt(1 + de**2 + dn**2)
    wave = np.sin(xy[..., 0] * 0.031 + 1.7 * np.sin(xy[..., 1] * 0.017)) * np.sin(xy[..., 1] * 0.027 + 1.3 * np.sin(xy[..., 0] * 0.013))
    empty = np.zeros((N, N))
    get = lambda name: layers.get(name, empty) / 255.0

    # 房屋的院子
    yard = np.zeros((N, N), bool)
    for one in near:
        rel = xy - one["middle"]
        side = np.array([one["facing"][1], -one["facing"][0]])
        u, v = np.abs(rel @ side), rel @ one["facing"]
        spare = 0.6 if one["kind"] in town.SHOPS else 3.5
        yard |= (u < one["wide"] / 2 + spare) & (v > -one["deep"] / 2 - spare) & (v < one["deep"] / 2 + spare + 2)

    river = smooth(drop, 1.6, 2.6) * guide.bridge[k] * (far < 700)
    part = lambda *kinds: guide.land.part(west, south, at, *kinds)
    built, pond, farm = part(landcover.BUILT), part(landcover.WATER), part(landcover.CROP, landcover.MARSH) > 0.5
    free = (h > 0.3) & (far > 9.5) & (river < 0.05) & ~yard
    field = farm & free & (flat > 0.9965)
    hill = farm & free & (flat <= 0.9965) & (flat > 0.9)  # 坡地多為果園
    side = guide.lane[k]
    i, j = np.floor(s / PLOT_S), np.floor((far - 9.5) / PLOT_D)
    in_s, in_d = s - i * PLOT_S, (far - 9.5) - j * PLOT_D
    track = (s % TRACK) < 3.2
    inside = field & (in_s > RIDGE) & (in_d > RIDGE) & ~track
    pick = noise(np.floor(i / 2), j, side)
    paddy, ripe = inside & (pick < 0.50), inside & (pick >= 0.50) & (pick < 0.70)
    soil, orchard = inside & (pick >= 0.70) & (pick < 0.82), inside & (pick >= 0.82) & (pick < 0.93)
    rest = inside & (pick >= 0.93)

    paved = np.clip(smooth(dense, 0.2, 0.5) * (far > 3.6) * smooth(120 + 20 * wave - far, 0, 30), 0, 1) * (river < 0.05)
    paved *= np.maximum(smooth(built, 0.4, 0.7), far < 14)
    paved = np.maximum(paved, np.where(yard & (dense >= 0.05), 1.0, 0.0))
    # 兩向之間的分隔島留草
    if len(guide.ways) == 2:
        inner = (away * right).sum(axis=-1) < 0
        paved = np.where(inner & (far < 14), 0, paved)
    grass, trees = get("Grass"), get("Trees")
    used = paddy | ripe | soil
    grass = np.maximum(grass, 0.6 * part(landcover.OPEN, landcover.CLOUD) * (far > 9.5) * (h > 0.3) * (flat > 0.8))
    grass = np.where(field & ~inside, 0.75, np.where(rest, 0.9, np.where(inside, 0, grass)))
    grass = np.where(track & field, 0.15, grass) * (1 - paved) * ~yard
    grass = np.where(river > 0.1, 0.35 * river * (wave > 0.15), grass)
    trees = np.where(field | (built * dense > 0.1) | yard | (river > 0.05), 0, trees)
    trees = np.maximum(trees, 0.12 * built * (dense <= 0.1) * free * (far > 16))
    trees = np.where(rest & (wave > 0.2), 0.5, trees)
    verge = np.maximum(get("Verge") * (1 - paved), np.maximum(np.where(track & field, 0.8, 0), np.where(yard & (paved < 0.1), 0.7, 0)))
    loose = built * (1 - paved) * smooth(wave, -0.2, 0.5) * 0.4  # 農舍與廠房之間的碎石空地
    bare = 0.9 * part(landcover.BARE) * (h > 0.3)
    verge = np.maximum.reduce([verge, river * 0.9, np.where(free, np.maximum(loose, bare), 0)])
    grass = grass * (1 - np.where(free, bare, 0))
    low = np.percentile(h[river > 0.5], 30) if (river > 0.5).sum() > 2000 else -1e9
    water = river * smooth(low + 0.25 * wave - h, -0.1, 0.25)
    water = np.maximum(water, smooth(pond, 0.45, 0.6) * (free & (flat > 0.9985)))  # 河面、水庫與魚塭
    orchard = np.maximum(orchard, 0.6 * hill)
    grass, trees = np.where(hill, 0.7, grass), np.where(hill, 0, trees * (1 - water))
    out = layers | {name: np.rint(np.clip(v, 0, 1) * 255).astype(np.uint8) for name, v in {
        "Grass": grass * (1 - water), "Trees": trees, "Verge": verge * (1 - water), "Paddy": paddy, "Ripe": ripe, "Soil": soil,
        "Orchard": orchard, "Paved": paved, "Water": water}.items()}
    return {name: v for name, v in out.items() if v.max() > 1}


def strip(rows: dict, look: tuple, a: np.ndarray, b: np.ndarray, normal: np.ndarray):
    """兩條折線之間的帶狀面。"""
    if len(a) < 2:
        return
    p = np.stack([a[:-1], b[:-1], b[1:], a[1:]], axis=1).reshape(-1, 3)
    n = np.repeat(np.broadcast_to(normal, a.shape)[:-1], 4, axis=0)
    face = np.cross(p[1::4] - p[::4], p[2::4] - p[::4])
    turn = (face * n[::4]).sum(axis=1) < 0
    k = np.arange(len(p) // 4)[:, None] * 4
    index = np.where(turn[:, None], k + [0, 2, 1, 0, 3, 2], k + [0, 1, 2, 0, 2, 3])
    rows.setdefault(look, []).append((p, n, index))


CONCRETE = ("M_Street_Concrete", (0.44, 0.43, 0.40, 1.0), 0.9)
RAIL = ("M_Town_Rail", (0.50, 0.52, 0.53, 1.0), 0.35)
KERB = ("M_Street_Yellow", (0.60, 0.40, 0.06, 1.0), 0.8)  # 路口漆黃的路緣石
PLANT = ("M_Street_Plant", (0.045, 0.085, 0.025, 1.0), 0.95)
WIRE = ("M_Town_Wire", (0.012, 0.012, 0.012, 1.0), 0.6)


def runs_of(mark: np.ndarray, least: int, join: int) -> list[tuple[int, int]]:
    """標記為真的連續區間。間隔不超過 join 的相接，短於 least 的略去。"""
    at = np.flatnonzero(mark)
    if not len(at):
        return []
    return [(int(g[0]), int(g[-1])) for g in np.split(at, np.flatnonzero(np.diff(at) > join) + 1) if g[-1] - g[0] >= least]


def street(tile: str, h: np.ndarray, guide: Guide, objects: dict, rails: list | None = None, lamps: bool = False, blocked=None) -> bytes | None:
    """一格內的護欄、分隔島緣石、電線、橋墩。電桿與路燈加進 objects，護欄每 0.5 m 的位置加進 rails。lamps 為真時市鎮以外也立路燈。blocked(xy) 為有房屋或街道而放不下的位置。h 以 [北, 東] 排列、每公尺一點。"""
    west, south = (int(v) * SIZE for v in tile.split("_")[1:])
    rows: dict = {}

    def ground(xy):
        e, n = np.clip(np.atleast_2d(xy) - [west, south], 0, SIZE).T
        z = map_coordinates(h, [n, e], order=1)
        return z if np.ndim(xy) > 1 else z[0]

    own = lambda xy: ((xy >= [west, south]) & (xy < [west + SIZE, south + SIZE])).all(axis=-1)
    up = np.array([0, 0, 1.0])
    def power(p, r3, s, free, dense, half):
        """右側的電桿與電線。"""
        spots = np.flatnonzero((np.round(s / 2) % 19 == 0) & free & (np.arange(len(s)) < len(s) - 1))
        made = []
        for t in spots:
            q = p[t] + r3[t] * (half + (2.3 if dense[t] < 0.3 else 1.6))
            q[2] = float(ground(q[:2])) if own(q[:2]) else p[t, 2]
            made.append((t, q, r3[t]))
            if own(q[:2]) and abs(q[2] - p[t, 2]) < 2.5:
                kind = "pole_box" if noise(round(float(s[t])), 5) < 0.22 else "pole"
                objects.setdefault(kind, []).append([q[0] - west, q[1] - south, float(q[2]), math.degrees(math.atan2(-r3[t][1], r3[t][0])) % 360, 1.0])
        for (t0, q0, a0), (t1, q1, a1) in zip(made, made[1:]):
            if t1 - t0 > 20 or not own(q0[:2]) or max(abs(q0[2] - p[t0, 2]), abs(q1[2] - p[t1, 2])) >= 2.5:
                continue
            f = np.linspace(0, 1, 9)[:, None]
            for d, z in town.WIRES:
                line = (q0 + a0 * d) * (1 - f) + (q1 + a1 * d) * f + up * z - up * 3.4 * f * (1 - f)
                strip(rows, WIRE, line - up * 0.014, line + up * 0.014, a0)
                strip(rows, WIRE, line - a0 * 0.014, line + a0 * 0.014, up)

    for w, way in enumerate(guide.ways):
        p, right, s, bridge, tunnel = (way[k] for k in ("p", "right", "s", "bridge", "tunnel"))
        mine = own(p[:, :2])
        if not mine.any():
            continue
        a, b = max(np.flatnonzero(mine)[0] - 30, 0), min(np.flatnonzero(mine)[-1] + 31, len(p))
        p, right, s, bridge, tunnel, mine = (v[a:b] for v in (p, right, s, bridge, tunnel, mine))
        r3 = np.column_stack([right, np.zeros(len(p))])
        dense = guide.town(p[:, :2])
        # 護欄：右側外低 1.6 m 以上，以及橋頭前後 24 m
        low = np.min([ground(p[:, :2] + right * d) for d in (6, 8, 11)], axis=0)
        steep = p[:, 2] - low > 1.6
        head = np.convolve(bridge, np.ones(25), "same") > 0
        want = (steep | head) & ~bridge & ~tunnel
        gates = getattr(guide, "mouths", np.empty((0, 3)))  # 小島的岔路口，護欄在這裡斷開
        if len(gates):
            far, k = cKDTree(gates[:, :2]).query(p[:, :2] + right * (HALF + 0.6))
            want &= far > gates[k, 2] + 1.0
        for i, j in runs_of(want, 10, 8):
            pick = np.arange(i, j + 1)
            pick = pick[mine[pick] & ~bridge[pick] & ~tunnel[pick]]
            for g in np.split(pick, np.flatnonzero(np.diff(pick) > 1) + 1) if len(pick) else []:
                if len(g) < 3:
                    continue
                edge = p[g] + r3[g] * (HALF + 0.55) + up * 0.04
                if rails is not None:
                    at = np.arange(0, len(g) - 0.99, 0.25)
                    rails.append(np.column_stack([np.interp(at, np.arange(len(g)), edge[:, k]) for k in (0, 1)]))
                # W 形斷面：離路側的凹凸與高度
                shape = [(0.0, 0.44), (0.07, 0.50), (0.07, 0.55), (0.0, 0.595), (0.07, 0.64), (0.07, 0.69), (0.0, 0.75)]
                for (d0, z0), (d1, z1) in zip(shape, shape[1:]):
                    slope = np.array([z1 - z0, d1 - d0])
                    n = -r3[g] * slope[0] + up * slope[1]
                    strip(rows, RAIL, edge + r3[g] * d0 + up * z0, edge + r3[g] * d1 + up * z1, n / np.linalg.norm(n, axis=1)[:, None])
                for t in g[::2]:
                    if not mine[t]:
                        continue
                    c, q, along = p[t] + r3[t] * (HALF + 0.70), r3[t] * 0.06, np.array([-r3[t][1], r3[t][0], 0]) * 0.05
                    for n, m in ((q, along), (-q, along), (along, q), (-along, q)):
                        strip(rows, RAIL, np.array([c + n + m - up * 0.6, c + n + m + up * 0.74]), np.array([c + n - m - up * 0.6, c + n - m + up * 0.74]), n / np.linalg.norm(n))
        # 兩向之間：窄縫鋪滿，寬的在兩側做緣石
        other = guide.ways[1 - w]
        close = np.flatnonzero(((other["p"][:, :2] > [west - 200, south - 200]) & (other["p"][:, :2] < [west + SIZE + 200, south + SIZE + 200])).all(axis=1))
        if len(close) == 0:
            close = np.array([0])
        gap, near = cKDTree(other["p"][close, :2]).query(p[:, :2], distance_upper_bound=16)
        ok = np.isfinite(gap)
        near = close[np.where(ok, near, 0)]
        space = gap - 2 * HALF
        ok &= (np.abs(other["p"][near, 2] - p[:, 2]) < 0.7) & ~bridge & ~tunnel & mine
        left = -r3
        for narrow in (True, False):
            for i, j in runs_of(ok & ((space > 0.05) & (space <= 1.4) if narrow else space > 1.4), 2, 1):
                g = np.arange(i, j + 1)
                inner, wide = p[g] + left[g] * HALF, (space[g] / 2 if narrow else np.full(len(g), 0.25))[:, None]
                top = 0.20
                strip(rows, CONCRETE, inner + up * -0.2, inner + up * top, r3[g])
                strip(rows, CONCRETE, inner + up * top, inner + left[g] * wide + up * top, np.broadcast_to(up, inner.shape))
                if not narrow:
                    strip(rows, CONCRETE, inner + left[g] * wide + up * top, inner + left[g] * wide - up * 0.2, left[g])
        # 橋墩：離地 2.5 m 以上，每 40 m 一座
        for t in np.flatnonzero(bridge & mine & (np.round(s / 2) % 20 == 0)):
            foot = float(ground(p[t, :2]))
            if p[t, 2] - foot < 3.0:
                continue
            across, along = r3[t], np.array([-r3[t][1], r3[t][0], 0])
            for wide, thick, z0, z1 in ((1.5, 0.8, foot - 1.0, p[t, 2] - 2.4), (3.4, 0.9, p[t, 2] - 2.4, p[t, 2] - 1.4)):
                c = np.array([p[t, 0], p[t, 1], 0])
                for n, d, m, e in ((across, wide, along, thick), (-across, wide, along, thick), (along, thick, across, wide), (-along, thick, across, wide)):
                    strip(rows, CONCRETE, np.array([c + n * d + m * e + up * z0, c + n * d + m * e + up * z1]), np.array([c + n * d - m * e + up * z0, c + n * d - m * e + up * z1]), n)
        # 電桿與電線在順向右側，路燈在市鎮兩側
        free = ~bridge & ~tunnel
        if w == 0:
            power(p, r3, s, free, dense, HALF)
        for t in np.flatnonzero((np.round(s / 2) % 17 == 5) & free & (dense > 0.25)):
            q = p[t] + r3[t] * (HALF + 0.9)
            if own(q[:2]):
                objects.setdefault("lamp", []).append([q[0] - west, q[1] - south, float(p[t, 2]), math.degrees(math.atan2(-r3[t][0], -r3[t][1])) % 360, 1.0])
        # 市鎮以外每 44 m 一支，立在電桿的對側；那一側太低就前後挪，再不行改立在電桿這一側
        if lamps and w == 1:
            town_side = [np.array(x[:2]) + [west, south] for x in objects.get("lamp", [])]
            for t in np.flatnonzero((np.round(s / 2) % 22 == 11) & free & (dense <= 0.25)):
                for side, step in ((x, y) for x in (1, -1) for y in (0, 1, -1, 2, -2, 3, -3, 4, -4)):
                    k = t + step
                    if not 0 <= k < len(p) or not free[k]:
                        continue
                    if side > 0:
                        q, out = p[k] + r3[k] * (HALF + 0.9), r3[k]
                    else:  # 對向車道的外側
                        far, o = cKDTree(guide.ways[0]["p"][:, :2]).query(p[k, :2]) if w else (99, 0)
                        if far > 12:
                            continue
                        out = np.append(guide.ways[0]["right"][o], 0)
                        q = guide.ways[0]["p"][o] + out * (HALF + 0.9)
                    if abs(float(ground(q[:2])) - q[2]) > 0.35 or any(np.hypot(*(x - q[:2])) < 24 for x in town_side):
                        continue
                    if min((np.hypot(x[0] + west - q[0], x[1] + south - q[1]) for name in ("pole", "pole_box") for x in objects.get(name, [])), default=9) < 1.5:
                        continue
                    if own(q[:2]):
                        objects.setdefault("lamp", []).append([q[0] - west, q[1] - south, float(q[2]), math.degrees(math.atan2(-out[0], -out[1])) % 360, 1.0])
                    break
    # 可切換路線的街道：一側電桿，另一側每 44 m 一支路燈
    along = getattr(guide, "branch", None)
    for way, half in list(zip(along.ways, along.half))[::2] if along else ():
        p, right, s = way["p"], way["right"], way["s"]
        mine = np.flatnonzero(own(p[:, :2]))
        if not len(mine):
            continue
        a, b = max(mine[0] - 20, 0), min(mine[-1] + 21, len(p))
        p, s, r3 = p[a:b], s[a:b], np.column_stack([right[a:b], np.zeros(b - a)])
        power(p, r3, s, np.ones(len(p), bool), guide.town(p[:, :2]), half)
        for t in np.flatnonzero(np.round(s / 2) % 22 == 11) if lamps else ():
            for k in (t + step for step in (0, 1, -1, 2, -2, 3, -3)):
                q = p[min(max(k, 0), len(p) - 1)] - r3[min(max(k, 0), len(p) - 1)] * (half + 0.6)
                if not own(q[:2]):
                    break
                if abs(float(ground(q[:2])) - q[2]) < 0.35 and (blocked is None or not blocked(q[:2])):
                    out = r3[min(max(k, 0), len(p) - 1)]
                    objects.setdefault("lamp", []).append([q[0] - west, q[1] - south, float(q[2]), math.degrees(math.atan2(out[0], out[1])) % 360, 1.0])
                    break
    if getattr(guide, "paver", None):
        guide.paver(tile).solids(strip, rows, CONCRETE, KERB, PLANT, rails if rails is not None else [])
    parts = []
    for (material, colour, rough), pieces in rows.items():
        chunk, size = [], 0
        for one in [*pieces, None]:
            if one is None or size + len(one[0]) > 60000:
                base = np.cumsum([0] + [len(c[0]) for c in chunk])
                q, n = np.vstack([c[0] for c in chunk]), np.vstack([c[1] for c in chunk])
                place = np.column_stack([q[:, 0] - west, q[:, 2], south - q[:, 1]]).astype("<f4")
                parts.append(glb.Part(material, colour, place, np.column_stack([n[:, 0], n[:, 2], -n[:, 1]]).astype("<f4"), None,
                                      np.concatenate([c[2].reshape(-1) + x for c, x in zip(chunk, base)]).astype("<u2"), rough))
                chunk, size = [], 0
            if one is not None:
                chunk.append(one)
                size += len(one[0])
    return glb.pack(f"street_{tile}", parts) if parts else None


def seat(near: list, h: np.ndarray, west: int, south: int, objects: dict) -> list[dict]:
    """把本格的房屋放到地面上。地面高低差超過 1 m 的不蓋。回傳留下的。"""
    keep = []
    for one in near:
        side = np.array([one["facing"][1], -one["facing"][0]])
        spots = np.array([one["middle"] + side * u * one["wide"] / 2 + one["facing"] * v * one["deep"] / 2 for u in (-1, 0, 1) for v in (-1, 0, 1)]) - [west, south]
        z = map_coordinates(h, np.clip(spots, 0, SIZE).T[::-1], order=1)
        if np.ptp(z) > 1.0 or z.min() < 1.5:
            continue
        keep.append(one)
        e, n = one["e"] - west, one["n"] - south
        if 0 <= e < SIZE and 0 <= n < SIZE:
            objects.setdefault(one["kind"], []).append([float(e), float(n), float(np.median(z)), one["yaw"], 1.0])
    return keep
