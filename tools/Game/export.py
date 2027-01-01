"""由環線索引輸出 UE5 匯入用的地形、路面、遠景與騎乘路徑。

預設為整圈，順、逆時針各一條封閉路徑。指定 --first 與 --last 時只取連續批次，
兩端各加一塊只存在於遊戲的迴轉空地，接成來回一圈。原始區塊只讀不改。
"""

import argparse
import json
import math
import shutil
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt, map_coordinates, minimum_filter, uniform_filter, uniform_filter1d
from scipy.spatial import cKDTree

import bike
import island as islet
import stalls
import streets
import landcover
import overlap
import parking
import routes
import scenery
import town
from tir_gis import dtm, glb, package
from tir_gis.link import _terrain
from tir_gis.verify import verify

SIZE, N = 1000, 1009
LANE = 1.75  # 行駛線在中線右側的距離
LIFT = 0.04  # 路面高於中線，也高於橋面與隧道底板
SINK = 0.12  # 路面正下方的地形壓低量，遠處改用粗細節時才不會穿出路面
STEP = 0.5  # 騎乘路徑取樣間距
CRUISE = 50 / 3.6
LATERAL, ACCEL, BRAKE = 2.0, 0.9, 1.2  # m/s²
RADIUS, BACK = 7.0, 90.0  # 迴轉半徑、迴轉起點離路端的距離
PAD, BLEND = 28.0, 50.0  # 空地半徑、恢復原地形的半徑
HEADROOM = 5.0  # 隧道淨高
MOUTH = 4  # 洞口前後各多算幾個節點
COARSEST = 32  # 高度步階最粗為 1/32 m，共邊一律取到這個精度
FAR_STEP, FAR_CELL, FAR_REACH = 50, 5000, 15000
BLACK, WHITE, YELLOW = (0.055, 0.056, 0.060, 1.0), (0.78, 0.78, 0.74, 1.0), (0.80, 0.47, 0.03, 1.0)
PAVING = ("M_Road_Asphalt", BLACK), ("M_Road_White", WHITE), ("M_Road_Yellow", YELLOW), ("M_Road_Iron", (0.075, 0.070, 0.064, 1.0)), ("M_Road_Collar", (0.19, 0.185, 0.175, 1.0))


class ExportError(ValueError):
    pass


def need(ok, message):
    if not ok:
        raise ExportError(message)


WAYS = ("clockwise", "counterclockwise")


def load(path):
    return json.loads(path.read_text("utf-8"))


def mileage(line):
    return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(line[:, :2], axis=0).T))])


def select(index: dict, first: str, last: str) -> list[dict]:
    """索引中由 first 到 last 的連續批次，可以跨過索引的頭尾。"""
    names = [x["release"] for x in index["parts"]]
    need(first in names and last in names, "索引沒有指定的批次")
    a, b = names.index(first), names.index(last)
    return [index["parts"][k % len(names)] for k in range(a, b + 1 if b >= a else b + 1 + len(names))]


def read_part(tiles: Path, part: dict, check: bool) -> tuple[dict, dict]:
    """一批的各格資料夾，以及兩個方向的節點編號、座標與各段是否在隧道內。"""
    path = tiles / f"{part['release']}-{part['version']}.json"
    need(package.digest(path) == part["sha256"], f"清單摘要不符：{path.name}")
    if check:
        verify(path)
    own = {x["path"].split("/")[0]: (tiles / x["path"]).parent for x in load(path)["manifests"]}
    points, edges, ways = {}, {}, {}
    for folder in own.values():
        roads = load(folder / "roads.json")
        points |= {x["id"]: x["enh"] for x in roads["nodes"]}
        edges |= {x["id"]: x for x in roads["edges"]}
    first = next(iter(own.values()))
    for key in WAYS:
        line = [edges[k] for k in load(first / part[key]["file"])["ordered_edges"]]
        need(line[0]["from"] == part[key]["from"]["node"] and line[-1]["to"] == part[key]["to"]["node"], "路線端點與索引不符")
        need(all(a["to"] == b["from"] for a, b in zip(line, line[1:])), "路線在批次內中斷")
        need(all(x["width_m"] == 7 for x in line), "目前只支援 7 m 路寬")
        seq = [line[0]["from"], *(x["to"] for x in line)]
        ways[key] = seq, np.array([points[k] for k in seq], float), np.array(["tunnel" in x for x in line])
    return own, ways


def read_ways(tiles: Path, parts: list[dict], check: bool = True) -> tuple[dict, list]:
    """回傳各格資料夾，以及順、逆時針兩條完整路線：節點編號、座標、各段是否在隧道內。"""
    with ProcessPoolExecutor(8) as pool:
        found = list(pool.map(read_part, [tiles] * len(parts), parts, [check] * len(parts), chunksize=4))
    folders, names, out = {}, {}, []
    for own, _ in found:
        need(not folders.keys() & own.keys(), "兩批有相同的格")
        folders |= own
    for key in WAYS:
        chain = [ways[key] for _, ways in (found if key == "clockwise" else found[::-1])]
        need(all(a[0][-1] == b[0][0] for a, b in zip(chain, chain[1:])), f"{key} 在批次之間中斷")
        seq = chain[0][0][:1] + [k for part in chain for k in part[0][1:]]
        ids = np.array([names.setdefault(k, len(names)) for k in seq])
        out.append((ids, np.vstack([chain[0][1][:1], *(p[1][1:] for p in chain)]), np.concatenate([p[2] for p in chain])))
    return folders, out


def across(line: np.ndarray) -> np.ndarray:
    """各節點朝右的單位向量。"""
    d = np.gradient(line[:, :2], axis=0)
    d /= np.hypot(*d.T)[:, None]
    return np.stack([d[:, 1], -d[:, 0]], axis=1)


def dubins(p, a, q, b, r, step=0.25) -> np.ndarray:
    """半徑 r 的最短迴轉線，由 (p, 方位 a) 到 (q, 方位 b)。"""
    dx, dy = (q[0] - p[0]) / r, (q[1] - p[1]) / r
    d, turn = math.hypot(dx, dy), math.atan2(dy, dx)
    x, y, two = (a - turn) % math.tau, (b - turn) % math.tau, math.tau
    sa, ca, sb, cb, c = math.sin(x), math.cos(x), math.sin(y), math.cos(y), math.cos(x - y)
    found = []
    for word in ("LSL", "RSR", "RLR", "LRL"):
        s = 1 if word[0] == "L" else -1
        if word[1] == "S":
            m = 2 + d * d - 2 * c + s * 2 * d * (sa - sb)
            if m < 0:
                continue
            k = math.atan2(s * (cb - ca), d + s * (sa - sb))
            t = ((k - x) if s > 0 else (x - k)) % two
            u, v = math.sqrt(m), ((y - k) if s > 0 else (k - y)) % two
        else:
            m = (6 - d * d + 2 * c - s * 2 * d * (sa - sb)) / 8
            if abs(m) > 1:
                continue
            u = two - math.acos(m)
            k = math.atan2(ca - cb, d - s * -1 * (sa - sb)) if s < 0 else math.atan2(-(ca - cb), d + (sa - sb))
            if s < 0:
                t = (x - k + u / 2) % two
                v = (x - y - t + u) % two
            else:
                t = (-x + k + u / 2) % two
                v = (y - x - t + u) % two
        found.append((t + u + v, word, (t, u, v)))
    best = None
    for total, word, parts in sorted(found):
        x0, y0, h, line = p[0], p[1], a, [tuple(p)]
        for kind, length in zip(word, parts):
            n = max(1, math.ceil(length * r / step))
            for _ in range(n):
                g = length / n
                if kind == "S":
                    x0, y0 = x0 + math.cos(h) * g * r, y0 + math.sin(h) * g * r
                else:
                    k = 1 if kind == "L" else -1
                    x0, y0 = x0 + k * r * (math.sin(h + k * g) - math.sin(h)), y0 - k * r * (math.cos(h + k * g) - math.cos(h))
                    h += k * g
                line.append((x0, y0))
        if math.dist(line[-1], q) < 1e-6 * r + 1e-6 and abs(math.remainder(h - b, math.tau)) < 1e-6:
            best = np.array(line)
            break
    need(best is not None, "找不到迴轉線")
    return best


def cut(line: np.ndarray, start: float, stop: float) -> np.ndarray:
    s = mileage(line)
    keep = (s > start + 1e-6) & (s < s[-1] - stop - 1e-6)
    pick = lambda at: np.array([np.interp(at, s, line[:, k]) for k in range(3)])
    return np.vstack([pick(start), line[keep], pick(s[-1] - stop)])


def even(line: np.ndarray, step: float) -> np.ndarray:
    s = mileage(line)
    at = np.linspace(0, s[-1], round(s[-1] / step) + 1)
    return np.stack([np.interp(at, s, line[:, k]) for k in range(line.shape[1])], axis=1)


def turnaround(tail: np.ndarray, head: np.ndarray) -> tuple[np.ndarray, dict]:
    """由 tail 的終點迴轉到 head 的起點。路面為一個斜面，回傳路徑與空地。"""
    d0, d1 = tail[-1] - tail[-8], head[7] - head[0]
    xy = dubins(tail[-1, :2], math.atan2(d0[1], d0[0]), head[0, :2], math.atan2(d1[1], d1[0]), RADIUS)
    ahead = d0[:2] / np.hypot(*d0[:2])
    side = np.array([-ahead[1], ahead[0]])
    rise = d0[2] / np.hypot(*d0[:2])
    gap = head[0, :2] - tail[-1, :2]
    tilt = (head[0, 2] - tail[-1, 2] - rise * (gap @ ahead)) / (gap @ side)
    need(gap @ side > 0 and abs(tilt) < 0.08, "迴轉處兩向路面高差過大或不是靠右行駛")
    grade = rise * ahead + tilt * side
    height = lambda p: tail[-1, 2] + (p - tail[-1, :2]) @ grade
    middle = (xy.min(axis=0) + xy.max(axis=0)) / 2
    reach = float(np.hypot(*(xy - middle).T).max()) + 5
    need(reach <= PAD, f"迴轉空地不足：{reach:.1f} m")
    return np.column_stack([xy, height(xy)]), {"middle": middle, "grade": grade, "z": float(height(middle)), "radius": PAD}


def pace(line: np.ndarray) -> np.ndarray:
    """封閉路徑各點的速度：彎道限速，再往前、往後各算一次加減速。"""
    n, reach = len(line), round(4 / STEP)
    a, b = np.roll(line, reach, axis=0), np.roll(line, -reach, axis=0)
    u, v = line[:, :2] - a[:, :2], b[:, :2] - line[:, :2]
    turn = np.abs(np.arctan2(u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0], (u * v).sum(axis=1)))
    bend = turn / ((np.hypot(*u.T) + np.hypot(*v.T)) / 2)
    speed = np.minimum(CRUISE, np.sqrt(LATERAL / np.maximum(bend, 1e-9)))
    k = int(speed.argmin())  # 由最慢處起算，封閉路徑一圈即收斂
    for i in range(k + 1, k + n + 1):
        speed[i % n] = min(speed[i % n], math.sqrt(speed[(i - 1) % n] ** 2 + 2 * ACCEL * STEP))
    for i in range(k + n - 1, k - 1, -1):
        speed[i % n] = min(speed[i % n], math.sqrt(speed[(i + 1) % n] ** 2 + 2 * BRAKE * STEP))
    return speed


def make_loop(ahead: np.ndarray, back: np.ndarray) -> tuple[np.ndarray, list, np.ndarray]:
    """順時針、迴轉、逆時針、迴轉，接成一圈等距取樣。最後一點接回第一點，不重複列出。"""
    lanes = [cut(np.column_stack([x[:, :2] + across(x) * LANE, x[:, 2]]), BACK, BACK) for x in (even(ahead, STEP), even(back, STEP))]
    one, a = turnaround(lanes[0], lanes[1])
    two, b = turnaround(lanes[1], lanes[0])
    closed = np.vstack([lanes[0], one[1:-1], lanes[1], two[1:-1], lanes[0][:1]])
    line = even(closed, STEP)[:-1]
    return line, [a, b], pace(line)


def make_ring(line: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """封閉路線的行駛線。首尾為同一點，最後一點不重複列出。"""
    need(np.abs(line[0] - line[-1]).max() < 1e-6, "整圈沒有接回起點")
    dense = even(line, STEP)
    lane = np.column_stack([dense[:, :2] + across(dense) * LANE, dense[:, 2]])
    lane[-1] = lane[0]
    lane = even(lane, STEP)[:-1]
    return lane, pace(lane)


def flatten(h: np.ndarray, west: int, south: int, pads: list) -> np.ndarray:
    for pad in pads:
        n, e = np.mgrid[: h.shape[0], : h.shape[1]].astype(float)
        p = np.stack([e + west, n + south], axis=-1) - pad["middle"]
        far = np.hypot(p[..., 0], p[..., 1])
        if far.min() > BLEND:
            continue
        t = np.clip((far - pad["radius"]) / (BLEND - pad["radius"]), 0, 1)
        w = 1 - t * t * (3 - 2 * t)
        h = h * (1 - w) + (pad["z"] + p @ pad["grade"] - 0.03) * w
    return h


def nearby(ways: list, west: int, south: int) -> list:
    """經過本格附近的各段路線與隧道標記，前後多留幾點。"""
    out = []
    for _, line, bore in ways:
        at = line[:, :2] - [west, south]
        k = np.flatnonzero(((at > -30) & (at < SIZE + 30)).all(axis=1))
        for run in np.split(k, np.flatnonzero(np.diff(k) > 1) + 1):
            if len(run) > 3:
                a, b = max(run[0] - 3, 0), min(run[-1] + 4, len(line))
                wide = np.convolve(bore[a : b - 1], np.ones(2 * MOUTH + 1), "same") > 0
                out.append((line[a:b], np.append(wide, wide[-1]) if len(wide) == b - a - 1 else np.zeros(b - a, bool)))
    return out


def openings(h: np.ndarray, west: int, south: int, runs: list) -> np.ndarray | None:
    """隧道內被地形擋住的方格。與 codes 同樣排列，要挖空的方格四角都標 255。"""
    mark = np.zeros((N, N), np.uint8)
    for line, bore in runs:
        if not bore.any():
            continue
        dense = even(np.column_stack([line, bore]), 0.4)
        side = across(dense)
        for offset in np.arange(-4, 4.01, 0.4):
            p = (dense[:, :2] + side * offset - [west, south]) * (N - 1) / SIZE
            k = (dense[:, 3] > 0.5) & (p >= 0).all(axis=1) & (p < N - 1).all(axis=1)
            q = p[k]
            rise = map_coordinates(h, q.T, order=1) - dense[k, 2]
            for e, n in q[(rise > -0.02) & (rise < HEADROOM + 0.3)].astype(int):
                mark[e : e + 2, n : n + 2] = 255
    return mark if mark.any() else None


def lower(h: np.ndarray, west: int, south: int, lines: list) -> np.ndarray:
    """路面下方壓低，離中線 5 m 內的格點都低於路面，路面範圍內的三角形才不會穿出。

    橋下與高差大的地方不動。露出的高差由路面側邊遮住。
    """
    out = h.copy()
    for line in lines:
        dense = even(line, 0.5) - [west, south, 0]
        near = dense[((dense[:, :2] > -6) & (dense[:, :2] < SIZE + 6)).all(axis=1)]
        for de in range(-5, 6):
            for dn in range(-5, 6):
                e, n = np.round(near[:, 0]).astype(int) + de, np.round(near[:, 1]).astype(int) + dn
                ok = (e >= 0) & (e <= SIZE) & (n >= 0) & (n <= SIZE) & (np.hypot(e - near[:, 0], n - near[:, 1]) < 5)
                e, n, z = e[ok], n[ok], near[ok, 2]
                hit = np.abs(h[n, e] - z) < 1.2
                np.minimum.at(out, (n[hit], e[hit]), z[hit] - SINK)
    return out


def heights(q: np.ndarray, centre: float, fine: int) -> np.ndarray:
    return (q - 32768.0) / fine + centre


def check_clear(h: np.ndarray, west: int, south: int, runs: list) -> None:
    """匯入 UE 的地形在路面範圍內不得高於路面。隧道段另由 openings 處理。"""
    for line, bore in runs:
        side = across(line)
        for offset in (-3.45, -1.75, 0, 1.75, 3.45):
            p = line[:, :2] + side * offset - [west, south]
            inside = ((p >= 0) & (p <= SIZE)).all(axis=1) & ~bore
            over = map_coordinates(h, (p[inside] * (N - 1) / SIZE).T, order=1) - line[inside, 2]
            if len(over) and over.max() > 0:
                spot = line[inside][over.argmax()]
                need(False, f"地形高出路面 {over.max():.2f} m，位置 {spot.round(1).tolist()}")


def codes(h: np.ndarray) -> tuple[np.ndarray, float, int]:
    """重採樣為 1009²，X 向北為快軸。回傳編碼、中心高（整數公尺）與每公尺的步階數。

    高差大的格用較粗的步階。四邊先取到最粗步階，鄰格不論比例都相同。
    """
    at = np.linspace(0, SIZE, N)
    north, east = np.meshgrid(at, at)
    z = map_coordinates(h, [north, east], order=1)
    for edge in (np.s_[0], np.s_[-1], np.s_[:, 0], np.s_[:, -1]):
        z[edge] = np.rint(z[edge] * COARSEST) / COARSEST
    centre = float(round((z.min() + z.max()) / 2))
    for fine in (128, 64, COARSEST):
        q = np.rint((z - centre) * fine) + 32768
        if q.min() >= 0 and q.max() <= 65535:
            return q.astype("<u2"), centre, fine
    raise ExportError("一格的高差超過 2 km")


def settle(ways: list) -> list:
    """兩向路面重疊卻不等高時，把較低的一側墊到齊平，並以 1% 的坡度銜接。高差超過 1 m 視為上下交會，不處理。"""
    lines = [line.copy() for _, line, _ in ways]
    along = [mileage(line) for line in lines]
    for _ in range(20):
        worst = 0.0
        for a, b in ((0, 1), (1, 0)):
            far, k = cKDTree(lines[b][:, :2]).query(lines[a][:, :2], distance_upper_bound=7.1)
            near = np.flatnonzero(np.isfinite(far))
            lift = lines[b][k[near], 2] - lines[a][near, 2]
            pick = (lift > 0.02) & (lift < 1)
            add = np.zeros(len(lines[a]))
            for i, up in zip(near[pick], lift[pick]):
                low, high = np.searchsorted(along[a], [along[a][i] - up * 100, along[a][i] + up * 100])
                add[low:high] = np.maximum(add[low:high], up - np.abs(along[a][low:high] - along[a][i]) / 100)
            lines[a][:, 2] += add
            worst = max(worst, add.max())
        if worst == 0:
            break
    return [(ids, line, bore) for (ids, _, bore), line in zip(ways, lines)]


def clear_lane(data: bytes, name: str, west: int, south: int, runs: list) -> tuple[bytes | None, int]:
    """移除橋與隧道模型侵入車道的面。兩向在橋上分合時，對向的側邊護欄會橫過車道。"""
    lanes = [even(line, 0.25) for line, _ in runs]  # 各段分開比，只看最近一點，坡道才不會誤判
    trees = [cKDTree(lane[:, :2]) for lane in lanes]
    parts, gone = [], 0
    for part in glb.read(data):
        tri = part.positions[part.indices.reshape(-1, 3)].astype(float)
        spots = np.concatenate([tri, tri.mean(axis=1, keepdims=True)], axis=1).reshape(-1, 3)
        at = np.column_stack([spots[:, 0] + west, south - spots[:, 2]])
        bad = np.zeros(len(tri), bool)
        for lane, tree in zip(lanes, trees):
            _, k = tree.query(at, distance_upper_bound=3.55)
            rise = spots[:, 1] - np.append(lane[:, 2], np.inf)[k]
            bad |= ((rise > 0.06) & (rise < HEADROOM - 0.5)).reshape(-1, 4).any(axis=1)
        gone += int(bad.sum())
        if not bad.all():
            parts.append(replace(part, indices=part.indices.reshape(-1, 3)[~bad].reshape(-1)))
    return (glb.pack(name, parts) if parts else None), gone


# 路面側邊的剖面（往外、往下，公尺）。垂直的側邊背光時會落在路面自己的影子裡，像一條黑線，所以做成往外斜的路肩。
# 最上面 3 公分幾乎垂直，才不會在街道路口（低 1.2 到 2.1 公分）露出一條土色
VERGE = (0.0, 0.0), (0.02, 0.03), (0.6, 0.2), (0.9, 0.6)


def ribbon(rows: dict, line, side, lo, hi, z, colour, pick, s, name, drop=0.0):
    """lo、hi 為右側距離。pick 為要畫的線段編號。"""
    i = pick
    if not len(i):
        return
    at = lambda k, off, up: np.column_stack([line[k, :2] + side[k] * off, line[k, 2] + up])
    p = np.stack([at(i, lo, z), at(i, hi, z - drop), at(i + 1, lo, z), at(i + 1, hi, z - drop)], axis=1).reshape(-1, 3)
    uv = np.stack([np.full(len(i), lo), s[i], np.full(len(i), hi), s[i], np.full(len(i), lo), s[i + 1], np.full(len(i), hi), s[i + 1]], axis=1).reshape(-1, 2)
    k = 4 * np.arange(len(i))[:, None]
    rows.setdefault((name, colour), []).append((p, uv, (k + [0, 1, 3, 0, 3, 2]).reshape(-1)))


def thin(line: np.ndarray, keep: np.ndarray, error: float = 0.004) -> np.ndarray:
    """路面用的節點：直線處放寬到 4 m，彎處依弦高誤差加密。回傳編號。"""
    s, out, k, last = mileage(line), [0], 0, len(line) - 1
    unit = np.gradient(line, axis=0)
    unit /= np.linalg.norm(unit, axis=1)[:, None]
    bend = np.linalg.norm(np.gradient(unit, axis=0), axis=1) / np.maximum(np.gradient(s), 1e-9)
    bend = np.maximum.reduce([np.roll(bend, j) for j in range(-6, 7)])
    length = np.clip(np.sqrt(8 * error / np.maximum(bend, 1e-9)), 0.8, 4.0)
    while k < last:
        j = max(k + 1, int(np.searchsorted(s, s[k] + length[k])))
        stop = np.searchsorted(keep, k, side="right")
        j = min(j, last, int(keep[stop]) if stop < len(keep) else last)
        out.append(j)
        k = j
    return np.array(out)


def road_parts(ways: list, folders: dict, gaps: np.ndarray | None = None) -> dict[str, list]:
    """gaps 為岔路口（東、北、半寬），路緣白線在這裡斷開。

    各格的路面與標線。兩向共用中線處只鋪一次，中央畫黃虛線；分隔處每向各兩車道。"""
    out = {t: {} for t in folders}
    pair = lambda ids: np.minimum(ids[:-1], ids[1:]) * 10**9 + np.maximum(ids[:-1], ids[1:])
    used = [pair(ids.astype(np.int64)) for ids, *_ in ways]
    for k, (_, line, _) in enumerate(ways):
        shared = np.isin(used[k], used[1 - k])
        change = np.flatnonzero(np.diff(shared.astype(int))) + 1
        cell = np.floor((line[:-1, :2] + line[1:, :2]) / 2 / SIZE).astype(int)
        cross = np.flatnonzero((np.diff(cell, axis=0) != 0).any(axis=1)) + 1
        node = thin(line, np.unique(np.concatenate([change, cross, [len(line) - 1]])))
        side, s = across(line)[node], mileage(line)[node]
        both, cell, line = shared[node[:-1]], cell[node[:-1]], line[node]
        z = LIFT - 0.004 * k
        dash = (s[:-1] % 10) < 4
        order = np.lexsort((np.arange(len(cell)), cell[:, 1], cell[:, 0]))
        for here in np.split(order, np.flatnonzero((np.diff(cell[order], axis=0) != 0).any(axis=1)) + 1):
            tile = "tw121_{}_{}".format(*cell[here[0]])
            need(tile in out, f"路線經過套件外的 {tile}")
            draw = here[~both[here]] if k else here
            add = lambda lo, hi, dz, c, pick, name, drop=0.0: ribbon(out[tile], line, side, lo, hi, z + dz, c, pick, s, name, drop)
            add(-3.5, 3.5, 0, BLACK, draw, "M_Road_Asphalt")
            for (out0, low0), (out1, low1) in zip(VERGE, VERGE[1:]):
                add(3.5 + out0, 3.5 + out1, -low0, BLACK, draw, "M_Road_Side", low1 - low0)
                add(-3.5 - out1, -3.5 - out0, -low1, BLACK, draw, "M_Road_Side", low0 - low1)
            for lo in (-3.35, 3.20):
                show = draw
                if gaps is not None and len(gaps):
                    middle = (line[draw, :2] + line[draw + 1, :2]) / 2 + side[draw] * lo
                    far, near = cKDTree(gaps[:, :2]).query(middle)
                    show = draw[far > gaps[near, 2]]
                add(lo, lo + 0.15, 0.006, WHITE, show, "M_Road_White")
            add(-0.05, 0.05, 0.006, YELLOW, draw[both[draw] & dash[draw]], "M_Road_Yellow")
            add(-0.05, 0.05, 0.006, WHITE, draw[~both[draw] & dash[draw]], "M_Road_White")
    return out


def to_glb(name: str, rows: dict, west: float, south: float) -> bytes:
    parts = []
    for (material, colour), pieces in rows.items():
        p, uv, index, base = [], [], [], 0
        flush = lambda: parts.append(_part(material, colour, p, uv, index, west, south))
        for a, b, c in pieces:
            for k in range(0, len(a), 60000):
                q = a[k : k + 60000]
                if base + len(q) > 65532:
                    flush()
                    p, uv, index, base = [], [], [], 0
                    flush = lambda: parts.append(_part(material, colour, p, uv, index, west, south))
                p.append(q)
                uv.append(b[k : k + 60000])
                index.append(c[k // 4 * 6 : (k + 60000) // 4 * 6] - k + base)
                base += len(q)
        flush()
    return glb.pack(name, parts)


def _part(material, colour, p, uv, index, west, south):
    p = np.concatenate(p)
    q = np.stack([p[:, 0] - west, p[:, 2], south - p[:, 1]], axis=1).astype("<f4")
    up = np.tile(np.array([0, 1, 0], "<f4"), (len(q), 1))
    return glb.Part(material, colour, q, up, np.concatenate(uv).astype("<f4"), np.concatenate(index).astype("<u2"), 0.9)


def disc(pad: dict) -> dict:
    a = np.linspace(0, math.tau, 73)[:-1]
    rim = pad["middle"] + pad["radius"] * np.stack([np.cos(a), np.sin(a)], axis=1)
    xy = np.vstack([pad["middle"], rim])
    p = np.column_stack([xy, pad["z"] + (xy - pad["middle"]) @ pad["grade"] - 0.012])
    k = np.arange(72)
    return {("M_Road_Asphalt", BLACK): [(p, xy, np.stack([np.zeros(72, int), 1 + k, 1 + (k + 1) % 72], axis=1).reshape(-1))]}


def cover(h: np.ndarray, west: int, south: int, runs: list, pads: list, wood: np.ndarray | None = None, islet: bool = False) -> dict[str, np.ndarray]:
    """地表分布圖，與 codes 同樣排列，0 至 255。Grass 為路旁草，Trees 為樹林，有 wood（樹林範圍）時依它，否則依坡度，
    Palms 為海邊低處的椰子，Shore 為海陸交界，Verge 為路肩碎石。"""
    at = np.linspace(0, SIZE, N)
    dn, de = np.gradient(h, at, at)[::-1]
    flat = 1 / np.sqrt(1 + de**2 + dn**2)
    sea = (np.abs(h) < 0.02) & (flat > 0.99999)
    out = {"Trees": np.interp(flat, [0.90, 0.985], [1, 0.12]) * (h > 4) if wood is None else (0.04 + 0.9 * wood) * (h > 0.5)}
    if runs:
        lane = np.vstack([even(line, 1.0) for line, _ in runs])
        far, k = cKDTree(lane[:, :2]).query(np.stack(np.meshgrid(at + west, at + south, indexing="ij"), axis=-1), distance_upper_bound=60)
        # 路面半寬 3.5；離路越遠越疏
        grass = np.interp(np.where(np.isfinite(far), far, 60), [3.9, 4.7, 14, 30, 55], [0, 1, 1, 0.45, 0])
        grass *= np.interp(flat, [0.62, 0.8], [0, 1]) * ~sea
        out["Trees"] *= np.interp(np.where(np.isfinite(far), far, 60), [10, 16], [0, 1])
        out["Verge"] = np.interp(np.where(np.isfinite(far), far, 60), [4.2, 5.6], [1, 0]) * ~sea
        for pad in pads:
            away = np.hypot((at + west)[:, None] - pad["middle"][0], (at + south)[None] - pad["middle"][1])
            grass *= away > pad["radius"] + 2
            out["Trees"] *= away > pad["radius"] + 8
        out["Grass"] = grass
    if sea.any() and not sea.all():
        coast = distance_transform_edt(~sea)
        # 靠海的低處少種樹，留出海景
        out["Trees"] *= np.interp(coast, [10, 45], [0, 1]) if islet else np.maximum(np.interp(coast, [80, 300], [0.12, 1]), np.interp(h, [14, 30], [0, 1]))
        if runs:
            out["Palms"] = np.interp(coast, [25, 40, 200, 300], [0, 1, 1, 0]) * np.interp(h, [2.5, 4, 14, 22], [0, 1, 1, 0]) * np.interp(np.where(np.isfinite(far), far, 60), [7, 10], [0, 1])
        out["Shore"] = np.where(sea, np.exp(-distance_transform_edt(sea) / 30), np.exp(-coast / 14) * np.interp(h, [3, 7], [1, 0]))
    return {name: np.rint(v * 255).astype(np.uint8) for name, v in out.items() if v.max() > 1 / 255}


def grass_clump(name: str, seed: int, blades: int, tall: float, wide: float, spread: float, bend: float, material: str = "M_Grass") -> bytes:
    """一叢草。UV 的 v 為離根部的高度比例，u 為每片不同的亂數，供擺動與顏色使用。"""
    rng = np.random.default_rng(seed)
    p, v, uv, tri = [], [], [], []
    for _ in range(blades):
        a, turn, high = rng.uniform(0, math.tau), rng.uniform(0, math.tau), tall * rng.uniform(0.55, 1.0)
        root = np.array([math.cos(a), math.sin(a)]) * spread * math.sqrt(rng.uniform())
        lean = np.array([math.cos(turn), math.sin(turn)])
        side, reach, tone, base = np.array([-lean[1], lean[0]]), high * bend * rng.uniform(0.4, 1.0), rng.uniform(), len(p)
        for t in (0.0, 0.4, 0.75, 1.0):
            middle = root + lean * reach * t**2
            half = wide * (1 - t**1.6) / 2 + 0.0004
            for s in (-1, 1):
                e, n = middle + side * half * s
                p.append((e, high * (t - 0.25 * bend * t**2), -n))
                up = np.array([lean[0] * 0.35 + side[0] * s * 0.3, 1.0, -(lean[1] * 0.35 + side[1] * s * 0.3)])
                v.append(up / np.linalg.norm(up))
                uv.append((tone, t))
        for k in range(3):
            i = base + 2 * k
            tri += [i, i + 1, i + 3, i, i + 3, i + 2]
    return glb.pack(name, [glb.Part(material, (0.1, 0.2, 0.05, 1.0), np.array(p, "<f4"), np.array(v, "<f4"), np.array(uv, "<f4"), np.array(tri, "<u2"))])


SOUNDS = "town", "field", "wood", "sea", "wind", "engine", "engine_echo", "harbour", "breeze", "night"  # 循環播放，與 TirSound.cpp 相同
ONCE = tuple(f"once_{x}" for x in ("sparrow", "swallow", "horn", "horn_long", "hit", "scrape", "wail_a", "wail_b", "land", "groan_a", "groan_b"))  # 只播一次
BUILDINGS = "apartment", "cornershop", "shophouse"  # 下載的房屋，匯出時錯開重疊的面
TREES = "mahogany", ("mahogany_a", "mahogany_b", "mahogany_c")  # 專案自製，和下載的樹混種
THICKET = "thicket", ("macaranga_a", "macaranga_b", "mulberry_a", "mulberry_b", "leucaena_a", "leucaena_b")  # 小島改種這些，匯入時看到就不種桃花心木
CORAL = "reef_a", "reef_b", "reef_c", "vase_rock"  # 珊瑚礁岩，小島才有，見 world/reef
GRASS = {"grass_short": ("M_Grass", 1, 22, 0.42, 0.011, 0.24, 0.55), "grass_mid": ("M_Grass", 2, 18, 0.75, 0.014, 0.22, 0.7), "grass_tall": ("M_Grass", 3, 30, 1.55, 0.018, 0.20, 0.85)}
# 近處一叢約 0.5 m，遠處一大叢約 1.6 m
RICE = {"rice_green": ("M_Rice", 4, 34, 0.72, 0.013, 0.26, 0.45), "rice_ripe": ("M_Rice_Ripe", 5, 34, 0.80, 0.014, 0.26, 0.95),
        "rice_green_far": ("M_Rice", 6, 40, 0.72, 0.05, 0.85, 0.4), "rice_ripe_far": ("M_Rice_Ripe", 7, 40, 0.80, 0.05, 0.85, 0.8)}


def near_ground(h: np.ndarray, name: str, step: int = 25) -> bytes:
    """整格的簡化地形，實景格載入前代替用。四周往下 15 m 的裙邊遮住縫。"""
    z = h[::step, ::step]
    m = len(z)
    y, x = np.mgrid[:m, :m]
    slope = np.gradient(z, step)
    p = np.stack([x * step, z, -y * step], axis=-1).reshape(-1, 3)
    v = np.stack([-slope[1], np.ones((m, m)), slope[0]], axis=-1).reshape(-1, 3)
    v /= np.linalg.norm(v, axis=1)[:, None]
    a = np.arange(m * m).reshape(m, m)
    q = a[:-1, :-1].reshape(-1)
    index = [np.stack([q, q + 1, q + m + 1, q, q + m + 1, q + m], axis=1).reshape(-1)]
    rim = np.concatenate([a[0, :], a[1:, -1], a[-1, -2::-1], a[-2:0:-1, 0]])
    k = len(p) + np.arange(len(rim))
    p, v = np.vstack([p, p[rim] - [0, 15, 0]]), np.vstack([v, v[rim]])
    near, down = np.roll(rim, -1), np.roll(k, -1)
    index.append(np.stack([rim, k, down, rim, down, near], axis=1).reshape(-1))
    return glb.pack(name, [glb.Part("M_Far", (0.1, 0.16, 0.05, 1.0), p.astype("<f4"), v.astype("<f4"), None, np.concatenate(index).astype("<u2"))])


def sheet(path: Path, low: np.ndarray, high: np.ndarray):
    """一張 20 m 圖幅內插到 50 m 遠景格點。"""
    p = dtm.read_points(path)
    e, n = np.unique(p[:, 0]), np.unique(p[:, 1])
    grid = np.full((len(n), len(e)), np.nan, "<f4")
    grid[np.searchsorted(n, p[:, 1]), np.searchsorted(e, p[:, 0])] = p[:, 2]
    ee, nn = np.arange(low[0], high[0] + 1, FAR_STEP), np.arange(low[1], high[1] + 1, FAR_STEP)
    i, j = np.flatnonzero((nn >= n[0]) & (nn <= n[-1])), np.flatnonzero((ee >= e[0]) & (ee <= e[-1]))
    if not len(i) or not len(j):
        return None
    a, b = (nn[i] - n[0]) / (n[1] - n[0]), (ee[j] - e[0]) / (e[1] - e[0])
    i0, j0 = np.minimum(a.astype(int), len(n) - 2), np.minimum(b.astype(int), len(e) - 2)
    fa, fb = (a - i0)[:, None], (b - j0)[None]
    g = lambda di, dj: grid[np.ix_(i0 + di, j0 + dj)]
    return i[0], j[0], ((g(0, 0) * (1 - fa) + g(1, 0) * fa) * (1 - fb) + (g(0, 1) * (1 - fa) + g(1, 1) * fa) * fb).astype("<f4")


def far_ground(folder: Path, corners: list, out: Path, least: float = 0.1) -> list[dict]:
    """路線周圍 15 km 的 50 m 遠景，實景格處留空，邊緣內側往下折避免露縫。海面與無資料處為 0 m。"""
    corners = np.array(corners)
    low = ((corners.min(axis=0) - FAR_REACH) // FAR_CELL * FAR_CELL).astype(int)
    high = (-(-(corners.max(axis=0) + SIZE + FAR_REACH) // FAR_CELL) * FAR_CELL).astype(int)
    ee, nn = np.arange(low[0], high[0] + 1, FAR_STEP), np.arange(low[1], high[1] + 1, FAR_STEP)
    z = np.full((len(nn), len(ee)), np.nan, "<f4")
    files = sorted(folder.glob("*dem.grd"))
    with ProcessPoolExecutor(6) as pool:
        for found in pool.map(sheet, files, [low] * len(files), [high] * len(files)):
            if found:
                i, j, part = found
                spot = z[i : i + part.shape[0], j : j + part.shape[1]]
                spot[:] = np.where(np.isnan(spot), part, spot)
    need(np.isfinite(z).mean() > least, f"遠景沒有足夠的地形資料：{np.isfinite(z).mean():.3f}")
    z = np.nan_to_num(z, nan=0.0)
    slope = np.gradient(z, FAR_STEP)
    inside = np.zeros((len(nn) - 1, len(ee) - 1), bool)
    k = SIZE // FAR_STEP
    for e, n in corners:
        i, j = (n - low[1]) // FAR_STEP, (e - low[0]) // FAR_STEP
        inside[i : i + k, j : j + k] = True
    core = minimum_filter(inside, 3, mode="constant", cval=False)  # 四周也都在實景格內
    node = np.pad(inside, 1)
    corner = np.stack([node[:-1, :-1], node[1:, :-1], node[:-1, 1:], node[1:, 1:]])
    deep, rim = corner.all(axis=0), corner.any(axis=0)
    z = np.where(deep, minimum_filter(z, 3) - 25, np.where(rim, z - 1, z))
    m, found = FAR_CELL // FAR_STEP, []
    y, x = np.mgrid[: m + 1, : m + 1]
    middle = corners + SIZE / 2
    for i in range(0, len(nn) - 1, m):
        for j in range(0, len(ee) - 1, m):
            gap = np.maximum(np.abs(middle - [ee[j] + FAR_CELL / 2, nn[i] + FAR_CELL / 2]) - (FAR_CELL + SIZE) / 2, 0)
            cells = ~core[i : i + m, j : j + m]
            if np.hypot(*gap.T).min() > FAR_REACH or not cells.any():
                continue
            part = np.s_[i : i + m + 1, j : j + m + 1]
            p = np.stack([x * FAR_STEP, z[part], -y * FAR_STEP], axis=-1).reshape(-1, 3).astype("<f4")
            v = np.stack([-slope[1][part], np.ones((m + 1, m + 1)), slope[0][part]], axis=-1).reshape(-1, 3)
            v /= np.linalg.norm(v, axis=1)[:, None]
            a = (y[:-1, :-1] * (m + 1) + x[:-1, :-1])[cells]
            index = np.stack([a, a + 1, a + m + 2, a, a + m + 2, a + m + 1], axis=1).reshape(-1).astype("<u2")
            name = f"far_{ee[j] // 1000}_{nn[i] // 1000}"
            (out / f"{name}.glb").write_bytes(glb.pack(name, [glb.Part("M_Far", (0.1, 0.16, 0.05, 1.0), p, v.astype("<f4"), None, index)]))
            found.append({"mesh": name, "enh": [int(ee[j]), int(nn[i]), 0]})
    return found


def clear_pad(layers: dict, west: int, south: int, pad: dict):
    """迴轉空地上不種東西。"""
    at = np.linspace(0, SIZE, N)
    away = np.hypot((at + west)[:, None] - pad["middle"][0], (at + south)[None] - pad["middle"][1])
    for name in layers.keys() - {"Shore", "Verge"}:
        layers[name][away < pad["radius"] + 3] = 0


def clear_route(layers: dict, west: int, south: int, tree: cKDTree):
    """切換路線的行駛線上不種東西，包括岔路口新補的路面。"""
    at = np.linspace(0, SIZE, N)
    grid = np.stack(np.meshgrid(at + west, at + south, indexing="ij"), axis=-1)
    away = tree.query(grid.reshape(-1, 2), distance_upper_bound=4)[0].reshape(N, N)
    for name in layers.keys() - {"Shore", "Paved", "Sand", "Water"}:
        layers[name][away < 2.6] = 0


def blocks(layers: dict, h: np.ndarray) -> np.ndarray:
    """每 50 m 一塊的農田、樹林、海面比例，供環境音使用。[東, 北, 種類]"""
    empty = np.zeros((N, N))
    get = lambda name: layers.get(name, empty) / 255.0
    field = np.minimum(get("Paddy") + get("Ripe") + get("Soil") + get("Orchard") + 0.5 * get("Grass"), 1)
    kinds = np.stack([field, get("Trees"), (np.abs(h) < 0.02) * 1.0], axis=-1)[: N - 1, : N - 1]
    cut = np.linspace(0, N - 1, 21).astype(int)[:-1]
    size = np.diff(np.append(cut, N - 1))
    total = np.add.reduceat(np.add.reduceat(kinds, cut, axis=0), cut, axis=1)
    return total / (size[:, None, None] * size[None, :, None])


def ambience(line: np.ndarray, corners: list, found: list, ways: list, guide: "scenery.Guide") -> np.ndarray:
    """沿路每 10 m 的環境音大小，0 至 255：市鎮、農田、樹林、海、隧道。"""
    low = np.min(corners, axis=0) - SIZE
    count = (np.max(corners, axis=0) + 2 * SIZE - low) // 50
    grid = np.zeros((*count, 3), "<f4")
    for (e, n), part in zip(corners, found):
        i, j = (e - low[0]) // 50, (n - low[1]) // 50
        grid[i : i + 20, j : j + 20] = part
    here = line[:: round(10 / STEP)]
    i, j = ((here[:, :2] - low) // 50).astype(int).T
    pick = lambda k, reach: uniform_filter(grid[..., k], reach, mode="constant")[i, j]
    field, wood, sea = np.clip(pick(0, 5) * 1.6, 0.2, 1), np.clip(pick(1, 5) * 1.8, 0, 1), np.clip(pick(2, 11) * 3.0, 0, 1)
    dense = guide.town(here[:, :2])
    bores = [line[np.flatnonzero(bore)] for _, line, bore in ways if np.any(bore)]
    inside = cKDTree(np.vstack(bores)[:, :3]).query(here[:, :3])[0] < 8 if bores else np.zeros(len(here), bool)
    out = np.column_stack([dense, field * (1 - 0.8 * dense), wood * (1 - dense), sea])
    out = uniform_filter1d(out, 11, axis=0, mode="wrap")
    out = np.column_stack([out, uniform_filter1d(inside.astype(float), 3, mode="wrap")])
    return np.rint(np.clip(out, 0, 1) * 255).astype(np.uint8)


PART = (N - 1) // 8  # 地形每格切成 8 × 8 小塊
SETS = (("Grass", "Trees", "Verge", "Paved"), ("Paddy", "Ripe", "Soil", "Orchard"), ("Water", "Shore", "Palms", "Sand"))


def dress(layers: dict, extra: dict, solid: np.ndarray) -> dict:
    """小島：街道、碼頭鋪面、沙灘與礁岩，並讓草木長到靠近海邊。各圖以 [東, 北] 排列。"""
    at = np.linspace(0, SIZE, N)
    on = {k: map_coordinates(v.T / 255.0, np.meshgrid(at, at, indexing="ij"), order=1) for k, v in extra.items()}
    get = lambda name: layers.get(name, np.zeros((N, N))) / 255.0
    hard = np.maximum.reduce([on["street"], on["quay"], on["roof"]])
    flat = np.maximum(on.get("flat", np.zeros((N, N))), on["reef"] * (1 - on["sand"]) * (1 - hard))  # 岩岸和潮間帶的平台一樣畫成礁岩
    bare = np.maximum(hard, np.minimum(on["sand"] + flat, 1))  # 沙灘與礁岩相接處各佔一半，那裡也不長草
    away = distance_transform_edt(bare < 0.3)
    out = {k: get(k) * (1 - bare) for k in ("Grass", "Trees", "Palms", "Orchard", "Paddy", "Ripe", "Soil")}
    out["Trees"] *= np.interp(away, [2, 5], [0, 1])  # 樹冠不壓到街道與房屋
    out["Palms"] *= np.interp(away, [2, 4], [0, 1])
    if "view" in on:  # 觀景點靠海側只留稀疏的草，高草也不擋住海
        out["Trees"] *= 1 - on["view"]
        clear = (1 - bare) * (1 - get("Verge")) * (solid > 0.02)  # 主線路面與路肩不在 bare 裡，用路肩碎石認
        out["Grass"] = np.minimum(np.maximum(out["Grass"], 0.3 * on["view"] * clear), 1 - 0.7 * on["view"])
    out["Paved"] = np.maximum(get("Paved") * (1 - on["sand"]), np.maximum(on["street"], on["quay"]))
    # 岸邊的沙與岩石往水裡延伸，水面下再由地表材質慢慢換成海床，岸線才不會沿著格子出現鋸齒
    sea = solid <= 0.02
    if sea.any() and not sea.all():
        far, near = distance_transform_edt(sea, return_indices=True)
        far *= SIZE / (N - 1)
        reach = sea & (far < 14)
        sand, flat = (np.where(reach, v[tuple(near)], v) for v in (on["sand"], flat))
    else:
        sand = on["sand"]
    out["Verge"] = np.maximum(get("Verge") * (1 - hard) * (1 - on["sand"]), flat)  # 礁岩平台：碎石與沙同時標滿，地表材質據此改畫成礁岩
    out["Shore"] = np.where(np.abs(solid) < 0.02, get("Shore"), get("Shore") * (1 - np.maximum.reduce([hard, on["sand"], flat])))
    out["Sand"] = np.maximum(sand, flat)
    return layers | {k: np.rint(np.clip(v, 0, 1) * 255).astype(np.uint8) for k, v in out.items()}


def gather(layers: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """每小塊用到的地表種類固定成少數幾組，組內沒用到的在一點放上最小的值。
    Unreal 為每種組合各編一份材質，組合太雜時匯入與打包都會慢很多。"""
    need(set(layers) <= {x for names in SETS for x in names}, "地表種類沒有分組")
    out = {name: layers[name].copy() if name in layers else np.zeros((N, N), np.uint8) for names in SETS for name in names}
    trees = out["Trees"].copy()
    for i in range(0, N - 1, PART):
        for j in range(0, N - 1, PART):
            box = np.s_[i : i + PART + 1, j : j + PART + 1]
            has = [any(out[name][box].any() for name in names) for names in SETS]
            if not any(has):
                continue
            # 放在樹最多的地方，離路最遠；不碰邊界，鄰塊才不會多出一組
            inner = trees[i + 1 : i + PART, j + 1 : j + PART]
            p, q = np.unravel_index(inner.argmax(), inner.shape)
            for names, use in zip(SETS, [True, *has[1:]]):
                for name in names if use else ():
                    out[name][i + 1 + p, j + 1 + q] = max(out[name][i + 1 + p, j + 1 + q], 1)
    return {name: mark for name, mark in out.items() if mark.any()}


GUIDE = []


def hold(guide: "scenery.Guide", placed: dict | None = None, park: bool = False):
    """整圈的參考資料很大，每個程序只傳一次。placed 為小島上另外擺放的物件。"""
    GUIDE[:] = [guide, placed or {}, park]


def extra_objects(west: int, south: int) -> dict:
    """落在一格內的另外擺放物件。"""
    inside = lambda x: west <= x[0] < west + SIZE and south <= x[1] < south + SIZE
    return {k: found for k, v in GUIDE[1].items() if (found := [[x[0] - west, x[1] - south, *x[2:]] for x in v if inside(x)])}


def write_tile(tile: str, folder: Path, rows: dict, runs: list, pads: list, out: Path, near: list) -> tuple[dict, dict, np.ndarray]:
    """一格的地形、挖空、路面與物件。回傳計畫項目、用到的素材與環境音分布。"""
    guide = GUIDE[0]
    west, south = (int(v) * SIZE for v in tile.split("_")[1:])
    h = scenery.level(_terrain(folder / "terrain.tif"), west, south, guide)
    side = getattr(guide, "side", None)
    if side:  # 市鎮整平會蓋過街道，再修一次
        h = streets.grade(h, west, south, side[0], side[1], h > 0.03)
        guide.paver = lambda name: streets.Paver(side[0], side[1], name, side[2])
        paver = guide.paver(tile)
        for one in side[0]:
            paver.street(one, *PAVING)
        paver.ring_marks(guide.town, guide.mouths, PAVING[1], *PAVING[3:])
        for look, pieces in paver.rows.items():
            rows.setdefault(look, []).extend(pieces)
    h = lower(flatten(h, west, south, pads), west, south, [x for x, _ in runs])
    q, centre, fine = codes(h)
    solid = heights(q, centre, fine)
    try:
        check_clear(solid, west, south, runs)
    except ExportError as error:
        raise ExportError(f"{tile} {error}") from None
    extra = dict(np.load(folder / "extra.npz")) if (folder / "extra.npz").exists() else None  # 只有小島才有
    if extra is not None and "deep" in extra:  # 海底直接做進地形。靠材質往下沉的話，貼著岸的那一格因為地面傾斜不會沉，會露出水面
        q, centre, fine = codes(np.where(h <= 0.02, -np.maximum(extra["deep"] / 255 * islet.DEEP, 0.1), h))
        check_clear(heights(q, centre, fine), west, south, runs)
    q.tofile(out / f"{tile}.r16")
    hole = openings(solid, west, south, runs)
    if hole is not None:
        hole.tofile(out / f"{tile}.hole")
    objects, used = {}, {}
    if extra is None:
        near = scenery.seat(near, h, west, south, objects)
    layers = scenery.paint(cover(solid, west, south, runs, pads, guide.land.part(west, south, np.linspace(0, SIZE, N), landcover.WOOD), extra is not None), solid, west, south, guide, near)
    if extra is not None:
        layers = dress(layers, extra, solid)
    for pad in pads:
        clear_pad(layers, west, south, pad)
    booths = [x for x in getattr(guide, "marks", ()) if x["kind"] == "stall" and west - 9 < x["at"][0] < west + SIZE + 9 and south - 9 < x["at"][1] < south + SIZE + 9]
    for x in booths:  # 攤位底下不長草木
        clear_pad(layers, west, south, {"middle": x["at"], "radius": max(x["size"]) / 2 - 2.4})
    if getattr(guide, "lanes", None) is not None:
        clear_route(layers, west, south, guide.lanes)
    land = blocks(layers, solid)
    layers = gather(layers)
    for name, mark in layers.items():
        mark.tofile(out / f"{tile}.{name}")
    (out / "mesh" / f"near_{tile}.glb").write_bytes(near_ground(h, f"near_{tile}"))
    meshes = []
    if rows:
        (out / "mesh" / f"road_{tile}.glb").write_bytes(to_glb(f"road_{tile}", rows, west, south))
        meshes.append(f"road_{tile}")
    trimmed = 0
    for kind in ("bridge", "tunnel"):
        if (folder / f"{kind}.glb").exists():
            data, gone = clear_lane((folder / f"{kind}.glb").read_bytes(), f"{kind}_{tile}", west, south, runs)
            trimmed += gone
            if data:
                (out / "mesh" / f"{kind}_{tile}.glb").write_bytes(data)
                meshes.append(f"{kind}_{tile}")
    full = (lambda q: bool(extra["roof"][round(q[1] - south), round(q[0] - west)]) or bool(side and extra["street"][round(q[1] - south), round(q[0] - west)] > 100)) if extra is not None else None
    under = np.vstack([stalls.spots(x["at"], x["face"], *x["size"]) for x in booths]) if booths else np.empty((0, 2))
    if booths:
        shade, open_air = cKDTree(under), full
        full = lambda q: open_air(q) or shade.query(q)[0] < 0.6
    posts = scenery.street(tile, h, guide, objects, rails := [], lamps=bool(GUIDE[2]), blocked=full)
    if extra is not None:  # 房屋緊貼道路的地方放不下電桿與路燈
        clear = lambda x: not extra["roof"][round(x[1]), round(x[0])] and not (side and extra["street"][round(x[1]), round(x[0])] > 100)
        objects = {k: kept for k, v in objects.items() if (kept := [x for x in v if clear(x)])}
        upright = [np.array(x[:2]) + [west, south] for k in ("pole", "pole_box", "lamp") for x in objects.get(k, [])]
        upright += [q[:2] for line in rails for q in line]  # 護欄與路口的路緣石，至少每 0.5 m 一點
        hit = lambda x: x["kind"] == "stall" and stalls.touches(x, upright)  # 電桿、路燈與護欄不動，撞到的攤位不擺
        booths = [x for x in booths if not hit(x)]
        under = np.vstack([stalls.spots(x["at"], x["face"], *x["size"]) for x in booths]) if booths else np.empty((0, 2))
        built = islet.houses(f"house_{tile}", near, h, west, south, extra["roof"] > 0, [x for x in getattr(guide, "marks", ()) if not hit(x)])
        if built:
            (out / "mesh" / f"house_{tile}.glb").write_bytes(built)
            meshes.append(f"house_{tile}")
        for name, spots in extra_objects(west, south).items():
            objects.setdefault(name, []).extend(spots)
        if GUIDE[2]:
            boats = np.array([x[:2] for k, v in GUIDE[1].items() if k.startswith("boat") for x in v]).reshape(-1, 2)
            stands = [[x["at"][0] - west, x["at"][1] - south, 0, 0, 1] for x in getattr(guide, "marks", ()) if x["kind"] in ("sign", "stone") and west <= x["at"][0] < west + SIZE and south <= x["at"][1] < south + SIZE]
            stands += [[*(q - [west, south]), 0, 0, 1] for q in under]
            stands += [[*(q - [west, south]), 0, 0, 1] for x in getattr(guide, "marks", ()) if x["kind"] == "clutter" and west <= x["at"][0] < west + SIZE and south <= x["at"][1] < south + SIZE for q in stalls.spots(x["at"], x["face"], *x["size"])]
            fixed = objects | {"lamp": objects.get("lamp", []) + stands}
            objects |= parking.place(west, south, h, extra["roof"] / 255, extra["street"] / 255, guide, boats, fixed, rails)
            if getattr(guide, "branch", None):
                for name, spots in parking.place(west, south, h, extra["roof"] / 255, extra["street"] / 255, guide.branch, boats, fixed, rails, guide.branch.half).items():
                    objects.setdefault(name, []).extend(spots)
    if posts:
        (out / "mesh" / f"street_{tile}.glb").write_bytes(posts)
        meshes.append(f"street_{tile}")
    placed = load(folder / "instances.json") if (folder / "instances.json").exists() else []
    known = {x["asset"]: x for x in load(folder / "assets.json")["assets"]} if placed else {}
    for x in placed:
        if x["asset"] in ("road.glb", "bridge.glb", "tunnel.glb"):
            continue
        name = x["asset"].removesuffix("_lod0.glb")
        if name not in used:
            item = known[x["asset"]]
            used[name] = {"digest": package.digest(folder / x["asset"]), "files": [folder / k for k in item["lods"]], "tall": item["collision"] is not None}
        e, n, z = x["enh"]
        objects.setdefault(name, []).append([e - west, n - south, z, x["yaw_deg"], x["scale"]])
    (out / f"{tile}.objects.json").write_text(json.dumps(objects), "utf-8")
    entry = {"tile": tile, "version": folder.name, "west": west, "south": south, "z_cm": centre * 100, "z_scale": 100 * 128 / fine,
             "holes": 0 if hole is None else int((hole > 0).sum()), "meshes": meshes, "trimmed": trimmed, "layers": list(layers), "objects": sum(map(len, objects.values()))}
    return entry, used, land


def export(tiles: Path, index: Path, first: str | None, last: str | None, ground: Path, out: Path, land: Path, check: bool = True, ready: Path | None = None, island: Path | None = None) -> dict:
    need(not out.exists(), f"{out} 已存在")
    ring = first is None
    if island:
        folders, ways, isle = islet.read(island)
        index = island / "island.json"
    else:
        folders, ways = read_ways(tiles, load(index)["parts"] if ring else select(load(index), first, last), check)
    ways = settle(ways)
    if ring:
        rides, pads = {key: make_ring(way[1]) for key, way in zip(WAYS, ways)}, []
    else:
        line, pads, speed = make_loop(ways[0][1], ways[1][1])
        rides = {"loop": (line, speed)}
    corners = [[int(v) * SIZE for v in t.split("_")[1:]] for t in folders]
    base = np.array([*(np.mean(corners, axis=0) // 10000 * 10000).astype(int), 0])
    (out / "mesh").mkdir(parents=True)
    side = None
    if island and isle.get("streets"):
        side = streets.load(isle["streets"]), streets.Ring(np.array(isle["path"])), isle["stencils"]
    rows = road_parts(ways, folders, streets.mouths(side[0]) if side else None)
    built = routes.build(isle, side[0], side[1], rides, LANE) if side else {}
    if built:
        routes.settle(built, rides, rows, side, PAVING)
    for pad in pads:
        tile = "tw121_{}_{}".format(*(int(v // SIZE) for v in pad["middle"]))
        need(tile in folders, "迴轉空地不在區塊內")
        for key, value in disc(pad).items():
            rows[tile].setdefault(key, []).extend(value)
    plan, assets, library, found = [], {}, {}, []
    guide = scenery.Guide(ways, folders, landcover.Land.read(land))
    if side:
        guide.side, guide.mouths = side, streets.mouths(side[0])
        guide.lanes = cKDTree(np.vstack([one["line"][cKDTree(rides[way][0][:, :2]).query(one["line"][:, :2])[0] > 0.05, :2] for (_, way), one in built.items()])) if built else None
        guide.branch = routes.Along(isle, side[0], side[1], guide) if isle.get("routes") else None
    if island:
        guide.marks = isle.get("marks", [])
    houses = [x | {k: np.array(x[k]) for k in ("middle", "facing")} for x in isle["houses"]] if island else [x for x in scenery.homes(guide) if all(np.hypot(*(x["middle"] - pad["middle"])) > pad["radius"] + 20 for pad in pads)]
    spot = np.array([x["middle"] for x in houses]).reshape(-1, 2)
    around = lambda c: [houses[k] for k in np.flatnonzero(((spot > np.array(c) - 25) & (spot < np.array(c) + SIZE + 25)).all(axis=1))]
    with ProcessPoolExecutor(8, initializer=hold, initargs=(guide, isle["objects"] if island else None, ready is not None and (ready / "parked_scooter_a_lod0.glb").exists())) as pool:
        jobs = [pool.submit(write_tile, t, folder, rows.pop(t), nearby(ways, *c), pads, out, around(c)) for (t, folder), c in zip(folders.items(), corners)]
        for job in jobs:
            entry, used, part = job.result()
            plan.append(entry)
            found.append(part)
            for name, item in used.items():
                need(library.setdefault(name, item["digest"]) == item["digest"], f"同名素材內容不同：{name}")
                if name not in assets:
                    for i, file in enumerate(item["files"]):
                        shutil.copyfile(file, out / "mesh" / f"{name}_lod{i}.glb")
                    assets[name] = {"lods": len(item["files"]), "tall": item["tall"]}
    kind, names = THICKET if island else TREES
    grown = tiles.parent / "thicket" / "0.2.0"  # 引擎植物工具長的樹，有就取代 0.1.0 的同名樹
    names += tuple(sorted({x.name.removesuffix("_lod0.glb") for x in grown.glob("*_lod0.glb")} - set(names))) if island else ()
    for name in names:
        if name not in assets:
            source = grown if island and (grown / f"{name}_lod0.glb").exists() else tiles.parent / kind / "0.1.0"
            for i in range(3):
                shutil.copyfile(source / f"{name}_lod{i}.glb", out / "mesh" / f"{name}_lod{i}.glb")
            assets[name] = {"lods": 3, "tall": True}
    for name in CORAL if island else ():
        for i in range(3):
            shutil.copyfile(tiles.parent / "reef" / "0.1.0" / f"{name}_lod{i}.glb", out / "mesh" / f"{name}_lod{i}.glb")
        assets[name] = {"lods": 3, "tall": True}
    for name in ("townhouse_a", "townhouse_b", "metal_a", "metal_b"):
        for i in range(3):
            (out / "mesh" / f"{name}_lod{i}.glb").write_bytes(overlap.separate_glb((tiles.parent / "houses" / "0.1.0" / f"{name}_lod{i}.glb").read_bytes())[0])
        assets[name] = {"lods": 3, "tall": True}
    for name in ("areca_a", "areca_b"):
        for i in range(3):
            shutil.copyfile(tiles.parent / "plants" / "0.1.0" / f"{name}_lod{i}.glb", out / "mesh" / f"{name}_lod{i}.glb")
        assets[name] = {"lods": 3, "tall": True}
    for name, lods in town.build().items():
        for i, data in enumerate(lods):
            (out / "mesh" / f"{name}_lod{i}.glb").write_bytes(data)
        assets[name] = {"lods": len(lods), "tall": True}
    need(ready is not None and (ready / "asphalt_color.jpg").exists(), "先用 assets.py 轉好下載的素材，再以 --assets 指定")
    (out / "texture").mkdir()
    for name in ("signs.jpg", "tile_normal.jpg"):
        shutil.copyfile(Path(__file__).with_name(name), out / "texture" / name)
    for name in ("coral_color.jpg", "coral_normal.jpg"):  # 地表的礁岩平台也用
        shutil.copyfile(tiles.parent / "reef" / "0.1.0" / name, out / "texture" / name)
    for file in ready.glob("*.jpg"):
        shutil.copyfile(file, out / "texture" / file.name)
    lost = [name for name in SOUNDS + ONCE if not (ready / f"{name}.wav").exists()]
    need(not lost, f"素材缺少聲音 {lost}，請用新版 assets.py 重做")
    (out / "sound").mkdir()
    for file in ready.glob("*.wav"):
        shutil.copyfile(file, out / "sound" / file.name)
    for file in ready.glob("*_lod*.glb"):
        name, lod = file.stem.rsplit("_lod", 1)
        (out / "mesh" / file.name).write_bytes(overlap.separate_glb(file.read_bytes())[0] if name in BUILDINGS else file.read_bytes())
        assets[name] = {"lods": max(assets.get(name, {"lods": 0})["lods"], int(lod) + 1), "tall": True}
    for name, data in (islet.models() if island else {}).items():
        (out / "mesh" / f"{name}_lod0.glb").write_bytes(data)
        assets[name] = {"lods": 1, "tall": True}
    for name, data in bike.build().items():
        own = ready / f"{name}.glb"  # 由整車模型做成的車頭，見 scooter.py
        (out / "mesh" / f"{name}.glb").write_bytes(own.read_bytes() if own.exists() else data)
    if (ready / "bike_arms.glb").exists():  # 騎士的手與袖子，由 arms.py 製作
        shutil.copyfile(ready / "bike_arms.glb", out / "mesh" / "bike_arms.glb")
    if (ready / "rider_fall.fbx").exists():  # 車禍時會摔倒的騎士，由 traffic.py 製作
        shutil.copyfile(ready / "rider_fall.fbx", out / "mesh" / "rider_fall.fbx")
    for name, (material, *shape) in (GRASS | RICE).items():
        (out / "mesh" / f"{name}.glb").write_bytes(grass_clump(name, *shape, material=material))
    lands = far_ground(ground, corners, out / "mesh", 0.02 if island else 0.1)  # 小島四周大多是海
    for x in plan + lands:
        e, n, z = x.pop("enh", None) or (x.pop("west"), x.pop("south"), 0)
        x |= {"x_cm": (int(n) - int(base[1])) * 100, "y_cm": (int(e) - int(base[0])) * 100}
    listed = {}
    for name, (line, speed) in rides.items():
        local = np.column_stack([(line - base)[:, [1, 0, 2]] * 100, speed * 100]).astype("<f8")
        local[:, 2] += LIFT * 100
        local.tofile(out / f"ride_{name}.bin")
        ambience(line, corners, found, ways, guide).tofile(out / f"ride_{name}.sound")
        listed[name] = {"samples": len(line), "loop_m": round(len(line) * STEP, 1), "seconds": round(float((STEP / speed).sum()), 1)}
    branches = {}
    for (name, way), one in built.items():
        local = np.column_stack([(one["line"] - base)[:, [1, 0, 2]] * 100, one["speed"] * 100]).astype("<f8")
        local[:, 2] += LIFT * 100
        local.tofile(out / f"ride_{way}_{one['key']}.bin")
        ambience(one["line"], corners, found, ways, guide).tofile(out / f"ride_{way}_{one['key']}.sound")
        branches.setdefault(name, {"name": name, "key": one["key"], "ways": {}})["ways"][way] = {"samples": len(local), "loop_m": round(len(local) * STEP, 1), "seconds": round(float((STEP / one["speed"]).sum()), 1), "green": one["green"], **one["at"]}
    data = {
        "index": index.name, "index_sha256": package.digest(index), "first": first, "last": last, "base_enh": base.tolist(),
        "step_cm": STEP * 100, "rides": listed, "tiles": plan, "assets": assets, "far": lands,
    } | ({} if ring else {"added_for_game": "兩端的迴轉空地與空地中心 50 m 內的地形只存在於遊戲，不是實景"})
    if (ready / "bike.json").exists():  # 指針與轉向柱的位置與方向
        data |= {k: v for k, v in json.loads((ready / "bike.json").read_text()).items() if k.endswith("_cm")}
    if (ready / "cabin.json").exists():  # 可以切換的汽車駕駛座，由 cockpit.py 製作
        data["seats"] = [json.loads((ready / "cabin.json").read_text(encoding="utf-8"))]
        for file in ready.glob("cabin*.glb"):
            shutil.copyfile(file, out / "mesh" / file.name)
    kinds = [json.loads(x.read_text(encoding="utf-8")) for x in sorted(ready.glob("traffic_*.json"))]
    if kinds:  # 對向來車的車款，每種一個檔案
        data["traffic"] = kinds
    if branches:  # 遊戲中可以切換的路線，見 routes.py
        data["routes"] = list(branches.values())
    if island:  # Water 外掛的水域：中心與邊長，涵蓋小島與周圍約 3 km，更遠用外掛的遠景水面
        low, high = (f(np.array([(x["x_cm"], x["y_cm"]) for x in plan]), axis=0) for f in (np.min, np.max))
        data["sea_cm"] = [*((low + high + 100000) / 2).tolist(), 1228800]
    package.write_json(out / "plan.json", data)
    return data


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--tiles", type=Path, required=True)
    a.add_argument("--index", default="ring-0.2.0.json")
    a.add_argument("--island", type=Path, help="island.py 的輸出，改做小島")
    a.add_argument("--first")
    a.add_argument("--last")
    a.add_argument("--skip-verify", action="store_true", help="已另外核對過全部區塊時使用")
    a.add_argument("--dtm", type=Path, required=True)
    a.add_argument("--land", type=Path, required=True, help="landcover.py 的輸出")
    a.add_argument("--assets", type=Path, required=True, help="assets.py 的輸出")
    a.add_argument("out", type=Path)
    x = a.parse_args()
    done = export(x.tiles, x.tiles / x.index, x.first, x.last, x.dtm, x.out, x.land, not x.skip_verify, x.assets, x.island)
    print(json.dumps({k: v for k, v in done.items() if k not in ("tiles", "far", "assets")}, ensure_ascii=False, indent=1))
    print(len(done["tiles"]), "tiles", len(done["far"]), "far", done["assets"])
