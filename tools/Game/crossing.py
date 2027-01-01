"""紅綠燈：依 OpenStreetMap 的 highway=traffic_signals 節點與接到該點的道路，在路口立桿。

桿的樣式照 2025 年 4 月 TVBS 報導的現場照片：灰色桿、離地約 1 到 2 m 漆一段斜的黃黑條紋、橫臂上前後各一組橫排三燈，桿身有直排兩燈的行人號誌。
每支桿的確切位置與尺寸是推估。
綠燈與紅燈各分 A、B 兩組材質，遊戲依路線的方向決定亮哪一組（見 routes.green），直接匯入時兩組都亮。
"""

import math

import numpy as np

import landmarks
import town

ROADS = "tertiary", "unclassified", "residential", "living_street", "service", "secondary", "primary"
HALF = 4.6  # 路口處的半寬，切換路線的轉角加寬後也站在路外（見 routes.py）
GREEN, AMBER, RED = (0.02, 0.85, 0.32), (1.0, 0.42, 0.02), (1.0, 0.03, 0.015)
PAINT = 1.0, 2.05  # 黃黑條紋的下緣與上緣，由照片中桿高與桿徑的比例估的
HAZARD = town.look("Wall_signal_yellow", (0.66, 0.33, 0.015), 0.7), town.look("Wall_signal_black", (0.024, 0.024, 0.026), 0.7)  # 比電桿的新，Wall_ 開頭會用有髒污的材質
OFF = {"green": (0.010, 0.035, 0.020), "amber": (0.045, 0.025, 0.006), "red": (0.045, 0.007, 0.006)}


def corners(middle, legs: list, go) -> list[dict]:
    """legs 為由路口往外的方向。每個來車方向在對面右側立一支桿。go 為 A 組的行進方向，正反向都算。"""
    middle, legs = np.asarray(middle, float), [np.asarray(u, float) / np.hypot(*u) for u in legs]
    go, out = np.asarray(go, float) / np.hypot(*go), []
    straight = max(legs, key=lambda u: abs(u @ go))
    for u in legs:
        right = np.array([-u[1], u[0]])  # 面向路口的駕駛的右手邊
        # 斜的路口往旁邊或後面移，直到不壓在任何一條路上，取移得最少的
        spots = [(p + q, middle - u * p + right * q) for p in np.arange(HALF + 1.4, 14, 0.3) for q in np.arange(HALF + 1.4, 12, 0.3)]
        at = next(xy for _, xy in sorted(spots, key=lambda x: x[0]) if all(np.hypot(*(xy - middle - v * max((xy - middle) @ v, 0))) > HALF + 0.7 for v in legs))
        reach = (at - middle) @ right - 1.6  # 橫臂伸到來車車道上方
        out.append({"kind": "signal", "at": at.round(3).tolist(), "face": u.round(5).tolist(), "reach": round(float(min(reach, 5.5)), 2), "go": bool(abs(u @ straight) > 0.7)})
    return out


def find(source, ring) -> list[dict]:
    """地圖上所有的紅綠燈。ring 為 streets.Ring，用來決定哪個方向是綠燈。"""
    places = {x["id"]: p[0] for x, p in landmarks.dots(source) if x["tags"].get("highway") == "traffic_signals"}
    legs = {k: [] for k in places}
    for x, p in source.ways(lambda t: t.get("highway") in ROADS):
        for i, k in enumerate(x["nodes"]):
            for j in (i - 1, i + 1):
                if k in places and 0 <= j < len(p):
                    legs[k].append(p[j] - p[i])
    return [m for k, at in places.items() if len(legs[k]) > 2 for m in corners(at, legs[k], ring.ahead[int(ring.near(at)[2])])]


def lamp(s, x: float, y: float, colour, name: str, on: str, dark, size: float):
    """一顆圓燈與上方的遮光罩，面向 s 的正面。on 為 A 或 B：哪一組通行時亮，空字串為不亮。"""
    look = (f"M_Glow_Signal_{name}_{on}", colour, 0.4) if on else town.look("Lens_" + name, OFF[name], 0.25)
    ring = [(x + size * math.cos(t), y + size * math.sin(t)) for t in np.linspace(0, math.tau, 17)]
    for a, b in zip(ring, ring[1:]):
        s.b.tri(look, s.at(x, y, 0.105), s.at(*a, 0.105), s.at(*b, 0.105))
    hood = [(x + size * 1.12 * math.cos(t), y + size * 1.12 * math.sin(t)) for t in np.linspace(-0.35, math.pi + 0.35, 11)]
    for a, b in zip(hood, hood[1:]):
        q = s.at(*a, 0.1), s.at(*b, 0.1), s.at(*b, 0.34), s.at(*a, 0.34)
        s.b.quad(dark, *q[::-1])
        s.b.quad(dark, *q)


def draw(b, mark: dict, spot, z: float):
    steel, dark = town.look("Steel", town.STEEL, 0.45), town.look("Dark", town.DARK)
    front = landmarks.Stand(b, spot, mark["at"], mark["face"], z)
    back = landmarks.Stand(b, spot, mark["at"], -front.f, z)
    e, _, n = front.at(0, 0, 0)
    wide = lambda y: 0.11 - 0.03 * (y + 0.4) / 7.0  # 同一根圓柱，條紋就是柱面，不另外套一層
    low, top = PAINT
    b.tube(steel, e, n, z - 0.4, z + low, wide(-0.4), wide(low), 18)
    b.tube(None, e, n, z + low, z + top, wide(low), wide(top), 18, (0.185, 1, HAZARD))
    b.tube(steel, e, n, z + top, z + 6.6, wide(top), wide(6.6), 18)
    b.drum(steel, e, n, z + 6.59, z + 6.6, wide(6.6), wide(6.6), 18)
    far, high = mark["reach"], 5.75
    go, stop = ("A", "B") if mark["go"] else ("B", "A")
    front.block(steel, -far - 0.7, 0, high - 0.045, high + 0.045, -0.045, 0.045)
    front.block(steel, -1.3, 0, high + 0.55, high + 0.61, -0.03, 0.03)
    for s, x in ((front, -far), (back, far)):  # 前後各一組，橫排由左到右是紅、黃、綠
        s.block(dark, x - 0.62, x + 0.62, high - 0.24, high + 0.24, 0.02, 0.1)
        for off, colour, name, on in ((-0.4, RED, "red", stop), (0, AMBER, "amber", ""), (0.4, GREEN, "green", go)):
            lamp(s, x + off, high, colour, name, on, dark, 0.15)
    side = landmarks.Stand(b, spot, front.o + front.r * -0.24, -front.r, z)  # 行人號誌朝向要穿越的人
    side.block(dark, -0.17, 0.17, 2.4, 3.05, -0.08, 0.1)
    front.block(steel, -0.2, 0, 2.7, 2.75, -0.02, 0.02)
    lamp(side, 0, 2.89, RED, "red", go, dark, 0.12)
    lamp(side, 0, 2.56, GREEN, "green", stop, dark, 0.12)
