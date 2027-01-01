"""房屋前的雜物：盆栽、塑膠椅、保麗龍箱、瓦斯桶、水桶、籃子與三角錐。

負責人的行車影片裡，騎樓與牆腳幾乎都放著東西。放了什麼、放在哪裡沒有資料，是推估；每次結果相同。
目前只放在市區樣本路段（SAMPLE），量過顯示卡時間再決定要不要推到全島。
由 facades.py 在攤位之後呼叫 place，記在 island.json 的 marks（kind 為 clutter）；畫在各格的房屋模型裡，export.py 讓停車避開。
"""

import math

import numpy as np
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

import facades
import stalls
import streets
import town

# 順時針里程 600 到 900 公尺，每 50 公尺一點（EPSG:3826）。用座標而不是里程，兩個方向與切換路線都適用
SAMPLE = np.array([(186868.3, 2472321.6), (186896.8, 2472280.7), (186912.0, 2472233.4), (186916.8, 2472184.0), (186916.2, 2472134.1), (186940.5, 2472091.9), (186960.4, 2472046.5)])
REACH = 32.0  # 離這條線多近算樣本路段
DEEP = 0.56  # 一堆雜物離牆多深
GAP = 0.35  # 離路緣至少多遠
FORMS = {"pots": 5.0, "seats": 1.6, "boxes": 2.0, "gas": 1.2, "buckets": 1.4, "cones": 0.8}

LEAVES = [town.look("Leaf_" + k, c, 0.75) for k, c in (("deep", (0.030, 0.085, 0.022)), ("light", (0.085, 0.160, 0.035)), ("dry", (0.170, 0.150, 0.060)))]
POTS = [town.look("Pot_" + k, c, 0.85) for k, c in (("clay", (0.30, 0.105, 0.050)), ("grey", (0.24, 0.24, 0.23)), ("black", (0.030, 0.030, 0.032)))]
RED, BLUE = town.look("Goods_red", (0.45, 0.04, 0.03), 0.7), town.look("Goods_cyan", (0.05, 0.33, 0.42), 0.7)
WHITE, STEEL, SOIL = stalls.FOAM, stalls.STEEL, town.look("Dark", town.DARK)
CONE = town.look("Pot_cone", (0.62, 0.115, 0.020), 0.7)


def inside(xy) -> np.ndarray:
    """點在不在樣本路段。"""
    xy = np.atleast_2d(np.asarray(xy, float))
    near = np.full(len(xy), np.inf)
    for a, c in zip(SAMPLE, SAMPLE[1:]):
        t = np.clip((xy - a) @ (c - a) / ((c - a) @ (c - a)), 0, 1)
        near = np.minimum(near, np.hypot(*(xy - a - t[:, None] * (c - a)).T))
    return near < REACH


def place(isle: dict, ring, roof: np.ndarray, street: np.ndarray, h: np.ndarray, corner) -> list[dict]:
    """決定雜物的位置：靠著面向公路的牆，在每戶的邊上，不擋門口。roof、street、h 以 [北, 東] 排列，每公尺一點。"""
    pick = lambda grid, q: map_coordinates(grid, (q - corner).T[::-1], order=1, mode="nearest")
    roof, street = roof.astype("f4"), street.astype("f4")
    out, taken = [], [stalls.spots(x["at"], x["face"], *x["size"]) for x in isle.get("marks", ()) if x["kind"] == "stall"]
    lots = np.array(list(FORMS.values())) / sum(FORMS.values())
    for one in isle["houses"]:
        if not one.get("close") or one["temple"] or not inside(one["middle"])[0]:
            continue
        walls = {k: (i, u, o) for k, i, u, _, o in facades.sides(np.array(one["p"]))}
        rng = facades.dice(one, 9)
        for x in facades.layout(one):
            long, room = x["x1"] - x["x0"], one["rooms"][x["k"]]
            roll = rng.random(4)
            if not x["face"] or long < 2.4 or room < DEEP + GAP + 0.1 or room > 14:
                continue
            i, u, o = walls[x["k"]]
            for n, chance in enumerate((0.85, 0.40)):  # 門開在另一側，這一側是鐵捲門或牆
                wide = 0.7 + 0.7 * roll[2 + n]
                at = i + u * (x["x1"] - 0.25 - wide / 2 - 1.45 * n) + o * (DEEP / 2 + 0.10)
                if roll[n] > chance or x["x1"] - 0.25 - wide - 1.45 * n < x["x0"] + 0.55 * long:
                    continue
                q = stalls.spots(at, o, wide, DEEP, 0.25)
                z = pick(h, q)
                if ring.tree.query(q)[0].min() < streets.HALF + GAP or pick(roof, at[None] + o * 0.6)[0] > 0.5 or pick(street, q).max() > 60 or np.ptp(z) > 0.25 or z.min() < 1.2:
                    continue
                if taken and cKDTree(np.vstack(taken)).query(q)[0].min() < 0.5:
                    continue
                out.append({"kind": "clutter", "form": list(FORMS)[int(rng.choice(len(FORMS), p=lots))], "at": at.round(3).tolist(), "face": o.round(5).tolist(), "size": [round(wide, 3), DEEP], "seed": int(rng.integers(1 << 30))})
                taken.append(q)
    return out


def tube(s, look, x, d, rows, sides=8, lid=None):
    """直立的圓筒。rows 為由下到上的 (半徑, 高度)。"""
    turn = np.arange(sides + 1) * math.tau / sides
    for (r0, y0), (r1, y1) in zip(rows, rows[1:]):
        for a, c in zip(turn, turn[1:]):
            s.b.quad(look, *(s.at(x + r * math.sin(t), y, d + r * math.cos(t)) for r, y, t in ((r0, y0, a), (r0, y0, c), (r1, y1, c), (r1, y1, a))))
    r, y = rows[-1]
    for a, c in zip(turn, turn[1:]):
        s.b.tri(lid or look, s.at(x, y, d), s.at(x + r * math.sin(a), y, d + r * math.cos(a)), s.at(x + r * math.sin(c), y, d + r * math.cos(c)))


def plant(s, rng, x, d, r, foot):
    """一盆植物：往外彎的長葉子，每片兩段。"""
    tall = r * float(rng.uniform(1.3, 2.0))
    tube(s, POTS[int(rng.choice(3, p=(0.5, 0.3, 0.2)))], x, d, [(r * 0.72, foot), (r, tall)], lid=SOIL)
    look, count = LEAVES[int(rng.choice(3, p=(0.55, 0.38, 0.07)))], int(rng.integers(16, 26))
    reach, high = r * float(rng.uniform(1.3, 2.1)), float(rng.uniform(0.25, 0.9))
    for k in range(count):
        a = 2.4 * k + float(rng.uniform(-0.3, 0.3))
        root = high * 0.6 * k / count  # 高的植物，葉子由莖的不同高度長出
        out, across, size = (math.sin(a), math.cos(a)), (math.cos(a), -math.sin(a)), float(rng.uniform(0.6, 1.0))
        wide = 0.14 * reach + 0.018
        at = lambda far, y, w: s.at(x + out[0] * far + across[0] * w, y, d + out[1] * far + across[1] * w)
        far, top = min(reach * size * 0.55, 0.9 * r), tall + root + (high - root) * size
        end = min(reach * size, DEEP / 2 - 0.02 - abs(d))  # 不伸進牆裡，也不超出佔地
        end = max(end, far * 0.6)
        s.b.quad(look, at(0.01, tall + root - 0.02, -wide / 3), at(0.01, tall + root - 0.02, wide / 3), at(min(far, end), top, wide), at(min(far, end), top, -wide))
        s.b.tri(look, at(min(far, end), top, -wide), at(min(far, end), top, wide), at(end, top - (top - tall - root) * (0.45 if k % 3 else -0.1), 0))


def draw(b, mark: dict, ground, spot):
    import landmarks

    rng, xy = np.random.default_rng(mark["seed"]), np.array(mark["at"])
    z = ground(stalls.spots(xy, mark["face"], *mark["size"]))
    level = float(np.median(z))
    s, foot, half = landmarks.Stand(b, spot, xy, mark["face"], level), float(z.min()) - level - 0.03, mark["size"][0] / 2
    pick = lambda *q: q[int(rng.integers(len(q)))]
    form, x = mark["form"], -half
    while True:
        if form == "pots":
            r = float(rng.uniform(0.11, 0.20))
            if x + 2 * r > half:
                break
            plant(s, rng, x + r, float(rng.uniform(-0.05, 0.05)), r, foot)
            x += 2 * r + 0.05
        elif form == "seats":  # 紅色或藍色塑膠椅，偶爾疊起來
            if x + 0.32 > half:
                break
            look = pick(RED, RED, BLUE)
            for k in range(int(rng.integers(1, 5))):
                s.block(look, x + 0.02, x + 0.30, 0.40 + 0.05 * k, 0.43 + 0.05 * k, -0.14, 0.14)
            for a in (x + 0.02, x + 0.26):
                for d in (-0.14, 0.10):
                    s.block(look, a, a + 0.04, foot, 0.40, d, d + 0.04)
            x += 0.42
        elif form == "boxes":  # 保麗龍箱與籃子
            w = float(rng.uniform(0.36, 0.52))
            if x + w > half:
                break
            y, look = foot, pick(WHITE, WHITE, BLUE, RED)
            for k in range(int(rng.integers(1, 4))):
                high = float(rng.uniform(0.22, 0.32))
                s.block(look, x, x + w, y, y + high, -0.17, 0.17)
                s.block(look, x - 0.01, x + w + 0.01, y + high - 0.04, y + high, -0.18, 0.18)
                y += high + 0.005
            x += w + 0.06
        elif form == "gas":  # 灰色瓦斯桶
            if x + 0.36 > half:
                break
            tube(s, STEEL, x + 0.17, 0, [(0.15, foot), (0.165, 0.08), (0.165, 0.62), (0.12, 0.72), (0.12, 0.84)], 10)
            x += 0.40
        elif form == "buckets":
            r = float(rng.uniform(0.13, 0.19))
            if x + 2 * r > half:
                break
            tube(s, pick(BLUE, RED, WHITE, POTS[1]), x + r, 0, [(r * 0.8, foot), (r, 2.1 * r)], 10, SOIL)
            x += 2 * r + 0.07
        else:  # 三角錐
            if x + 0.36 > half:
                break
            s.block(CONE, x, x + 0.34, foot, 0.04, -0.17, 0.17)
            tube(s, CONE, x + 0.17, 0, [(0.13, 0.04), (0.092, 0.26)])
            tube(s, WHITE, x + 0.17, 0, [(0.092, 0.26), (0.062, 0.44)])
            tube(s, CONE, x + 0.17, 0, [(0.062, 0.44), (0.025, 0.68)])
            x += 0.55
