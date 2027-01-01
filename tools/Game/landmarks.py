"""小琉球的地標：涼亭、燈塔、港口燈標、有名字的岩石、景點石碑與路邊的景點指示牌，並替廟宇掛上匾額。

位置與名稱取自 OpenStreetMap（© OpenStreetMap contributors，ODbL）。外形、顏色、指示牌與石碑的位置是推估，不是現場實況。
在 streets.py 之後執行：python landmarks.py <streets.py 的輸出> --osm <xiaoliuqiu-osm.json> --ffmpeg <ffmpeg.exe> <新資料夾>
"""

import argparse
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

import streets
import town

# 路邊指示牌：OSM 的名稱、牌上的英文、有沒有石碑
SIGHTS = {
    "花瓶岩": ("Vase Rock", True), "望海亭": ("Wanghai Pavilion", False), "美人洞": ("Beauty Cave", True), "杉福生態廊道": ("Shanfu Eco Trail", False),
    "杉福漁港": ("Shanfu Harbor", False), "山豬溝": ("Shanzhu Ditch", True), "蛤板灣": ("Geban Bay", True), "烏鬼洞": ("Wugui Cave", True),
    "落日亭": ("Sunset Pavilion", False), "老鼠石": ("Mouse Rock", False), "厚石裙礁": ("Houshi Fringing Reef", True), "鱷魚岩": ("Crocodile Rock", False),
    "大福漁港": ("Dafu Harbor", False), "旭日亭": ("Sunrise Pavilion", False), "龍蝦洞": ("Lobster Cave", True), "白沙觀光港": ("Baisha Harbor", False),
}
# 岩石：各塊相對位置（公尺）、模型、大小
ROCKS = {
    "老鼠石": [(0, 0, "reef_c", 1.9), (2.6, 1.0, "reef_a", 1.2)], "紅蕃石": [(0, 0, "reef_c", 1.6), (1.4, -1.2, "reef_b", 0.8)],
    "鱷魚岩": [(0, 0, "reef_b", 2.0), (4.5, 0.8, "reef_b", 1.5), (8.0, 1.2, "reef_a", 1.1), (-3.6, 0.2, "reef_a", 1.3)],
}
BROWN, WHITE, GOLD, RED = (0.10, 0.035, 0.012), (0.75, 0.75, 0.72), (0.62, 0.36, 0.05), (0.40, 0.035, 0.02)
HALF = streets.HALF
ASIDE = 5.1  # 指示牌離路中線


def lettering(text: str, ffmpeg: Path, size: int = 48) -> dict:
    """一行字拆成長方形。box 為 (x0, x1, y0, y1)，高為 1，左下為原點；wide 為寬。"""
    font = str(streets.FONT).replace("\\", "/").replace(":", "\\:")
    wide = size * (len(text) + 1)
    raw = subprocess.run([str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", f"color=black:s={wide}x{size * 2}", "-vf", f"drawtext=fontfile='{font}':text='{text}':fontcolor=white:fontsize={size}:x=(w-tw)/2:y=(h-th)/2",
                          "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    on = np.frombuffer(raw, np.uint8).reshape(size * 2, wide) > 110
    r, c = np.flatnonzero(on.any(axis=1)), np.flatnonzero(on.any(axis=0))
    on = on[r[0] : r[-1] + 1, c[0] : c[-1] + 1]
    ratio = on.shape[1] / on.shape[0]
    return {"wide": round(ratio, 4), "box": [[round(a * ratio, 4), round(b * ratio, 4), round(y0, 4), round(y1, 4)] for a, b, y0, y1 in streets.boxes(on)]}


class Stand:
    """站在一點、面向 face 的方塊組。x 向觀看者的右邊，y 向上，d 朝觀看者。"""

    def __init__(self, b, spot, origin, face, z):
        self.b, self.spot, self.o, self.z = b, spot, np.asarray(origin, float), z
        self.f = np.asarray(face, float) / np.hypot(*face)
        self.r = np.array([-self.f[1], self.f[0]])

    def at(self, x, y, d):
        return self.spot(self.o + self.r * x + self.f * d, self.z + y)

    def panel(self, look, x0, x1, y0, y1, d):
        self.b.quad(look, self.at(x0, y0, d), self.at(x1, y0, d), self.at(x1, y1, d), self.at(x0, y1, d))

    def block(self, look, x0, x1, y0, y1, d0, d1):
        at = self.at
        self.panel(look, x0, x1, y0, y1, d1)
        for q in (((x1, y0, d0), (x0, y0, d0), (x0, y1, d0), (x1, y1, d0)), ((x0, y1, d1), (x1, y1, d1), (x1, y1, d0), (x0, y1, d0)), ((x0, y0, d0), (x1, y0, d0), (x1, y0, d1), (x0, y0, d1)),
                  ((x0, y0, d0), (x0, y0, d1), (x0, y1, d1), (x0, y1, d0)), ((x1, y0, d1), (x1, y0, d0), (x1, y1, d0), (x1, y1, d1))):
            self.b.quad(look, *(at(*p) for p in q))

    def text(self, look, words, x, y, tall, d, most=math.inf):
        """x 為中央，太寬時整行縮小。回傳字高。"""
        tall = min(tall, most / words["wide"])
        for x0, x1, y0, y1 in words["box"]:
            self.panel(look, x + (x0 - words["wide"] / 2) * tall, x + (x1 - words["wide"] / 2) * tall, y + (y0 - 0.5) * tall, y + (y1 - 0.5) * tall, d)
        return tall


def tent(s: Stand, x: float, y: float, eave: float, rise: float, look, under):
    """四角翹起的攢尖屋頂。x、y 為半寬與半深。"""
    steps, across = np.array([0, 0.12, 0.3, 0.55, 0.8, 1.0]), np.linspace(-1, 1, 9)

    def edge(t, k):
        """第 k 邊在高度 t 的一排點。"""
        lift = eave + rise * t**1.45 + 0.45 * (1 - t) ** 3 * np.abs(across) ** 4
        a, c = (1 - t) * across, np.full(9, 1 - t)
        u, v = ((a, c), (c, -a), (-a, -c), (-c, a))[k]
        return [s.at(p * x, q, r * y) for p, q, r in zip(u, lift, v)]

    for k in range(4):
        rows = [edge(t, k) for t in steps]
        for low, high in zip(rows, rows[1:]):
            for i in range(8):
                s.b.tri(look, low[i], low[i + 1], high[i + 1])
                s.b.tri(look, low[i], high[i + 1], high[i])
        drop = [(p[0], p[1] - 0.18, p[2]) for p in rows[0]]
        for i in range(8):
            s.b.quad(under, drop[i], drop[i + 1], rows[0][i + 1], rows[0][i])
    s.b.quad(under, s.at(-x, eave - 0.05, -y), s.at(x, eave - 0.05, -y), s.at(x, eave - 0.05, y), s.at(-x, eave - 0.05, y))


def pavilion(b, spot, middle, face, wide, deep, low, high):
    """涼亭：四柱、兩側長椅、翹角屋頂。low、high 為腳下最低與最高的地面。"""
    s, x, y = Stand(b, spot, middle, face, high), wide / 2, deep / 2
    stone, post, tile, wood = town.look("Concrete", town.WALLS["grey"]), town.look("Pillar", (0.36, 0.05, 0.03), 0.5), town.look("Tin_tile", (0.42, 0.13, 0.025), 0.55), town.look("Door", (0.20, 0.10, 0.05), 0.5)
    s.block(stone, -x, x, low - high - 0.5, 0.18, -y, y)
    tall, px, py = 2.7, x - 0.35, y - 0.35
    for a in (-1, 1):
        for c in (-1, 1):
            s.block(post, a * px - 0.13, a * px + 0.13, 0.18, tall, c * py - 0.13, c * py + 0.13)
        s.block(wood, a * px - 0.2, a * px + 0.2, 0.55, 0.63, -py + 0.13, py - 0.13)
        s.block(post, a * (px + 0.08) - 0.04, a * (px + 0.08) + 0.04, 0.95, 1.03, -py + 0.13, py - 0.13)
        s.block(post, a * px - 0.08, a * px + 0.08, tall - 0.3, tall, -py, py)
        s.block(post, -px, px, tall - 0.3, tall, a * py - 0.08, a * py + 0.08)
    rise = 0.5 * min(x, y) + 0.5
    tent(s, x + 0.55, y + 0.55, tall, rise, tile, wood)
    e, z, n = s.at(0, tall + rise, 0)
    b.drum(town.look("Gold", GOLD, 0.35), e, n, z - 0.12, z + 0.3, 0.2, 0.1, 8)
    b.drum(town.look("Gold", GOLD, 0.35), e, n, z + 0.3, z + 0.6, 0.13, 0.02, 8)


def plate(s: Stand, words: dict, x: float, y: float, wide: float, tall: float, d: float):
    """匾額：紅底金框金字。"""
    gold = town.look("Gold", GOLD, 0.35)
    s.block(gold, x - wide / 2 - 0.07, x + wide / 2 + 0.07, y - tall / 2 - 0.07, y + tall / 2 + 0.07, d, d + 0.08)
    s.panel(town.look("Plate", RED, 0.5), x - wide / 2, x + wide / 2, y - tall / 2, y + tall / 2, d + 0.09)
    s.text(gold, words, x, y, tall * 0.72, d + 0.1, wide * 0.92)


def board(s: Stand, mark: dict):
    """棕底白字的景點指示牌。turn 為 -1 向左、1 向右、0 直行。"""
    brown, white, steel = town.look("LitBrown", BROWN, 0.5), town.look("LitPaint", WHITE, 0.5), town.look("Steel", town.STEEL, 0.45)
    e, z, n = s.at(0, 0, -0.06)
    s.b.drum(steel, e, n, z - 0.4, z + 3.35, 0.045, 0.045, 8)
    x, y0, y1 = 1.12, 2.25, 3.25
    s.block(steel, -x, x, y0, y1, -0.03, 0)
    s.panel(white, -x + 0.02, x - 0.02, y0 + 0.02, y1 - 0.02, 0.006)
    s.panel(brown, -x + 0.05, x - 0.05, y0 + 0.05, y1 - 0.05, 0.012)
    turn, middle = mark["turn"], (y0 + y1) / 2
    hub = 0.80 if turn > 0 else -0.80
    tip = {-1: ((-1, 0), (0, -1)), 1: ((1, 0), (0, 1)), 0: ((0, 1), (-1, 0))}[turn]  # 箭頭方向與它的左手邊
    go, left = np.array(tip[0], float), np.array(tip[1], float)
    at = lambda f, l: s.at(*(np.array([hub, middle]) + go * f + left * l), 0.018)
    s.b.tri(white, at(0.2, 0), at(0.0, 0.17), at(0.0, -0.17))
    s.b.quad(white, at(-0.2, 0.06), at(-0.2, -0.06), at(0.0, -0.06), at(0.0, 0.06))
    away = -0.2 if turn > 0 else 0.2
    s.text(white, mark["name"], away, middle + 0.13, 0.42, 0.018, 1.5)
    s.text(white, mark["english"], away, middle - 0.28, 0.16, 0.018, 1.5)


def stone(s: Stand, words: dict):
    """刻紅字的景點石碑。"""
    rock, base = town.look("Stone", (0.36, 0.34, 0.30), 0.95), town.look("Concrete", town.WALLS["grey"])
    wide = 1.0 + 0.62 * words["wide"]
    s.block(base, -wide / 2 - 0.25, wide / 2 + 0.25, -0.7, 0.25, -0.45, 0.45)
    edge = [(-0.5, 0.2), (0.5, 0.2), (0.53, 0.8), (0.47, 1.35), (0.28, 1.62), (0.02, 1.72), (-0.25, 1.55), (-0.46, 1.4), (-0.54, 0.75)]
    p = [(a * wide, y) for a, y in edge]
    for d, turn in ((0.2, 1), (-0.2, -1)):
        for i in range(1, len(p) - 1):
            s.b.tri(rock, *(s.at(*q, d) for q in (p[0], p[i], p[i + 1])[::turn]))
    for a, c in zip(p, p[1:] + p[:1]):
        s.b.quad(rock, s.at(*a, 0.2), s.at(*a, -0.2), s.at(*c, -0.2), s.at(*c, 0.2))
    s.text(town.look("Letter", RED, 0.6), words, 0, 0.88, 0.62, 0.21, wide * 0.86)


def tower(b, spot, xy, z, tall, wide, paint):
    """燈塔與燈標：塔身、平台、欄杆、發光的燈室與圓頂。"""
    e, _, n = spot(np.asarray(xy, float), 0)
    body, dark, glow = town.look(*paint), town.look("Dark", town.DARK), town.look("LitWarm", town.GLASS, 0.12)
    b.drum(town.look("Concrete", town.WALLS["grey"]), e, n, min(z, 0) - 3.0, z + 0.5, wide * 1.7, wide * 1.6, 12)
    b.drum(body, e, n, z + 0.5, z + tall, wide, wide * 0.72, 16)
    b.drum(body, e, n, z + tall, z + tall + 0.2, wide * 1.1, wide * 1.1, 16)
    for a in np.linspace(0, math.tau, 13)[:-1]:
        b.drum(dark, e + wide * 1.02 * math.cos(a), n + wide * 1.02 * math.sin(a), z + tall + 0.2, z + tall + 1.1, 0.025, 0.025, 4)
    b.drum(dark, e, n, z + tall + 0.2, z + tall + 0.6, wide * 0.55, wide * 0.55, 12)
    b.drum(glow, e, n, z + tall + 0.6, z + tall + 1.6, wide * 0.5, wide * 0.5, 12)
    b.drum(dark, e, n, z + tall + 1.6, z + tall + 2.3, wide * 0.62, wide * 0.08, 12)


def flood(name: str) -> bytes:
    """照地標的燈具，朝北。flood_up 放在地上往斜上照，flood_down 掛在屋頂下往下照。"""
    b, dark, warm = town.Build(), town.look("Dark", town.DARK), town.look("LitWarm", town.GLASS, 0.12)
    if name == "flood_up":
        b.box(dark, (-0.04, -0.3, -0.04), (0.04, 0.2, 0.04))
        b.box(dark, (-0.14, 0.2, -0.1), (0.14, 0.4, 0.08))
        b.quad(warm, (0.12, 0.22, -0.105), (-0.12, 0.22, -0.105), (-0.12, 0.38, -0.105), (0.12, 0.38, -0.105))
    else:
        b.drum(dark, 0, 0, 0.0, 0.08, 0.16, 0.16, 10)
        b.drum(warm, 0, 0, -0.1, 0.0, 0.10, 0.13, 10)
    return b.pack(name)


def floods(isle: dict, marks: list, ring: streets.Ring, ground) -> dict:
    """廟宇正面、石碑與燈塔的投射燈，以及涼亭裡的吊燈。離環島路太近的廟，燈具往牆邊靠。"""
    out = {"flood_up": [], "flood_down": []}

    def up(at, aim, away):
        """away 為離被照物幾公尺。燈具大小是它的平方根，遊戲的亮度取大小的四次方，照到的亮度就都一樣。"""
        out["flood_up"].append([round(float(v), 3) for v in (*at, ground(at), math.degrees(math.atan2(aim[0], aim[1])) % 360, math.sqrt(away / 4))])

    def down(at, roof):
        out["flood_down"].append([round(float(v), 3) for v in (*at, roof, 0, 0.75)])

    for one in isle["houses"]:
        if one["temple"]:
            p = np.array(one["p"])
            a, c = p[one["front"]], p[(one["front"] + 1) % len(p)]
            long = math.dist(a, c)
            u = (c - a) / long
            o = np.array([u[1], -u[0]])
            for t in (0.5,) if long < 9 else (0.25, 0.75):
                at = lambda d: a + u * long * t + o * d
                away = next((d for d in (4.0, 3.2, 2.4, 1.6, 1.0) if ring.near(at(d))[0] > HALF + 0.7), 0.7)
                up(at(away), -o, away)
        elif one.get("pavilion"):
            p = np.array(one["p"])
            down(np.array(one["middle"]), max(float(ground(x)) for x in p) + 0.12 + 2.35)
    for x in marks:
        at = np.array(x["at"])
        if x["kind"] == "stone":
            up(at + np.array(x["face"]) * 1.9, -np.array(x["face"]), 1.5)
        elif x["kind"] == "pavilion":
            half = x["size"] / 2
            down(at, max(float(ground(at + np.array(d))) for d in ((-half, -half), (-half, half), (half, -half), (half, half), (0, 0))) + 2.35)
        elif x["kind"] == "lighthouse":
            to = ring.line[ring.near(at)[2], :2] - at
            to /= np.hypot(*to)
            up(at + to * 6, -to, 6)
    return out


def quay(b, mark: dict, ground, spot):
    """一段直立的水泥岸壁：頂面略高於碼頭鋪面，臨水面掛輪胎，隔一段一支繫船柱。"""
    face, ends, outs, caps = np.array(mark["face"]), [np.array(x) for x in mark["ends"]], [np.array(x) for x in mark["out"]], mark["caps"]
    tops = [max(float(ground(np.array([x - o * 1.2, x - o * 2.0])).max()), 0.8) + 0.05 for x, o in zip(ends, outs)]
    if (ends[1] - ends[0]) @ [face[1], -face[0]] > 0:  # 由水面看，ends[0] 在左邊
        ends, tops, outs, caps = ends[::-1], tops[::-1], outs[::-1], caps[::-1]
    concrete, lip, back = town.look("Concrete", town.WALLS["grey"]), 0.9, -1.2
    at = lambda k, d, z: spot(ends[k] + outs[k] * d, z)
    b.quad(concrete, at(0, lip, -4), at(1, lip, -4), at(1, lip, tops[1]), at(0, lip, tops[0]))
    b.quad(concrete, at(0, lip, tops[0]), at(1, lip, tops[1]), at(1, back, tops[1]), at(0, back, tops[0]))
    b.quad(concrete, at(1, back, tops[1] - 0.6), at(0, back, tops[0] - 0.6), at(0, back, tops[0]), at(1, back, tops[1]))
    for k in (0, 1):
        if caps[k]:  # 整道牆的盡頭封起來
            q = [at(k, lip, -4), at(k, back, -4), at(k, back, tops[k]), at(k, lip, tops[k])]
            b.quad(concrete, *(q if k else q[::-1]))
    if math.dist(*ends) < 2.5:
        return
    middle, top = (ends[0] + ends[1]) / 2, sum(tops) / 2
    s, rubber = Stand(b, spot, middle, face, top - 0.75), town.look("Rubber", (0.012, 0.012, 0.013), 0.9)
    a = np.linspace(0, math.tau, 13)
    big, small = ([(r * math.cos(t), r * math.sin(t)) for t in a] for r in (0.36, 0.19))
    for k in range(12):
        b.quad(rubber, s.at(*small[k], lip + 0.16), s.at(*big[k], lip + 0.16), s.at(*big[k + 1], lip + 0.16), s.at(*small[k + 1], lip + 0.16))
        b.quad(rubber, s.at(*big[k], lip + 0.16), s.at(*big[k], lip), s.at(*big[k + 1], lip), s.at(*big[k + 1], lip + 0.16))
    if round(middle[0] + middle[1]) % 3 == 0:
        x, y, z = spot(middle, top)
        iron = town.look("Iron", (0.05, 0.045, 0.04), 0.6)
        b.drum(iron, x, z, y, y + 0.32, 0.11, 0.10)
        b.drum(iron, x, z, y + 0.32, y + 0.42, 0.17, 0.17)


def draw(b, mark: dict, ground, spot):
    """畫出一個地標。ground(xy) 為地面高度。"""
    xy, kind = np.array(mark["at"]), mark["kind"]
    z = float(ground(xy[None])[0])
    if kind == "quay":
        quay(b, mark, ground, spot)
    elif kind == "sign":
        board(Stand(b, spot, xy, mark["face"], z), mark)
    elif kind == "stone":
        stone(Stand(b, spot, xy, mark["face"], z), mark["name"])
    elif kind == "signal":
        import crossing

        crossing.draw(b, mark, spot, z)
    elif kind == "pavilion":
        half = mark["size"] / 2
        around = ground(xy + np.array([(a, c) for a in (-half, 0, half) for c in (-half, 0, half)]))
        pavilion(b, spot, xy, mark["face"], mark["size"], mark["size"], float(around.min()), float(around.max()))
    elif kind == "lighthouse":
        tower(b, spot, xy, z, 8.5, 1.9, ("Wall_white", town.WALLS["white"]))
    else:
        tower(b, spot, xy, max(z, 1.4), 5.0, 0.6, ("Beacon_" + kind, {"red": (0.42, 0.03, 0.02), "green": (0.02, 0.20, 0.08)}[kind], 0.45))


def signs(ring: streets.Ring, sights: dict, free) -> list[dict]:
    """每個景點兩個方向各一面，在前方 35 到 110 m、右手邊第一個放得下的位置，都放不下時放寬到 25 到 160 m。free(xy) 為可不可以放。"""
    out, n = [], len(ring.line)
    for name, xy in sights.items():
        k = int(ring.near(xy)[2])
        for way in (1, -1):
            for back in (*range(70, 222, 6), *range(50, 321)):  # 每點 0.5 m
                j = (k - way * back) % n
                ahead = ring.ahead[j] * way
                right = np.array([ahead[1], -ahead[0]])
                at = ring.line[j, :2] + right * ASIDE
                if not free(at) or any(math.dist(at, x["at"]) < 14 for x in out):
                    continue
                here = ring.ahead[k] * way
                side = float((xy - ring.line[k, :2]) @ [here[1], -here[0]])
                out.append({"kind": "sign", "title": name, "at": at.round(3).tolist(), "face": (-ahead).round(5).tolist(), "turn": 0 if abs(side) < 7 else int(np.sign(side))})
                break
    return out


def standing(data: Path) -> np.ndarray:
    """export.py 上一次輸出裡的電桿與路燈。"""
    near = [np.array(v)[:, :2] + [int(t) * 1000 for t in f.name.split(".")[0].split("_")[1:]] for f in sorted(data.glob("*.objects.json")) for k, v in json.loads(f.read_text()).items() if k in ("pole", "pole_box", "lamp") and v]
    return np.vstack(near) if near else np.empty((0, 2))


def make(island: Path, osm: Path, out: Path, ffmpeg: Path, data: Path | None):
    import export
    import island as islet
    from tir_gis import package

    if out.exists():
        raise ValueError(f"{out} 已存在")
    isle, source = json.loads((island / "island.json").read_text("utf-8")), islet.Source(osm)
    west, south, m = islet.WEST, islet.SOUTH, islet.M
    h, roof, street = np.zeros((m, m), "f4"), np.zeros((m, m), np.uint8), np.zeros((m, m), np.uint8)
    place = lambda t: np.s_[(b := int(t.name.split("_")[2]) * 1000 - south) : b + 1001, (a := int(t.name.split("_")[1]) * 1000 - west) : a + 1001]
    tiles = sorted(island.glob("tw121_*"))
    for t in tiles:
        h[place(t)] = export._terrain(t / "terrain.tif")
        with np.load(t / "extra.npz") as f:
            roof[place(t)], street[place(t)] = f["roof"], f["street"]
    ring = streets.Ring(np.array(isle["path"]))
    points = [(x["tags"], np.array(p)[0]) for x, p in dots(source)]
    areas = [(x["tags"], p[:-1].mean(axis=0) if (p[0] == p[-1]).all() else p.mean(axis=0), p) for x, p in source.ways(lambda t: "name" in t or t.get("amenity") == "shelter")]
    called = lambda t, name: t.get("name", "").split(" ")[0].split("(")[0] == name

    # 廟宇的名字與涼亭。點落在房屋裡時，那棟就是廟
    homes = isle["houses"]
    tree, words = cKDTree([x["middle"] for x in homes]), {}
    say = lambda text: words.setdefault(text, lettering(text, ffmpeg))
    for tags, xy, *_ in areas + points:
        name = tags.get("name", "").split(" ")[0]
        if tags.get("amenity") == "place_of_worship" and name[-1:] in islet.TEMPLE and len(name) <= 10:
            far, k = tree.query(xy)
            one = homes[k]
            if far < min(one["wide"], one["deep"]) / 2 and "plate" not in one:
                one |= {"temple": True, "floors": 1, "open": False, "title": name, "plate": say(name)}
    for one in homes:  # 柱子與屋簷不伸到路上
        if one["temple"]:
            p = np.array(one["p"])
            room = min(ring.near(a + (c - a) * t)[0] for a, c in zip(p, np.roll(p, -1, axis=0)) for t in np.linspace(0, 1, 9)[:-1])
            one["porch"] = round(float(np.clip(room - HALF - 0.9, 0.3, 2.1)), 2)
    small = 0
    for tags, xy, *_ in areas:
        far, k = tree.query(xy)
        if tags.get("amenity") == "shelter" and "building" in tags and far < 1.5:
            one = homes[k]
            if max(one["wide"], one["deep"]) < 12:
                one["pavilion"], small = True, small + 1
            else:
                one |= {"open": True, "floors": 1}

    # 獨立的地標
    import crossing

    marks, pads = crossing.find(source, ring), []
    pads += [(np.array(x["at"]), 2) for x in marks]
    toward = lambda xy: (ring.line[ring.near(xy)[2], :2] - xy)
    for tags, xy in points:
        if tags.get("amenity") == "shelter" and ring.near(xy)[0] > 7 and tree.query(xy)[0] > 9:
            marks.append({"kind": "pavilion", "at": xy.round(2).tolist(), "face": toward(xy).round(3).tolist(), "size": 4.4})
            pads.append((xy, 3))
        elif tags.get("man_made") == "lighthouse" and "name" in tags:
            marks.append({"kind": "lighthouse", "at": xy.round(2).tolist()})
            pads.append((xy, 7))
        elif tags.get("man_made") in ("beacon", "lighthouse"):
            marks.append({"kind": ("red", "green")[sum(x["kind"] in ("red", "green") for x in marks) % 2], "at": xy.round(2).tolist()})
    for name, stones in ROCKS.items():
        xy = next(p for t, p in points if called(t, name))
        for a, c, model, size in stones:
            q = xy + [a, c]
            if ring.near(q)[0] > 6 + 2.6 * size:
                isle["objects"].setdefault(model, []).append([round(float(v), 3) for v in (*q, float(islet.at(h, q[None])[0]) - 0.3 * size, (a * 47 + len(name) * 31) % 360, size)])

    posts = np.empty((0, 2))
    if data:  # 已有的電桿與路燈
        posts = standing(data)
    busy = cKDTree(posts) if len(posts) else None

    def free(xy, room=1.4):
        c, r = (np.asarray(xy) - [west, south]).round().astype(int)
        cut = np.s_[r - math.ceil(room) : r + math.ceil(room) + 1, c - math.ceil(room) : c + math.ceil(room) + 1]
        level = ring.near(xy)[1]
        return not roof[cut].any() and not (street[cut] > 20).any() and abs(float(h[r, c]) - level) < 1.5 and np.ptp(h[cut]) < 1.7 and (busy is None or busy.query(xy)[0] > 1.6 + room)

    sights = {}
    for name in SIGHTS:
        found = [p for t, p in points if called(t, name) and t.get("tourism") in ("attraction", "viewpoint")] + [p for t, p, _ in areas if called(t, name)] + [p for t, p in points if called(t, name)]
        if not found:
            raise ValueError(f"找不到 {name}")
        sights[name] = found[0]
    marks += [x | {"name": say(x["title"]), "english": say(SIGHTS[x["title"]][0])} for x in signs(ring, sights, free)]
    for name, (_, carved) in SIGHTS.items():
        if carved:
            k = int(ring.near(sights[name])[2])
            for step in sorted(range(-60, 61, 4), key=abs):
                j = (k + step) % len(ring.line)
                ahead = ring.ahead[j]
                side = np.array([ahead[1], -ahead[0]])
                side = side * (np.sign((sights[name] - ring.line[j, :2]) @ side) or 1)
                at = ring.line[j, :2] + side * 6.6
                if free(at, 2.0) and all(math.dist(at, x["at"]) > 6 for x in marks):
                    marks.append({"kind": "stone", "title": name, "at": at.round(3).tolist(), "face": (-side).round(5).tolist(), "name": say(name)})
                    pads.append((at, 2))
                    break
    lights = floods(isle, marks, ring, lambda q: islet.at(h, np.asarray(q, float)[None])[0])
    isle["objects"] |= lights
    for xy, size in pads:  # 腳下不長樹
        c, r = (np.asarray(xy) - [west, south]).round().astype(int)
        roof[r - size : r + size + 1, c - size : c + size + 1] = 255
    for t in tiles:
        (out / t.name).mkdir(parents=True)
        os.link(t / "terrain.tif", out / t.name / "terrain.tif")
        with np.load(t / "extra.npz") as f:
            np.savez_compressed(out / t.name / "extra.npz", **{k: roof[place(t)] if k == "roof" else f[k] for k in f.files})
    shutil.copyfile(island / "land.npz", out / "land.npz")
    count = {}
    for x in marks:
        count[x["kind"]] = count.get(x["kind"], 0) + 1
    report = {"landmarks": count, "pavilions_from_outline": small, "temples": sum(x["temple"] for x in homes), "floods": {k: len(v) for k, v in lights.items()}, "porch_cut": sum(x.get("porch", 2.1) < 2.1 for x in homes), "temples_named": sum("plate" in x for x in homes)}
    isle["marks"], isle["report"] = isle.get("marks", []) + marks, isle["report"] | report
    package.write_json(out / "island.json", isle)
    print(json.dumps(report | {"signs": sorted({x["title"] for x in marks if x["kind"] == "sign"}), "stones": [x["title"] for x in marks if x["kind"] == "stone"], "no_sign": [k for k in SIGHTS if sum(x["kind"] == "sign" and x["title"] == k for x in marks) < 2]}, ensure_ascii=False))


def dots(source):
    from rasterio.warp import transform

    for x in source.items:
        if x["type"] == "node" and x.get("tags"):
            e, n = transform("EPSG:4326", "EPSG:3826", [x["lon"]], [x["lat"]])
            yield x, np.column_stack([e, n])


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("island", type=Path)
    a.add_argument("--osm", type=Path, required=True)
    a.add_argument("--ffmpeg", type=Path, default=Path("ffmpeg"))
    a.add_argument("--data", type=Path, help="export.py 的輸出，用來避開電桿與路燈")
    a.add_argument("out", type=Path)
    x = a.parse_args()
    make(x.island, x.osm, x.out, x.ffmpeg, x.data)
