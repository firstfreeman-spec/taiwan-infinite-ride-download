"""可以在遊戲中切換的路線：從環島公路的路口轉進真實街道，經過指定的地方再接回來。

路線只換行駛線，地圖是同一份：streets.py 鋪好路線經過的街道，export.py 為每條路線各寫一份行駛線。
兩條線在岔路口以外完全重合，所以遊戲可以在重合的地方直接換線，到路口自然轉進去。
道路位置取自 OpenStreetMap（© OpenStreetMap contributors，ODbL）。
"""

import math

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree

# 依序經過的 OSM 節點，頭尾都在環島公路上。key 用在檔名
ROUTES = {
    # 相埔路、全德國小旁的紅綠燈（940496969）、復興路。取代肚仔坪路靠海的一段
    "紅綠燈": {"key": "signal", "via": [940496702, 2406907795, 940496969, 940496554, 2406619328, 2406619339, 2406653394, 940496728]},
}
SIDE = 120.0  # 離路線多遠以內的街道也鋪出來
ROAD, TURN = 2.8, 1.7  # 路線街道的半寬，以及轉角再加寬多少。推估，不是現場實況
BEND = 4.5  # 行駛線轉彎的平滑公尺數，直角彎的半徑約 4 m
SPARE = 0.75  # 行駛線離路面邊緣至少多遠
APART = 40.0  # 路口前後多遠以外，兩條線完全相同
PACE = 0.02  # 速度差多少（公尺／秒）以內算重合


def trails(source) -> dict:
    """各路線經過的節點與座標。"""
    import island

    link, place = island.network(source)
    out = {}
    for name, one in ROUTES.items():
        seq = [one["via"][0]]
        for a, b in zip(one["via"], one["via"][1:]):
            seq += island.shortest(link, place, a, b)[1:]
        if len(seq) != len(set(seq)):
            raise ValueError(f"路線「{name}」重複經過同一點")
        out[name] = {"key": one["key"], "line": np.array([place[k] for k in seq])}
    return out


def load(rows: dict) -> dict:
    return {k: {**v, "line": np.array(v["line"])} for k, v in rows.items()}


def save(rows: dict) -> dict:
    return {k: {**v, "line": np.asarray(v["line"]).round(3).tolist()} for k, v in rows.items()}


def widen(xy: np.ndarray, half: np.ndarray, trails: list) -> np.ndarray:
    """路線經過的街道加寬，車子轉得過去。xy 為一段街道的中線，half 為原本的半寬。"""
    import streets

    for line in trails:
        if np.median(cKDTree(streets.even(line, 0.5)).query(xy)[0]) > 1.5:
            continue
        half = np.maximum(half, ROAD)
        d = np.diff(line, axis=0)
        turn = np.degrees(np.abs(np.arctan2(d[:-1, 0] * d[1:, 1] - d[:-1, 1] * d[1:, 0], (d[:-1] * d[1:]).sum(axis=1))))
        for spot, angle in zip(line[1:-1], turn):
            if angle > 30:
                half = np.maximum(half, ROAD + TURN * min(angle / 85, 1) * (1 - streets.smooth(np.hypot(*(xy - spot).T), 4, 14)))
    return half


class Paved:
    """鋪好的路面：任一點離路緣多遠、路面多高。"""

    def __init__(self, parts: list, ring):
        import streets

        self.parts, self.ring, self.smooth, self.half = np.vstack([x["p"] for x in parts]), ring, streets.smooth, streets.HALF
        self.tree = cKDTree(self.parts[:, :2])

    def margin(self, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """離路緣的距離（在路面內為正），以及往路中央的方向。"""
        far, k = self.tree.query(xy, 60)
        room = self.parts[k, 3] - far
        best = room.argmax(axis=1)
        pick = np.arange(len(xy))
        room, to = room[pick, best], self.parts[k[pick, best], :2] - xy
        away, _, j = self.ring.near(xy)
        on = self.half - away > room
        room, to = np.where(on, self.half - away, room), np.where(on[:, None], self.ring.line[j, :2] - xy, to)
        return room, to / np.maximum(np.hypot(*to.T), 1e-9)[:, None]

    def level(self, xy: np.ndarray) -> np.ndarray:
        """和 streets.Paver.z 相同的規則。"""
        far, k = self.tree.query(xy, 4)
        w = 1 / np.maximum(far, 0.05) ** 2
        z = (self.parts[k, 2] * w).sum(axis=1) / w.sum(axis=1)
        away, base, _ = self.ring.near(xy)
        return z + (base - z) * (1 - self.smooth(away, self.half, 8.0))


def centre(line: np.ndarray, parts: list) -> np.ndarray:
    """路線街道的中線與半寬。line 為地圖上的折線。"""
    import streets

    q = streets.even(line, 0.5)
    p = np.vstack([x["p"] for x in parts])
    far, k = cKDTree(p[:, :2]).query(q)
    near = far < 1.5
    s = np.arange(len(q))
    half = np.interp(s, s[near], p[k[near], 3])
    return np.column_stack([gaussian_filter1d(q, 3, axis=0, mode="nearest"), np.minimum(half, 3.5)])


def lane(main: np.ndarray, street: np.ndarray, paved: Paved, offset: float) -> tuple[np.ndarray, int, int]:
    """離開環島公路、走完街道再接回的行駛線。main 為環島的行駛線（東、北、高，每 0.5 m 一點），street 為順著行進方向的中線與半寬。

    回傳中間那一段，以及它取代 main 的哪一段（不含頭尾）。靠右行駛，轉角在路面範圍內盡量放寬。"""
    n, tree = len(main), cKDTree(main[:, :2])
    a, b = (int(tree.query(street[k, :2])[1]) for k in (0, -1))
    room = round(APART / 0.5)
    if not room < a < b < n - room:
        raise ValueError("路線的岔路口離起點太近，或方向相反")
    d = np.gradient(gaussian_filter1d(street[:, :2], 4, axis=0, mode="nearest"), axis=0)
    d /= np.hypot(*d.T)[:, None]
    keep = np.minimum(offset, street[:, 2] / 2)
    goal = street[:, :2] + np.column_stack([d[:, 1], -d[:, 0]]) * keep[:, None]
    goal = np.vstack([main[a - room : a - 5, :2], goal[5:-5], main[b + 6 : b + room + 1, :2]])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(goal, axis=0).T))])
    at = np.linspace(0, s[-1], round(s[-1] / 0.5) + 1)
    goal = np.column_stack([np.interp(at, s, goal[:, k]) for k in (0, 1)])
    hold = np.clip((np.minimum(at, at[-1] - at) - 2) / 10, 0, 1)[:, None]  # 頭尾不動
    p = goal + (gaussian_filter1d(goal, BEND / 0.5, axis=0, mode="nearest") - goal) * hold
    for _ in range(40):  # 太靠近路緣的地方推回路面內，再磨順
        gap, to = paved.margin(p)
        if gap.min() > SPARE - 0.05:
            break
        p = p + to * np.maximum(SPARE - gap, 0)[:, None] * hold
        p = p + (gaussian_filter1d(p, 2, axis=0, mode="nearest") - p) * hold
    near = tree.query(p)[0]
    z = paved.level(p)
    w = np.clip(near / 1.0, 0, 1)  # 還在環島公路的行駛線上時，用它自己的高度
    z = z * w + main[tree.query(p)[1], 2] * (1 - w)
    z = z + (gaussian_filter1d(z, 4, mode="nearest") - z) * hold[:, 0]
    return np.column_stack([p, z]), a - room, b + room


def join(main: np.ndarray, middle: np.ndarray, a: int, b: int) -> tuple[np.ndarray, int]:
    """換掉 main 的第 a 到 b 點，接成一圈。其餘的點原封不動，遊戲換線時才完全重合。回傳新的線，以及 b 之後的點往後移了幾點。"""
    import export

    middle = np.vstack([main[a - 1], middle, main[b + 1]])
    count = round(export.mileage(middle)[-1] / export.STEP)
    s = export.mileage(middle)
    at = np.linspace(0, s[-1], count + 1)[1:-1]
    middle = np.column_stack([np.interp(at, s, middle[:, k]) for k in range(3)])
    return np.vstack([main[:a], middle, main[b + 1 :]]), len(middle) - (b + 1 - a)


def overlap(fast: np.ndarray, quick: np.ndarray, a: int, b: int, shift: int) -> dict:
    """兩條線從哪裡分開、從哪裡重合，單位與遊戲相同：第幾點乘 50 公分。fast、quick 為兩條線各點的速度。

    重合的意思是位置和速度都相同。路口前要減速、出路口要加速，所以比真正的岔路口更早分開、更晚重合。"""
    first = np.abs(quick[:a] - fast[:a]) < PACE
    last = np.abs(quick[b + 1 + shift :] - fast[b + 1 :]) < PACE
    leave = a - 1 if first.all() else int(first.argmin()) - 1
    back = b + 1 if last.all() else b + 1 + len(last) - int(last[::-1].argmin())
    if leave < 200 or back > len(fast) - 200:
        raise ValueError("兩條路線重合的地方太短")
    return {"leave_cm": leave * 50.0, "out_cm": leave * 50.0, "join_cm": back * 50.0, "back_cm": (back + shift) * 50.0}


def green(line: np.ndarray, marks: list) -> str:
    """經過紅綠燈時，要哪一個方向亮綠燈：A 為 crossing.py 標 go 的那一組，另一組為 B。"""
    signals = [x for x in marks if x["kind"] == "signal"]
    if not signals:
        return "A"
    middle = np.mean([x["at"] for x in signals], axis=0)
    k = int(np.hypot(*(line[:, :2] - middle).T).argmin())
    ahead = line[k - 24, :2] - line[k - 40, :2]  # 進路口之前的方向
    face = np.array(next(x["face"] for x in signals if x["go"]))
    return "A" if abs(ahead @ face) > 0.7 * np.hypot(*ahead) else "B"


def build(isle: dict, parts: list, ring, rides: dict, corner: float) -> dict:
    """每條路線、每個方向的行駛線、速度與換線的位置。rides 為環島的兩個方向，corner 為靠右的距離。"""
    import export

    paved, out = Paved(parts, ring), {}
    for name, one in load(isle.get("routes", {})).items():
        street = centre(one["line"], parts)
        for way, (main, fast) in rides.items():
            tree = cKDTree(main[:, :2])
            along = street if tree.query(street[0, :2])[1] < tree.query(street[-1, :2])[1] else street[::-1]
            middle, a, b = lane(main, along, paved, corner)
            line, shift = join(main, middle, a, b)
            speed = export.pace(line)
            out[name, way] = {"key": one["key"], "line": line, "speed": speed, "green": green(line, isle.get("marks", [])), "at": overlap(fast, speed, a, b, shift)}
    return out


def heights(xy: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """各點正下方路面的高度，重疊時取最高的。沒有路面的地方為 nan。faces 為 [面, 3, 東北高]。"""
    out = np.full(len(xy), np.nan)
    if not len(faces):
        return out
    low, high = faces[:, :, :2].min(axis=1), faces[:, :, :2].max(axis=1)
    reach = float(np.hypot(*(high - low).T).max()) / 2 + 0.01
    for k, near in enumerate(cKDTree((low + high) / 2).query_ball_point(xy, reach)):
        a, b, c = (faces[near][:, j] for j in range(3))
        d = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])
        d = np.where(np.abs(d) < 1e-9, np.inf, d)
        u = ((xy[k, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (c[:, 0] - a[:, 0]) * (xy[k, 1] - a[:, 1])) / d
        v = ((b[:, 0] - a[:, 0]) * (xy[k, 1] - a[:, 1]) - (xy[k, 0] - a[:, 0]) * (b[:, 1] - a[:, 1])) / d
        on = (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & np.isfinite(d)
        if on.any():
            out[k] = (a[:, 2] + u * (b[:, 2] - a[:, 2]) + v * (c[:, 2] - a[:, 2]))[on].max()
    return out


def settle(built: dict, rides: dict, rows: dict, side: tuple, paving: tuple) -> int:
    """行駛線的高度對準鋪好的路面，並把岔路口轉角沒鋪到的三角地補上。rows 為各格的路面，補的部分直接加進去。回傳補了幾處。"""
    import export
    import streets

    size, asphalt = export.SIZE, paving[0]
    names = {"tw121_{}_{}".format(*q) for one in built.values() for q in {tuple(v) for v in np.floor(one["line"][:, :2] / size).astype(int)}} & rows.keys()
    count, faces, cuts = 0, {}, []
    for (_, way), one in built.items():
        line = one["line"]
        away = cKDTree(rides[way][0][:, :2]).query(line[:, :2])[0]
        pick = np.flatnonzero(away > 0.05)
        cuts.append((one, line, away, pick))
    for name in names:
        west, south = (int(v) * size for v in name.split("_")[1:])
        if not any(((c[1][c[3], :2] > [west - 5, south - 5]) & (c[1][c[3], :2] < [west + size + 5, south + size + 5])).all(axis=1).any() for c in cuts):
            continue
        paver = streets.Paver(side[0], side[1], name, side[2])
        for street in side[0]:
            paver.street(street, *paving)
        pieces = rows[name].get(asphalt, []) + paver.rows.get(asphalt, [])
        faces[name] = np.concatenate([np.asarray(p, float)[np.asarray(k).reshape(-1, 3)] for p, _, k in pieces])
    faces = np.concatenate(list(faces.values())) if faces else np.empty((0, 3, 3))
    for one, line, away, pick in cuts:
        near = faces[(np.abs(faces[:, 0, :2] - line[pick, :2].mean(axis=0)) < np.ptp(line[pick, :2], axis=0) + 20).all(axis=1)]
        z = heights(line[pick, :2], near)
        good = np.isfinite(z)
        z = gaussian_filter1d(np.interp(pick, pick[good], z[good]) - export.LIFT, 2, mode="nearest")
        w = np.clip((away[pick] - 0.05) / 0.6, 0, 1)
        line[pick, 2] += (z - line[pick, 2]) * w
        # 岔路口：沿行駛線兩側 1.6 m，路面缺了的地方補一片
        d = np.gradient(line[:, :2], axis=0)
        d /= np.hypot(*d.T)[:, None]
        right = np.column_stack([d[:, 1], -d[:, 0]])
        fork = pick[side[1].near(line[pick, :2])[0] < 16]
        for run in np.split(fork, np.flatnonzero(np.diff(fork) > 1) + 1):
            across = np.linspace(-1.6, 1.6, 9)
            grid = line[run][:, None, :2] + right[run][:, None] * across[None, :, None]
            under = heights(grid.reshape(-1, 2), near).reshape(len(run), 9)
            bare = ~np.isfinite(under)
            if not bare.any():
                continue
            count += 1
            # 有路面的地方藏在下面，缺的地方由四周的高度接過去
            i, j = np.nonzero(~bare)
            k = cKDTree(np.column_stack([i, j])).query(np.column_stack(np.nonzero(bare)), 6)
            weight = 1 / np.maximum(k[0], 0.5) ** 2
            full = under.copy()
            full[bare] = (under[i[k[1]], j[k[1]]] * weight).sum(axis=1) / weight.sum(axis=1)
            full = np.where(bare, full - 0.004, full - 0.03)
            use = np.array([[bare[a : a + 2, b : b + 2].any() for b in range(8)] for a in range(len(run) - 1)])
            spot = np.concatenate([grid, full[..., None]], axis=-1)
            for a, b in np.argwhere(use):
                q = np.stack([spot[a, b], spot[a, b + 1], spot[a + 1, b], spot[a + 1, b + 1]])
                tile = "tw121_{}_{}".format(*np.floor(q[:, :2].mean(axis=0) / size).astype(int))
                rows[tile].setdefault(asphalt, []).append((q, q[:, :2] - np.floor(q[0, :2] / 100) * 100, np.array([0, 1, 3, 0, 3, 2])))
    return count


class Along:
    """路線街道兩側擺電桿、路燈與停車用的參考資料，寫法同 scenery.Guide 的 ways。"""

    def __init__(self, isle: dict, parts: list, ring, guide):
        self.town, self.tree, self.ways, self.half = guide.town, guide.tree, [], []
        paved = Paved(parts, ring)
        for one in load(isle.get("routes", {})).values():
            street = centre(one["line"], parts)[::4]  # 每 2 m 一點
            street = street[ring.near(street[:, :2])[0] > 14]  # 路口附近留給環島公路
            for p in (street, street[::-1]):
                d = np.gradient(p[:, :2], axis=0)
                d /= np.hypot(*d.T)[:, None]
                none = np.zeros(len(p), bool)
                self.ways.append({"p": np.column_stack([p[:, :2], paved.level(p[:, :2])]), "right": np.column_stack([d[:, 1], -d[:, 0]]), "s": np.arange(len(p)) * 2.0, "bridge": none, "tunnel": none})
                self.half.append(float(np.median(p[:, 2])))


def sides(isle: dict, ring):
    """判斷房屋離路多近用的線：環島公路加上各路線。寫法同 streets.Ring。"""
    import streets

    lines = [streets.even(x["line"], 0.5) for x in load(isle.get("routes", {})).values()]
    if not lines:
        return ring
    out = object.__new__(streets.Ring)
    flat = [np.column_stack([p, np.zeros(len(p))]) for p in lines]
    out.line = np.vstack([ring.line, *flat])
    out.ahead = np.vstack([ring.ahead, *(d / np.hypot(*d.T)[:, None] for d in (np.gradient(p, axis=0) for p in lines))])
    out.tree = cKDTree(out.line[:, :2])
    return out
