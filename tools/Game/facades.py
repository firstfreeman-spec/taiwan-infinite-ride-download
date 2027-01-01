"""小琉球一般房屋的外觀：把長排房屋分成一戶一戶，加上陽台、鐵窗、遮雨棚、水塔與頂樓加蓋，並依真實店家的位置掛招牌。

房屋輪廓、店家位置與種類、部分屋頂顏色取自 OpenStreetMap（© OpenStreetMap contributors，ODbL）。招牌只寫種類，不用店名與商標。
房屋類別參考小琉球的環島影片與公開授權的照片，看過後自行建模，沒有描摹或取用影像：
一排房屋每戶各自高低，有橫條窗老街屋、深色磁磚樓、紅磚樓、彩色窄透天、水泥牆、鐵皮包覆、直條欄板、現代民宿；
獨棟有三合院、閩式洋樓、浪板屋、鐵皮頂平房、小磁磚平房、公家機關樓、紅瓦老厝、白牆藍邊與粉彩民宿。
樓層、每戶的寬度、外牆與門窗的樣子，以及哪一棟是哪一種，都是推估，不是現場實況。
在 landmarks.py 之後執行：python facades.py <landmarks.py 的輸出> --osm <xiaoliuqiu-osm.json> <新資料夾>
招牌與磁磚的貼圖用 python facades.py --pictures <ffmpeg.exe> 重做。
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

CLOSE = 70.0  # 離環島公路多遠以內做出細節
HALF = streets.HALF
# 名稱：顏色、比重。TILE 開頭的貼小磁磚
PAINT = {
    "Wall_white": ((0.66, 0.66, 0.63), 5), "Wall_ivory": ((0.63, 0.59, 0.50), 5), "Wall_sand": ((0.52, 0.46, 0.36), 1), "Wall_ash": ((0.47, 0.47, 0.45), 1.6), "Wall_sky": ((0.38, 0.52, 0.60), 2.6),
    "Wall_mint": ((0.45, 0.57, 0.50), 2.0), "Wall_peach": ((0.62, 0.45, 0.34), 1.8), "Wall_lemon": ((0.64, 0.55, 0.28), 1.6), "Wall_sea": ((0.07, 0.24, 0.44), 1.1),
    "Wall_lilac": ((0.44, 0.34, 0.55), 1.0), "Wall_tile_white": ((0.60, 0.60, 0.58), 4), "Wall_tile_beige": ((0.54, 0.47, 0.36), 4), "Wall_tile_pink": ((0.50, 0.37, 0.32), 1.6), "Wall_tile_grey": ((0.34, 0.34, 0.33), 0.8), "Wall_tile_brick": ((0.30, 0.13, 0.085), 1.2),
}
ROOFS = {"white": (0.62, 0.62, 0.60), "lightblue": (0.26, 0.42, 0.52), "blue": (0.05, 0.13, 0.30), "brown": (0.20, 0.10, 0.06), "grey": (0.30, 0.30, 0.30), "#c5afd6": (0.50, 0.38, 0.62)}
# 招牌：文字、底色、字色。前 16 個供街屋模型使用，次序不可更動
BOARDS = [
    ("早餐店", "f6c431", "b3201a"), ("五金行", "1d4f9c", "ffffff"), ("麵店", "b3201a", "fff2c4"), ("西藥局", "ffffff", "13703b"), ("水電行", "f4f1e4", "1d4f9c"), ("飲料", "f08a24", "ffffff"), ("理髮廳", "ffffff", "b3201a"), ("便當", "f6c431", "30302c"),
    ("機車行", "13703b", "ffffff"), ("檳榔", "ffffff", "13703b"), ("文具行", "2c7fb8", "ffffff"), ("眼鏡行", "ffffff", "1d3f8c"), ("洗衣店", "dff0f7", "1d4f9c"), ("牙醫診所", "ffffff", "1b8a7a"), ("雜貨店", "a9301f", "fff2c4"), ("鐘錶行", "2a2a30", "f0d27a"),
    ("民宿", "f2ede0", "20506e"), ("海景民宿", "1f6f94", "ffffff"), ("旅店", "33302c", "e8d9b0"), ("渡假村", "2f7a63", "ffffff"), ("背包客棧", "e9b84a", "2f2a24"), ("機車出租", "d8352a", "ffffff"), ("浮潛", "1479b8", "ffe45c"), ("潛水", "0e4a7a", "ffffff"),
    ("海鮮餐廳", "b3201a", "ffe9a8"), ("小吃部", "f4e3b2", "a02a1c"), ("冰品", "bfe6ef", "1d5f8c"), ("咖啡", "3a2a20", "f0e2c8"), ("燒烤", "2a2422", "f08a24"), ("麻花捲", "f0b030", "7a2416"), ("伴手禮", "c8402c", "fff2c4"), ("生鮮超市", "2f8f46", "ffffff"),
    ("便利商店", "f7f7f2", "c8501e"), ("素食", "e9f0d8", "2f6f34"), ("餐廳", "7a2a1e", "fff2dc"), ("香腸", "b8301f", "ffe45c"), ("小酒館", "24303a", "e8b860"), ("服飾", "f2ede6", "50483e"), ("書店", "dfe8e2", "30524a"), ("電動車出租", "2a9a6a", "ffffff"),
    ("鄉公所", "e8e6de", "2a3a54"), ("郵局", "1f7a4a", "ffffff"), ("派出所", "20407a", "ffffff"), ("衛生所", "ffffff", "20805a"), ("農會", "f2f0e4", "2f7a3a"), ("圖書館", "e8e2d4", "5a3a24"), ("活動中心", "e6e6e0", "7a2a24"), ("售票處", "1f5fa0", "ffffff"),
]
BOARD = {x[0]: k for k, x in enumerate(BOARDS)}
ROWS = 16  # 招牌貼圖的列數，最後四列放圓形招牌
# 圓形招牌：文字、底色、字色。貼圖中每格 256 × 256
ROUNDS = [("飲料", "f4f1e4", "8a2a1c"), ("冰品", "e8f6fb", "1b6fa8"), ("咖啡", "2a211c", "f0dcb4"), ("民宿", "ffffff", "1f5fa0"), ("浮潛", "1580a8", "ffffff"), ("海鮮", "c22a22", "ffffff"), ("麻花", "f2c94a", "7a2a18"), ("伴手", "b3201a", "fff2c4"),
          ("燒烤", "1f1f22", "f08a24"), ("小吃", "f6e2b0", "a02a1c"), ("早餐", "f6c431", "7a2418"), ("潛水", "0f3f6e", "ffffff"), ("租車", "13703b", "ffffff"), ("麵", "a9301f", "fff2c4"), ("酒", "2b1d3a", "f2d27a"), ("香腸", "ffffff", "b3201a")]
ROUND = {"飲料": 0, "冰品": 1, "咖啡": 2, "民宿": 3, "海景民宿": 3, "旅店": 3, "背包客棧": 3, "浮潛": 4, "潛水": 11, "海鮮餐廳": 5, "麻花捲": 6, "伴手禮": 7, "燒烤": 8, "小吃部": 9, "餐廳": 9, "早餐店": 10, "機車出租": 12, "電動車出租": 12, "麵店": 13, "小酒館": 14, "香腸": 15}
# 沒有店名資料、只是推估為店面的，依島上常見的行業挑
COMMON = {"民宿": 6, "機車出租": 3, "小吃部": 3, "飲料": 2, "早餐店": 2, "海鮮餐廳": 2, "浮潛": 2, "伴手禮": 2, "雜貨店": 1.5, "冰品": 1.5, "麵店": 1.5, "便當": 1, "檳榔": 0.6, "理髮廳": 0.6, "機車行": 0.8, "水電行": 0.5, "電動車出租": 1}
LODGING = "民宿", "海景民宿", "旅店", "背包客棧", "渡假村"
PUBLIC = "鄉公所", "郵局", "派出所", "衛生所", "農會", "圖書館", "活動中心", "售票處"


def trade(tags: dict) -> str | None:
    """由 OSM 的標籤決定招牌寫什麼。不是店家時回傳 None。"""
    get, name = tags.get, tags.get("name", "")
    shop, food, stay = get("shop"), get("amenity"), get("tourism")
    if shop:
        return {"convenience": "便利商店", "supermarket": "生鮮超市", "beverages": "飲料", "tea": "飲料", "butcher": "香腸", "confectionery": "麻花捲", "pastry": "麻花捲", "bakery": "麻花捲", "gift": "伴手禮", "yes": "伴手禮",
                "motorcycle": "機車出租", "outdoor": "浮潛", "sports": "浮潛", "scuba_diving": "浮潛", "books": "書店", "clothes": "服飾", "ticket": "售票處"}.get(shop)
    if food in ("restaurant", "fast_food"):
        for word, board in (("早餐", "早餐店"), ("麵", "麵店"), ("素", "素食"), ("海鮮", "海鮮餐廳"), ("燒", "燒烤"), ("食堂", "小吃部"), ("小吃", "小吃部")):
            if word in name:
                return board
        return "海鮮餐廳" if get("cuisine") == "seafood" else "餐廳"
    if food:
        found = {"cafe": "咖啡", "bar": "小酒館", "ice_cream": "冰品", "dive_centre": "潛水", "pharmacy": "西藥局", "motorcycle_rental": "機車出租", "townhall": "鄉公所", "post_office": "郵局", "police": "派出所", "clinic": "衛生所",
                 "bank": "農會", "library": "圖書館", "community_centre": "活動中心"}.get(food)
        if found:
            return found
    if stay in ("hotel", "hostel", "guest_house", "apartment"):
        return "渡假村" if "渡假" in name else "海景民宿" if "海景" in name else "旅店" if "旅店" in name or "旅館" in name else "背包客棧" if "背包" in name else "民宿"
    return "麻花捲" if get("craft") == "confectionery" else None


def sides(p: np.ndarray):
    """各面牆的起點、方向、長度與向外的方向。輪廓為逆時針。"""
    for k, (i, j) in enumerate(zip(p, np.roll(p, -1, axis=0))):
        long = math.dist(i, j)
        if long >= 0.05:
            u = (j - i) / long
            yield k, i, u, long, np.array([u[1], -u[0]])


def dice(one: dict, more: int = 0):
    return np.random.default_rng([int(v * 10000) for v in one["roll"]] + [more])


def cut(one: dict):
    """一排房屋的方向，與每戶分界在這個方向上的位置。"""
    p, rng = np.array(one["p"]), dice(one)
    walls = list(sides(p))
    along = next(u for k, _, u, _, _ in walls if k == one["front"])
    s = p @ along
    span, across = np.ptp(s), np.ptp(p @ np.array([along[1], -along[0]]))
    row = span >= 9.0 and across >= 5 and not one.get("whole") and not (one["tin"] and one["floors"] == 1) and rng.random() < (0.85 if span < 40 else 1)
    count = max(1, round(span / rng.uniform(4.3, 6.0))) if row else 1
    return along, s.min() + span * np.arange(1, count) / count


def layout(one: dict) -> list[dict]:
    """把每面牆切成一戶一戶。回傳 {k, x0, x1, unit}，unit 為第幾戶。"""
    (along, cuts), out = cut(one), []
    for k, i, u, long, o in sides(np.array(one["p"])):
        slope, start = float(u @ along), float(i @ along)
        at = sorted(x for c in cuts if abs(slope) > 0.5 and 0.8 < (x := (c - start) / slope) < long - 0.8)
        for x0, x1 in zip([0.0, *at], [*at, long]):
            mid = start + slope * (x0 + x1) / 2 - 0.02 * float(o @ along)
            out.append({"k": k, "x0": x0, "x1": x1, "unit": int(np.searchsorted(cuts, mid)), "face": k in one["faces"]})
    return out


def shops(one: dict, parts: list[dict]) -> dict[int, int]:
    """哪幾片正面是店面。回傳 {第幾片: 招牌編號}。"""
    rng, out, used = dice(one, 1), {}, {}
    p = np.array(one["p"])
    walls = {k: (i, u) for k, i, u, _, _ in sides(p)}
    wide = [n for n, x in enumerate(parts) if x["face"] and x["x1"] - x["x0"] > 3.0]
    main = [n for n in wide if parts[n]["k"] == one["faces"][0]] or wide
    middle = lambda n: walls[parts[n]["k"]][0] + walls[parts[n]["k"]][1] * (parts[n]["x0"] + parts[n]["x1"]) / 2
    for board, *at in one.get("trades", ()):
        free = [n for n in main if parts[n]["unit"] not in used] or [n for n in wide if n not in out and parts[n]["unit"] not in used]
        if free:
            n = min(free, key=lambda n: math.dist(middle(n), at))
            out[n] = used[parts[n]["unit"]] = board
    if one["shop"] and min(one["wide"], one["deep"]) > 4:
        names, weight = list(COMMON), np.array(list(COMMON.values()))
        for n in main:
            if parts[n]["unit"] not in used and rng.random() < (0.45 if len(main) > 1 else 0.8) and len(used) < 5:
                out[n] = used[parts[n]["unit"]] = BOARD[names[rng.choice(len(names), p=weight / weight.sum())]]
    return out


def clip(p: list, tags: list, along: np.ndarray, limit: float, sign: int):
    """只留下 along 方向上不超過 limit 的部分。tags 為每條邊原本是第幾面牆，新的切面為 -1。"""
    out, names = [], []
    far = [sign * (float(np.dot(q, along)) - limit) for q in p]
    for k, tag in enumerate(tags):
        j = (k + 1) % len(p)
        if far[k] <= 0:
            out.append(p[k])
            names.append(tag)
        if (far[k] <= 0) != (far[j] <= 0):
            out.append(p[k] + (p[j] - p[k]) * far[k] / (far[k] - far[j]))
            names.append(-1 if far[k] <= 0 else tag)
    keep = [k for k in range(len(out)) if math.dist(out[k], out[(k + 1) % len(out)]) > 0.02]
    return [out[k] for k in keep], [names[k] for k in keep]


def split(one: dict, parts: list[dict], boards: dict[int, int]) -> list[tuple[dict, dict]]:
    """方正的一排房屋拆成一戶一棟，每戶有自己的樓層與類別。回傳 [(一戶, {第幾面牆: 招牌})]。"""
    import island

    along, cuts = cut(one)
    rng, out, last = dice(one, 6), [], None
    edges = [-math.inf, *cuts, math.inf]
    alike = rng.random() < 0.2  # 建商一次蓋好的，整排相同
    for n, (a, c) in enumerate(zip(edges, edges[1:])):
        p, tags = [np.array(q, float) for q in one["p"]], list(range(len(one["p"])))
        for limit, sign in ((a, -1), (c, 1)):
            if math.isfinite(limit):
                p, tags = clip(p, tags, along, limit, sign)
        if len(p) < 3 or abs(island.area(np.array(p))) < 4:
            continue
        real = [k for k, tag in enumerate(tags) if tag >= 0]
        faces = [k for want in one["faces"] for k in real if tags[k] == want] or [max(real, key=lambda k: math.dist(p[k], p[(k + 1) % len(p)]))]
        roll = rng.random(8)
        floors = one["floors"]
        if not (alike or one.get("sure")):
            floors = int(np.clip(floors + rng.choice([-1, 0, 1], p=[0.3, 0.45, 0.25]), 1 if roll[0] < 0.3 else 2, 4)) if floors > 1 else 1
        kinds = [k for k, v in KINDS.items() if k != last and (floors > 1 or k not in ("clad", "fins"))]
        weight = np.array([KINDS[k] for k in kinds])
        kind = last if alike and last else kinds[rng.choice(len(kinds), p=weight / weight.sum())]
        last = kind
        home = {k: v for k, v in one.items() if k not in ("trades", "roof")} | {
            "p": p, "floors": floors, "faces": faces, "front": faces[0], "rooms": [one["rooms"][tag] if tag >= 0 else 0.0 for tag in tags], "party": [k for k, tag in enumerate(tags) if tag < 0],
            "roll": [*roll], "style": kind, "tin": bool(roll[1] < (0.7 if one["tin"] else 0.2)), "unit": n, **island.box_of(np.array(p))}
        signs = {k: board for i, board in boards.items() for k in real if parts[i]["unit"] == n and tags[k] == parts[i]["k"]}
        out.append((home, signs))
    return out


class Wall:
    """一面牆上的長方形與凸出的方塊。x 沿牆由左到右，z 為高度，d 為離牆多遠。"""

    def __init__(self, b, spot, i, u, o):
        self.b, self.spot, self.i, self.u, self.o = b, spot, i, u, o

    def at(self, x, d):
        return self.i + self.u * x + self.o * d

    def panel(self, look, x0, x1, z0, z1, d, uv=None):
        a, c, s = self.at(x0, d), self.at(x1, d), self.spot
        self.b.quad(look, s(a, z0), s(c, z0), s(c, z1), s(a, z1), uv)

    def block(self, look, x0, x1, z0, z1, d0, d1):
        s, at = self.spot, self.at
        self.panel(look, x0, x1, z0, z1, d1)
        self.b.quad(look, s(at(x0, d1), z1), s(at(x1, d1), z1), s(at(x1, d0), z1), s(at(x0, d0), z1))
        self.b.quad(look, s(at(x0, d0), z0), s(at(x1, d0), z0), s(at(x1, d1), z0), s(at(x0, d1), z0))
        self.b.quad(look, s(at(x0, d0), z0), s(at(x0, d1), z0), s(at(x0, d1), z1), s(at(x0, d0), z1))
        self.b.quad(look, s(at(x1, d1), z0), s(at(x1, d0), z0), s(at(x1, d0), z1), s(at(x1, d1), z1))

    def awning(self, s, x0, x1, z, room):
        """店門口的長遮雨棚，部分是條紋帆布。"""
        deep = float(np.clip(room - 0.35, 0.25, s["awning"]))
        if not s["stripe"]:
            return self.slope(s["tin"], x0, x1, z, z + 0.24 * deep, deep)
        count = max(4, round((x1 - x0) / 0.3))
        for q in range(count):
            a, c = (x0 + (x1 - x0) * v / count for v in (q, q + 1))
            look = WHITE if q % 2 else s["tin"]
            self.slope(look, a, c, z, z + 0.3 * deep, deep)
            if deep > 0.8:  # 前緣垂下的帆布
                self.panel(look, a, c, z - 0.3, z - 0.12, deep)

    def slope(self, look, x0, x1, z0, z1, d):
        """斜的遮雨棚：靠牆高 z1，外緣高 z0，另有一條前緣。"""
        s, at = self.spot, self.at
        self.b.quad(look, s(at(x0, d), z0), s(at(x1, d), z0), s(at(x1, 0), z1), s(at(x0, 0), z1))
        self.panel(look, x0, x1, z0 - 0.12, z0, d)


FRAME, WOOD, BRONZE = town.look("Frame", town.FRAME, 0.6), town.look("Door", (0.20, 0.10, 0.05), 0.5), town.look("Bronze", (0.075, 0.055, 0.045), 0.45)
GLASS, PLAIN, STEEL = town.look("Glass", town.GLASS, 0.12), town.look("Concrete", town.WALLS["grey"]), town.look("Steel", town.STEEL, 0.45)
DARK, MACHINE, SHUTTER = town.look("Dark", town.DARK), town.look("Machine", (0.58, 0.58, 0.55), 0.6), town.look("Shutter", town.TIN["silver"], 0.5)
TINS = [town.look("Tin_" + k, town.TIN[k], 0.55) for k in ("blue", "green", "red", "silver")]
COBALT, SNOW = (0.02, 0.10, 0.36), (0.78, 0.79, 0.79)
BLUE, WHITE, BRICK, CORAL = town.look("Tin_cobalt", COBALT, 0.45), town.look("Wall_snow", SNOW), town.look("Wall_tile_brick", PAINT["Wall_tile_brick"][0]), town.look("Wall_coral", (0.40, 0.36, 0.29), 0.95)
PASTEL = "Wall_sky", "Wall_mint", "Wall_peach", "Wall_lemon", "Wall_sea"
SLATE = town.look("Wall_tile_slate", (0.215, 0.22, 0.225))  # 深灰磁磚
RED_TILE = town.look("Tin_tile", (0.42, 0.13, 0.025), 0.55)


CREAM, CEMENT = town.look("Wall_ivory", PAINT["Wall_ivory"][0]), town.look("Wall_cement", (0.33, 0.32, 0.30), 0.95)
SHEET = {k: town.look("Tin_" + k, c, 0.5) for k, c in {"sheetblue": (0.04, 0.20, 0.46), "teal": (0.04, 0.24, 0.24), "cream": (0.50, 0.47, 0.37), "silver": town.TIN["silver"], "rose": (0.40, 0.17, 0.15), "brown": (0.13, 0.07, 0.045), "snow": (0.62, 0.62, 0.60)}.items()}
# 連排中每一戶的類別與比重
KINDS = {"tiled": 3.0, "strip": 2.6, "slim": 2.4, "brown": 1.5, "brick": 1.5, "bare": 1.3, "clad": 1.2, "fins": 1.1, "modern": 1.2}
ALONE = "court", "villa", "shed", "cottage", "office", "panel", "old", "greek", "pastel"


def paint(name: str):
    return town.look(name, PAINT[name][0])


def dress(kind: str, rng) -> dict:
    """一戶的外牆與門窗。wall 為正面，side 為側面與背面；島上多半只有正面貼磁磚，側面是水泥或素色漆。"""
    pick = lambda *q: q[int(rng.integers(len(q)))]
    s = {"kind": kind, "side": pick(CREAM, CEMENT, paint("Wall_white"), paint("Wall_ash")), "trim": paint("Wall_white"), "rim": float(rng.uniform(0.75, 1.2)), "frame": pick(FRAME, FRAME, BRONZE), "grille": bool(rng.random() < 0.45),
         "base": False, "balcony": pick("none", "solid", "rail", "half"), "tin": pick(*TINS, SHEET["cream"], SHEET["snow"], SHEET["brown"]), "home": rng.random(4), "awning": float(rng.uniform(0.9, 2.1)), "stripe": bool(rng.random() < 0.2)}
    if kind == "greek":
        s |= {"wall": WHITE, "side": WHITE, "trim": BLUE, "tin": BLUE, "frame": town.look("Bluewood", COBALT, 0.5), "rim": 1.0, "grille": False, "balcony": pick("half", "rail"), "stripe": False}
    elif kind == "pastel":
        wall = paint(pick(*PASTEL))
        s |= {"wall": wall, "side": wall, "trim": WHITE, "tin": TINS[0], "frame": FRAME, "rim": 1.0, "grille": False, "balcony": pick("half", "rail", "solid")}
    elif kind == "old":
        wall = pick(BRICK, paint("Wall_white"), CREAM)
        s |= {"wall": wall, "side": wall, "trim": CORAL, "tin": TINS[3], "frame": town.look("Oldwood", (0.10, 0.20, 0.17), 0.7), "grille": False, "base": True, "balcony": "none"}
    elif kind == "strip":  # 六七十年代的老街屋：整排橫條窗，窗下一條彩色
        s |= {"wall": CREAM, "band": pick(town.look("Wall_olive", (0.17, 0.24, 0.09)), paint("Wall_sky"), town.look("Wall_mudbrown", (0.24, 0.13, 0.08)), paint("Wall_mint")), "balcony": "none"}
    elif kind == "brown":  # 深咖啡色磁磚，陽台同色
        wall = town.look("Wall_tile_dark", (0.175, 0.115, 0.095))
        s |= {"wall": wall, "trim": wall, "balcony": pick("solid", "half"), "frame": BRONZE}
    elif kind == "brick":
        s |= {"wall": pick(BRICK, paint("Wall_tile_pink"), town.look("Wall_tile_rust", (0.36, 0.17, 0.11))), "balcony": pick("none", "rail", "none"), "frame": pick(FRAME, town.look("Tealframe", (0.05, 0.28, 0.27), 0.5))}
    elif kind == "slim":  # 粉彩窄透天，正面一側有凸出的彩色直條
        a = pick("Wall_white", "Wall_ivory", "Wall_lemon", "Wall_sky", "Wall_peach")
        s |= {"wall": paint(a), "accent": paint(pick(*(k for k in ("Wall_lilac", "Wall_sea", "Wall_peach", "Wall_mint", "Wall_tile_brick", "Wall_sky") if k != a))), "balcony": pick("rail", "half", "solid")}
    elif kind == "bare":
        s |= {"wall": CEMENT, "side": CEMENT, "trim": PLAIN, "balcony": pick("none", "solid", "rail")}
    elif kind == "clad":  # 二樓以上包浪板
        s |= {"wall": pick(CREAM, CEMENT, paint("Wall_white")), "sheet": pick(SHEET["cream"], SHEET["silver"], SHEET["snow"], SHEET["teal"]), "balcony": "none", "rim": 0.5}
    elif kind == "fins":  # 陽台欄板是一排白色直條
        s |= {"wall": pick(CREAM, paint("Wall_white"), paint("Wall_sky")), "balcony": "fins"}
    elif kind == "modern":
        wall = pick(WHITE, paint("Wall_ash"), SLATE)
        if wall != SLATE:  # 深灰磁磚只貼正面，側面、樓梯間與壓頂是水泥或淺色漆，整棟同色會像沒有貼圖
            s |= {"side": wall, "trim": wall}
        s |= {"wall": wall, "frame": BRONZE, "balcony": pick("rail", "none"), "grille": False, "stripe": False}
    elif kind == "shed":
        wall = SHEET[pick("sheetblue", "sheetblue", "teal", "silver", "cream")]
        s |= {"wall": wall, "side": wall, "sheet": wall, "balcony": "none"}
    elif kind == "cottage":
        wall = pick(CREAM, CREAM, paint("Wall_white"), paint("Wall_peach"))
        s |= {"wall": wall, "side": wall, "tin": pick(SHEET["rose"], SHEET["rose"], TINS[2], TINS[0]), "base": rng.random() < 0.5, "trim": pick(CORAL, paint("Wall_mint")), "balcony": "none"}
    elif kind == "office":  # 自來水公司那種貼藍色小磁磚的平房
        wall = pick(town.look("Wall_tile_blue", (0.13, 0.19, 0.36)), paint("Wall_tile_white"), town.look("Wall_tile_green", (0.13, 0.25, 0.20)))
        s |= {"wall": wall, "side": wall, "balcony": "none", "rim": 0.15}
    elif kind == "panel":  # 公家機關：白磁磚配紅色窗間牆，屋頂出簷
        s |= {"wall": paint("Wall_tile_white"), "side": paint("Wall_tile_white"), "band": pick(town.look("Wall_rust", (0.33, 0.07, 0.04)), paint("Wall_sky"), paint("Wall_tile_brick")), "balcony": "none", "rim": 0.2, "stripe": False}
    elif kind == "villa":  # 閩式洋樓：米色磁磚、紅磚牆腳、柱廊與紅瓦
        s |= {"wall": paint("Wall_tile_beige"), "side": paint("Wall_tile_beige"), "trim": BRICK, "base": True, "balcony": "solid", "columns": True, "grille": False}
    else:
        s |= {"wall": paint(pick("Wall_tile_white", "Wall_tile_white", "Wall_tile_beige", "Wall_tile_beige", "Wall_tile_pink", "Wall_tile_grey")), "trim": pick(paint("Wall_ash"), BRICK, paint("Wall_tile_grey"), paint("Wall_white"))}
    return s


def styles(one: dict, count: int) -> list[dict]:
    """每一戶的外牆與門窗樣式。相鄰兩戶的類別不同。"""
    rng, out = dice(one, 2), []
    if one.get("style"):
        return [dress(one["style"], rng)] * count
    for n in range(count):
        kinds = [k for k in KINDS if (not out or k != out[-1]["kind"]) and (one["floors"] > 1 or k not in ("clad", "fins"))]
        weight = np.array([KINDS[k] for k in kinds])
        out.append(dress(kinds[rng.choice(len(kinds), p=weight / weight.sum())], rng))
    return out


def ribs(w, look, x0, x1, z0, z1, d):
    """浪板：底板上每隔半公尺一條直稜。"""
    w.panel(look, x0, x1, z0, z1, d)
    for q in np.arange(x0 + 0.25, x1 - 0.1, 0.5):
        w.block(look, q, q + 0.07, z0, z1, d, d + 0.035)


def strip(w, s: dict, x0: float, x1: float, z: float, tall: float = 1.35):
    """整排的橫條窗，窗下是彩色的窗間牆。"""
    a, c = x0 + 0.25, x1 - 0.25
    w.block(s["band"], a, c, z + 0.12, z + 0.9, 0, 0.07)
    w.panel(s["frame"], a, c, z + 0.94, z + 1.0 + tall, 0.02)
    count = 2 * max(1, round((c - a) / 1.7))
    for q in range(count):
        g = (c - a) / count
        w.panel(GLASS, a + q * g + 0.04, a + (q + 1) * g - 0.04, z + 1.0, z + 0.94 + tall, 0.04)
    w.block(PLAIN, a - 0.1, c + 0.1, z + 1.08 + tall, z + 1.16 + tall, 0, 0.45)


def window(w: Wall, s: dict, x: float, half: float, z0: float, z1: float, close: bool, grille: bool, hood: bool):
    w.panel(s["frame"], x - half - 0.07, x + half + 0.07, z0 - 0.07, z1 + 0.07, 0.02)
    w.panel(GLASS, x - half, x - 0.025, z0, z1, 0.04)  # 左右兩片要連著畫，晚上才會一起亮
    w.panel(GLASS, x + 0.025, x + half, z0, z1, 0.04)
    if grille and close:  # 鐵窗：凸出的籠子
        a, c, low, high, d = x - half - 0.14, x + half + 0.14, z0 - 0.16, z1 + 0.16, 0.38
        for y in (low, (low + high) / 2, high - 0.03):
            w.panel(s["frame"], a, c, y, y + 0.03, d)
        for q in np.linspace(a, c - 0.025, max(4, round((c - a) / 0.17))):
            w.panel(s["frame"], q, q + 0.025, low, high, d - 0.005)
        w.slope(s["tin"], a - 0.06, c + 0.06, high + 0.02, high + 0.16, d + 0.12)
        w.block(s["frame"], a, c, low - 0.03, low, 0, d)
    elif hood:
        w.block(PLAIN, x - half - 0.18, x + half + 0.18, z1 + 0.17, z1 + 0.25, 0, 0.42)


def cooler(w: Wall, x: float, z: float):
    w.block(MACHINE, x, x + 0.78, z, z + 0.55, 0.06, 0.38)
    w.panel(DARK, x + 0.08, x + 0.5, z + 0.07, z + 0.48, 0.385)
    w.block(STEEL, x + 0.05, x + 0.73, z - 0.05, z, 0, 0.36)


def storefront(b, w: Wall, s: dict, x0: float, x1: float, base: float, board: int, rng, close: bool, room: float, tight: bool = False):
    """店面：一側營業、一側鐵捲門或小門，上方是招牌與遮雨棚。tight 為斜屋頂的平房，招牌縮小放在屋簷下。回傳牆上的開口。"""
    import island

    long = x1 - x0
    hole = None
    if BOARDS[board][0] in (*LODGING, *PUBLIC):  # 玻璃大門，裡面是門廳
        a = x0 + long / 2 - min(1.5, long / 2 - 0.5)
        c = x0 + long / 2 + min(1.5, long / 2 - 0.5)
        w.block(FRAME, a - 0.1, c + 0.1, base + 0.02, base + 2.55, 0, 0.05)
        w.panel(town.look("Shop", (0.045, 0.042, 0.036), 0.15), a, c, base + 0.06, base + 2.45, 0.06)
        for q in np.linspace(a, c, 4)[1:-1]:
            w.panel(FRAME, q - 0.03, q + 0.03, base + 0.06, base + 2.45, 0.07)
    else:
        hole = x0 + 0.35, x0 + max(long * rng.uniform(0.55, 0.9), 2.3), base + 0.05, base + 2.5
        hole = hole[0], min(hole[1], x1 - 0.35), hole[2], hole[3]
        if x1 - hole[1] > 0.9:
            w.panel(SHUTTER, hole[1] + 0.15, x1 - 0.2, base + 0.02, base + 2.5, 0.03)
        island.inside(b, w.panel, w.block, w.at, w.spot, hole, rng.random(8))
    if not tight:
        w.awning(s, x0 + 0.05, x1 - 0.05, base + 2.56, room)
    wide = min(long - 0.3, 2.4 if tight else 5.0)
    mid, z = (x0 + x1) / 2, base + (2.6 if tight else 3.05)
    tall = min(1.0, wide / 4)
    w.block(FRAME, mid - wide / 2, mid + wide / 2, z, z + tall, 0, 0.18)
    sign = town.look("LitSign" if rng.random() < 0.75 else "Sign", (1, 1, 1), 0.5)
    w.panel(sign, mid - wide / 2 + 0.03, mid + wide / 2 - 0.03, z + 0.03, z + tall - 0.03, 0.19, town.sign(board, 1))
    luck = np.random.default_rng([int(v * 10000) for v in s["home"]] + [9]).random(3)  # 另開亂數，其他細節不受影響
    hang = rng.random() < 0.6
    if close and BOARDS[board][0] in ROUND and luck[0] < 0.5 and not tight:
        disc(w, ROUND[BOARDS[board][0]], x0, x1, z + tall, room, luck, "Sign" if sign[0].endswith("_Sign") else "LitSign")
    elif close and not tight and hang and room > 1.0:  # 直立的小招牌，兩面都看得到
        x, d0, d1, y = x1 - 0.3, 0.12, min(1.1, room - 0.25), z + tall + 0.25
        high = (d1 - d0) / 4
        w.block(FRAME, x - 0.06, x + 0.06, y, y + high * 1.6, d0, d1)
        for side in (-1, 1):
            q = [w.spot(w.at(x + side * 0.066, d), h) for d, h in ((d0, y + 0.03), (d1, y + 0.03), (d1, y + high * 1.6 - 0.03), (d0, y + high * 1.6 - 0.03))]
            b.quad(sign, *(q if side > 0 else (q[1], q[0], q[3], q[2])), town.sign(board, 1))
    return hole


def disc(w: Wall, cell: int, x0: float, x1: float, z: float, room: float, luck, look: str):
    """圓形招牌：地方夠時用鐵架伸出牆外、兩面都有字，不夠時貼在牆上。z 為長方形招牌的上緣。"""
    r = 0.42 + 0.18 * float(luck[1])
    u0, v0, size = cell % 8 / 8, 12 / 16 + cell // 8 / 8, 1 / 8
    face, high = town.look(look, (1, 1, 1), 0.5), z + r + 0.2
    out = room - 0.3 > 2 * r + 0.25 and x1 - x0 > 2.4
    if out:
        x, d = x1 - 0.35, 0.3 + r
        at = lambda a, c, side: (w.at(x + side * 0.05, d - side * a), high + c)
        w.block(FRAME, x - 0.025, x + 0.025, high + 0.55 * r, high + 0.55 * r + 0.05, 0, d)
        w.block(FRAME, x - 0.025, x + 0.025, high - 0.55 * r - 0.05, high - 0.55 * r, 0, d)
    else:
        x = x0 + r + 0.3 if luck[2] < 0.5 else x1 - r - 0.3
        at = lambda a, c, side: (w.at(x + a, 0.16), high + c)
    cuts = np.linspace(-1.42, 1.42, 11)  # 兩端留一點寬度，面才算得出方向
    for side in (-1, 1) if out else (1,):
        for a, c in zip(cuts, cuts[1:]):  # 一層一層的橫條拼成圓
            (p, y0), (q, y1) = ((r * math.cos(t), r * math.sin(t)) for t in (a, c))
            uv = [(u0 + size * (0.5 + m / r * 0.49), v0 + size * (0.5 - n / r * 0.49)) for m, n in ((-p, y0), (p, y0), (q, y1), (-q, y1))]
            w.b.quad(face, *(w.spot(*at(m, n, side)) for m, n in ((-p, y0), (p, y0), (q, y1), (-q, y1))), uv)
    count = 20
    for k in range(count):  # 外框
        a, c = math.tau * k / count, math.tau * (k + 1) / count
        ends = [(r * 1.03 * math.cos(t), r * 1.03 * math.sin(t)) for t in (a, c)]
        if out:
            q = [w.spot(w.at(x + e, d + m), high + n) for (m, n), e in ((ends[0], -0.06), (ends[1], -0.06), (ends[1], 0.06), (ends[0], 0.06))]
        else:
            q = [w.spot(w.at(x + m, e), high + n) for (m, n), e in ((ends[0], 0.17), (ends[1], 0.17), (ends[1], 0), (ends[0], 0))]
        w.b.quad(FRAME, *q)
        w.b.quad(FRAME, *q[::-1])


def doorway(w: Wall, s: dict, x0: float, x1: float, base: float, close: bool, room: float):
    """住家的一樓：門、車庫鐵捲門或窗，上方有遮雨棚。"""
    long, (kind, more, *_) = x1 - x0, s["home"]
    deep = float(np.clip(room - 0.3, 0.2, 0.95))
    if long > 4.2 and kind < 0.5:
        roller = SHUTTER if more < 0.6 else SHEET["teal"] if more < 0.8 else SHEET["sheetblue"]
        w.panel(roller, x0 + 1.55, x1 - 0.2, base + 0.02, base + 2.45, 0.03)
        w.block(FRAME, x0 + 1.47, x0 + 1.55, base, base + 2.5, 0, 0.06)
        w.panel(WOOD if more < 0.5 else STEEL, x0 + 0.4, x0 + 1.3, base + 0.02, base + 2.1, 0.03)
        end = x1 - 0.1
    else:
        half = 0.85 if long > 3 else 0.45
        x = x0 + min(long / 2, 1.5)
        w.panel(s["frame"], x - half - 0.08, x + half + 0.08, base, base + 2.3, 0.02)
        w.panel(STEEL if more < 0.6 else WOOD, x - half, x - 0.02, base + 0.04, base + 2.22, 0.035)
        w.panel(STEEL if more < 0.6 else WOOD, x + 0.02, x + half, base + 0.04, base + 2.22, 0.035)
        if long > 4.4:
            window(w, s, x + 2.2, 0.7, base + 0.95, base + 2.15, close, s["grille"] and room > 0.8, True)
        end = min(x1 - 0.15, x + 1.2)
    if kind < 0.65 and s["kind"] not in ("greek", "modern", "villa", "old"):
        w.awning(s, x0 + 0.05, x1 - 0.05, base + 2.55, room)
    else:
        w.slope(s["tin"], x0 + 0.15, end, base + 2.55, base + 2.55 + 0.25 * deep, deep)
    if close and more < 0.7:
        w.block(MACHINE, x1 - 0.32, x1 - 0.12, base + 1.4, base + 1.75, 0, 0.12)  # 電表


def mural(w: Wall, x: float, z: float, size: float, side: float):
    """牆上的彩繪：海浪上的綠蠵龜。x、z 為龜殼中心，size 為龜殼半長，side 為海浪的半寬。"""
    look = lambda name, c: town.look("Paint_" + name, c, 0.7)
    shell, skin, line, deep, foam = look("shell", (0.12, 0.17, 0.06)), look("skin", (0.27, 0.36, 0.13)), look("line", (0.42, 0.44, 0.20)), look("sea", (0.02, 0.20, 0.36)), look("foam", (0.55, 0.68, 0.70))
    tri = lambda c, d, *q: w.b.tri(c, *(w.spot(w.at(x + a * size, d), z + b * size) for a, b in q))

    def oval(c, d, ax, ay, rx, ry, turn=0.0, n=14):
        at = lambda k: (ax + rx * math.cos(k) * math.cos(turn) - ry * math.sin(k) * math.sin(turn), ay + rx * math.cos(k) * math.sin(turn) + ry * math.sin(k) * math.cos(turn))
        for k in range(n):
            tri(c, d, (ax, ay), at(math.tau * k / n), at(math.tau * (k + 1) / n))

    count = max(12, round(side * 5))
    for k in range(count):  # 海浪
        a, c = (side / size * (2 * q / count - 1) for q in (k, k + 1))
        high = lambda q: -0.75 + 0.14 * math.sin(q * 4)
        for color, d, low, lift in ((foam, 0.014, -1.5, 0.12), (deep, 0.018, -1.5, 0)):
            tri(color, d, (a, low), (c, low), (c, high(c) + lift))
            tri(color, d, (a, low), (c, high(c) + lift), (a, high(a) + lift))
    for q in ((0.95, 0.32, 0.62, 0.2, 0.9), (0.62, -0.62, 0.72, 0.2, -1.0), (-0.85, 0.42, 0.34, 0.15, 2.5), (-0.85, -0.35, 0.34, 0.15, -2.5)):
        oval(skin, 0.022, *q)
    oval(skin, 0.022, 1.28, 0.05, 0.32, 0.22)
    oval(line, 0.026, 0, 0, 1.0, 0.68)
    for ax, ay, rx, ry in ((0, 0, 0.27, 0.26), (0.52, 0, 0.2, 0.24), (-0.52, 0, 0.2, 0.24), (0.27, 0.42, 0.22, 0.15), (-0.27, 0.42, 0.22, 0.15), (0.27, -0.42, 0.22, 0.15), (-0.27, -0.42, 0.22, 0.15)):
        oval(shell, 0.030, ax, ay, rx, ry, 0, 6)
    oval(look("eye", (0.01, 0.01, 0.01)), 0.030, 1.4, 0.12, 0.04, 0.04, 0, 6)


def balcony(w: Wall, s: dict, x0: float, x1: float, z: float, deep: float, close: bool):
    a, c = x0 + 0.12, x1 - 0.12
    w.block(PLAIN, a, c, z - 0.14, z, 0, deep)
    kind = s["balcony"] if close or s["balcony"] == "none" else "solid"
    solid = {"solid": 0.95, "half": 0.5, "rail": 0.0, "fins": 0.95}[kind]
    if s.get("columns"):  # 柱廊
        for x in (a, *([(a + c) / 2 - 0.15] if c - a > 6 else []), c - 0.3):
            w.block(CREAM, x, x + 0.3, z - town.FLOOR - 0.4, z + town.FLOOR - 0.4, deep - 0.32, deep - 0.02)
    if kind == "fins":
        w.block(PLAIN, a, c, z, z + 0.1, deep - 0.12, deep)
        w.block(PLAIN, a, c, z + 0.9, z + 1.0, deep - 0.12, deep)
        for q in np.arange(a, c - 0.1, 0.28):
            w.block(WHITE, q, q + 0.12, z - 0.1, z + 0.95, deep, deep + 0.06)
        solid = 0
    if solid:
        w.block(s["trim"], a, c, z, z + solid, deep - 0.1, deep)
        for x in (a, c - 0.1):
            w.block(s["trim"], x, x + 0.1, z, z + solid, 0, deep - 0.1)
    if solid < 0.9 and kind != "fins":
        w.block(STEEL, a, c, z + 0.98, z + 1.03, deep - 0.07, deep - 0.02)
        for q in np.linspace(a, c - 0.03, max(3, round((c - a) / 0.16))):
            w.panel(STEEL, q, q + 0.03, z + solid, z + 0.98, deep - 0.045)
        for x in (a, c - 0.05):
            w.block(STEEL, x, x + 0.05, z + 0.98, z + 1.03, 0, deep - 0.05)
    half = min(1.0, (c - a) / 2 - 0.3)
    window(w, s, (a + c) / 2, half, z + 0.12, z + 2.2, False, False, False)  # 落地門


def draw(b, one: dict, low: float, base: float, west: int, south: int, roofs: np.ndarray):
    """一棟一般房屋。low 為最低的地面，base 為一樓地板。roofs 為房屋範圍，貼著鄰屋的牆不開窗。"""
    parts = layout(one)
    boards = shops(one, parts)
    if not one.get("style") and one["fill"] > 0.93 and max(x["unit"] for x in parts) > 0:
        for home, signs in split(one, parts, boards):
            p = np.array(home["p"])
            walls = [{"k": k, "x0": 0.0, "x1": long, "unit": 0, "face": k in home["faces"]} for k, _, _, long, _ in sides(p)]
            shell(b, home, low, base, west, south, roofs, walls, {n: signs[x["k"]] for n, x in enumerate(walls) if x["k"] in signs})
        return
    if one.get("style") == "court":
        return court(b, one, low, base, west, south)
    shell(b, one, low, base, west, south, roofs, parts, boards)


def frame(b, one: dict, spot, z: float):
    """以正面為前方的座標，與半寬、半深。"""
    import landmarks

    p = np.array(one["p"])
    o = next(o for k, _, _, _, o in sides(p) if k == one["front"])
    r = np.array([-o[1], o[0]])
    x, y = p @ r, p @ o
    return landmarks.Stand(b, spot, r * (x.max() + x.min()) / 2 + o * (y.max() + y.min()) / 2, o, z), float(np.ptp(x)) / 2, float(np.ptp(y)) / 2


def hall(b, spot, middle, face, x: float, y: float, z: float, high: float, wall, foot, door: bool, close: bool):
    """三合院的一間：紅瓦斜頂、彩色牆腳、鐵窗與木門。x、y 為半寬與半深，正面朝 face。"""
    import landmarks

    s = landmarks.Stand(b, spot, middle, face, z)
    s.block(wall, -x, x, 0, high, -y, y)
    rise = 0.5 * y
    for side in (-1, 1):
        b.tri(wall, s.at(side * x, high, side * y), s.at(side * x, high, -side * y), s.at(side * x, high + rise, 0))
        d, up = side * (y + 0.55), high - 0.55 * rise / y
        q = [s.at(-x - 0.2, up, d), s.at(x + 0.2, up, d), s.at(x + 0.2, high + rise, 0), s.at(-x - 0.2, high + rise, 0)]
        n = np.cross(np.subtract(q[1], q[0]), np.subtract(q[3], q[0]))
        slope = math.hypot(y + 0.55, rise)
        uv = [(0, slope), (2 * x, slope), (2 * x, 0), (0, 0)]
        b.quad(RED_TILE, *(q if n[1] > 0 else q[::-1]), uv if n[1] > 0 else uv[::-1])
    s.block(town.look("Tin_ridge", (0.30, 0.09, 0.03), 0.6), -x - 0.25, x + 0.25, high + rise - 0.05, high + rise + 0.16, -0.12, 0.12)
    s.panel(foot, -x, x, 0, 0.95, y + 0.015)
    beam = town.look("Bluebeam", (0.05, 0.17, 0.36), 0.6)
    s.block(beam, -x, x, high - 0.32, high - 0.18, y, y + 0.06)
    count = max(1, round(2 * x / 2.4))
    count += door and count % 2 == 0
    for k in range(count):
        at = -x + (k + 0.5) * 2 * x / count
        if door and k == count // 2 or not door and k == 0:
            s.panel(WOOD, at - 0.55, at + 0.55, 0.02, 2.15, y + 0.03)
            if door:  # 春聯
                red = town.look("Paint_red", (0.48, 0.02, 0.02), 0.7)
                for a in (-0.78, 0.6):
                    s.panel(red, at + a, at + a + 0.18, 0.5, 2.1, y + 0.03)
                s.panel(red, at - 0.55, at + 0.55, 2.2, 2.38, y + 0.03)
            continue
        s.panel(FRAME, at - 0.55, at + 0.55, 1.05, 2.15, y + 0.02)
        s.panel(GLASS, at - 0.49, at - 0.02, 1.1, 2.1, y + 0.03)
        s.panel(GLASS, at + 0.02, at + 0.49, 1.1, 2.1, y + 0.03)
        if close:
            bar = town.look("Greenbar", (0.10, 0.30, 0.16), 0.6)
            for q in np.linspace(at - 0.5, at + 0.46, 8):
                s.panel(bar, q, q + 0.035, 1.05, 2.15, y + 0.06)


def court(b, one: dict, low: float, base: float, west: int, south: int):
    """三合院：正廳在後，兩側護龍，中間水泥埕，前面矮牆開口。都在原本的輪廓內。"""
    spot = lambda q, z: (q[0] - west, z, south - q[1])
    s, x, y = frame(b, one, spot, base)
    rng = dice(one, 7)
    wall = (CREAM, paint("Wall_white"), BRICK)[int(rng.integers(3))]
    foot = (town.look("Wall_green", (0.16, 0.30, 0.09)), CORAL, BRICK)[int(rng.integers(3))]
    s.block(PLAIN, -x, x, low - 0.5 - base, 0, -y, y)
    back = float(np.clip(0.42 * 2 * y, 3.8, 5.2)) / 2
    wing = float(np.clip(0.27 * 2 * x, 2.8, 4.2)) / 2
    at = lambda q, d: s.o + s.r * q + s.f * d
    hall(b, spot, at(0, -y + back), s.f, x - 0.35, back - 0.4, base, 3.0, wall, foot, True, one["close"])
    long = y - back - 0.35  # 護龍的半長
    for side in (-1, 1):
        hall(b, spot, at(side * (x - wing), y - 0.3 - long), -side * s.r, long, wing - 0.4, base, 2.6, wall, foot, False, one["close"])
    inner = x - 2 * wing
    for a, c in ((-inner, -1.3), (1.3, inner)):
        if c - a > 0.4:
            s.block(wall, a, c, 0, 1.15, y - 0.35, y - 0.15)
            s.block(RED_TILE, a, c, 1.15, 1.25, y - 0.42, y - 0.08)
    red = town.look("Paint_red", (0.48, 0.02, 0.02), 0.7)
    for q in (-1.9, 1.9):  # 正廳前的紅柱
        s.block(red, q - 0.11, q + 0.11, 0, 2.75, -y + 2 * back + 0.0, -y + 2 * back + 0.22)
    e, z, n = s.at(inner - 1.0, 0, -y + 2 * back + 1.6)
    b.drum(town.look("Tank", (0.55, 0.57, 0.58), 0.25), e, n, z + 0.35, z + 1.75, 0.55, 0.55, 12)


def shell(b, one: dict, low: float, base: float, west: int, south: int, roofs: np.ndarray, parts: list, boards: dict):
    """一戶，或整棟同高的房屋。"""
    import island

    spot = lambda q, z: (q[0] - west, z, south - q[1])
    looks, rng = styles(one, 1 + max(x["unit"] for x in parts)), dice(one, 3)
    kind = one.get("style", "")
    terrace = one["floors"] >= 3 and kind in KINDS and kind != "clad" and one["wide"] * one["deep"] > 30 and rng.random() < 0.45  # 頂樓退縮
    if terrace:
        one = one | {"floors": one["floors"] - 1, "terrace": True}
    p, close, floors, party = np.array(one["p"]), one["close"], one["floors"], one.get("party", ())
    top = base + floors * town.FLOOR
    walls = {k: (i, u, long, o) for k, i, u, long, o in sides(p)}
    old = one.get("style") == "old"
    pitched = ((one["tin"] or old or kind in ("shed", "cottage")) and floors == 1 and kind != "office" or kind in ("villa", "shed") and floors <= 2) and one["fill"] >= 0.7
    size, drawn = roofs.shape[0] - 1, kind not in ("greek", "pastel") or rng.random() < 0.5
    for n, x in enumerate(parts):
        i, u, long, o = walls[x["k"]]
        w, s, x0, x1 = Wall(b, spot, i, u, o), looks[x["unit"]], x["x0"], x["x1"]
        wide = x1 - x0
        out = w.at((x0 + x1) / 2, 0.9) - [west, south]
        c, r = (int(np.clip(round(v), 0, size)) for v in out)
        blind = wide < 1.5 or x["k"] in party or bool(roofs[r, c])
        paper = s["wall"] if x["face"] else s["side"]
        room = float(one["rooms"][x["k"]])
        rim = top + (0 if pitched else s["rim"])
        hole = None
        if n in boards and not blind:
            hole = storefront(b, w, s, x0, x1, base, boards[n], rng, close, room, pitched and floors == 1)
        if hole:
            for a, c, z0, z1 in ((x0, hole[0], low - 0.5, rim), (hole[1], x1, low - 0.5, rim), (hole[0], hole[1], low - 0.5, hole[2]), (hole[0], hole[1], hole[3], rim)):
                w.panel(paper, a, c, z0, z1, 0)
        else:
            w.panel(paper, x0, x1, low - 0.5, rim, 0)
        if "sheet" in s and close and x["k"] not in party:  # 浪板
            z0 = base + (town.FLOOR if kind != "shed" and floors > 1 else 2.62 if x["face"] else 0)
            if rim - z0 > 0.4:
                ribs(w, s["sheet"], x0, x1, z0, rim, 0.012)
        elif "sheet" in s and kind != "shed" and floors > 1:
            w.panel(s["sheet"], x0, x1, base + town.FLOOR, rim, 0.012)
        if not pitched and close:
            w.block(s["trim"], x0, x1, rim, rim + 0.07, -0.14, 0.06)  # 女兒牆的壓頂
        if blind:
            continue
        if s["base"] and not hole and close:
            w.panel(s["trim"], x0, x1, low - 0.5, base + 0.85, 0.012)
        begin = x0
        if "accent" in s and x["face"] and wide > 3.2 and floors > 1:  # 凸出的彩色直條
            begin = x0 + min(1.3, 0.3 * wide)
            w.block(s["accent"], x0 + 0.05, begin, base + town.FLOOR - 0.1, rim + 0.55, 0, min(0.35, max(room - 0.3, 0.06)))
            for f in range(1, floors):
                w.panel(DARK, x0 + 0.3, begin - 0.25, base + f * town.FLOOR + 1.0, base + f * town.FLOOR + 2.0, min(0.35, max(room - 0.3, 0.06)) + 0.01)
        painted = not drawn and close and n not in boards and x["k"] != one["faces"][0] and wide > 5 and floors > 1 and room < 25
        if close and wide > 2.5 and not painted and "sheet" not in s and (x["face"] or s["side"] != CEMENT):
            for f in range(1, floors + 1):  # 樓板的線腳
                w.block(s["trim"], x0, x1, base + f * town.FLOOR - 0.12, base + f * town.FLOOR, 0, 0.05)
        if close and wide > 2.5 and not old:
            pipe = x1 - 0.14
            w.block(MACHINE, pipe, pipe + 0.08, low, top, 0, 0.09)
        if painted:
            drawn = True  # 一棟只畫一面
            reach = min(wide / 4.6, 1.5)
            mural(w, (x0 + x1) / 2, base + 1.9 * reach + 0.3, reach, wide / 2 - 0.16)
            continue
        for f in range(floors):
            z = base + f * town.FLOOR
            if x["face"] and f == 0:
                if n not in boards and wide > 1.9:
                    if x["k"] == one["faces"][0] or len(looks) == 1 or rng.random() < 0.35:
                        doorway(w, s, x0, x1, base, close, room)
                        continue
                elif n in boards:
                    continue
            deep = min(1.05, room - 0.35)
            if "band" in s and wide > 2.2 and (x["face"] or kind == "panel") and not (n in boards and f == 1):
                strip(w, s, x0, x1, z)
                continue
            if kind == "modern" and x["face"] and f and wide > 2.6 and not (n in boards and f == 1) and s["balcony"] == "none":
                half = wide / 2 - 0.45  # 整片落地窗
                window(w, s, (x0 + x1) / 2, half, z + 0.25, z + 2.6, False, False, False)
                w.block(town.look("Slat", (0.24, 0.12, 0.055), 0.6), x1 - 0.42, x1 - 0.12, z + 0.1, z + 3.0, 0, 0.14)
                continue
            if x["face"] and f and s["balcony"] != "none" and wide > 2.4 and deep > 0.5 and not (n in boards and f == 1 and s["balcony"] == "half"):
                if n in boards and f == 1:  # 招牌占去二樓下緣，陽台從招牌上方開始
                    window(w, s, (begin + x1) / 2, min(1.0, (x1 - begin) / 2 - 0.3), z + 1.2, z + 2.4, close, s["grille"] and room > 0.8, True)
                else:
                    balcony(w, s, begin, x1, z, deep, close)
                continue
            if not x["face"] and rng.random() < 0.3:  # 側面常有整面沒開窗
                continue
            count, wide = max(1, int((x1 - begin) / 2.9)), x1 - begin
            for q in range(count):
                x_, roll = begin + (q + 0.5) * wide / count, rng.random(3)
                half = min(0.85 if x["face"] else 0.6 + 0.2 * (roll[0] > 0.5), wide / count / 2 - 0.25)
                if half < 0.25:
                    continue
                if not x["face"] and roll[0] < 0.22:  # 浴室小窗
                    window(w, s, x_, 0.3, z + 1.6, z + 2.15, False, False, False)
                    continue
                z0 = z + (1.1 if n in boards and f == 1 else 0.95)
                window(w, s, x_, half, z0, z + 2.3, close, s["grille"] and room > 0.8, x["face"] or q == 0)
                if roll[1] < 0.3 and wide / count / 2 - half > 0.95:
                    cooler(w, x_ + half + 0.18, z + 0.85)
    cover(b, one, spot, p, top, low, looks, rng, pitched, island.triangles(p))


def cover(b, one: dict, spot, p, top: float, low: float, looks: list, rng, pitched: bool, faces: list):
    """屋頂：平頂上有樓梯間、水塔與鐵皮加蓋；矮的鐵皮屋與紅瓦厝是斜屋頂。"""
    import landmarks

    paint = WHITE if one.get("style") == "greek" else town.look(*{0: ("Concrete", town.WALLS["grey"]), 1: ("Wall_deck_green", (0.13, 0.24, 0.17)), 2: ("Wall_deck_red", (0.27, 0.12, 0.09))}[int(rng.choice(3, p=[0.62, 0.25, 0.13]))])
    named = ROOFS.get(one.get("roof"))
    kind = one.get("style", "")
    code = "osm_" + "".join(c for c in one.get("roof", "") if c.isalnum())
    if named and not pitched and not one["tin"]:
        paint = town.look("Wall_" + code, named)
    for i, j, m in faces:
        b.tri(paint, spot(p[i], top), spot(p[j], top), spot(p[m], top))
    if one["fill"] < 0.7 and not pitched:
        return
    s = landmarks.Stand(b, spot, one["middle"], one["facing"], top)
    x, y = one["wide"] / 2, one["deep"] / 2
    if x < y:  # x 一律沿長邊
        s = landmarks.Stand(b, spot, one["middle"], (-one["facing"][1], one["facing"][0]), top)
        x, y = y, x
    tin = town.look("Tin_" + code, named, 0.55) if named else TINS[rng.integers(4)]

    if kind in ("shed", "cottage"):
        tin = looks[0]["tin"] if kind == "cottage" else (SHEET["snow"], TINS[3], TINS[2], TINS[0])[int(rng.integers(4))]

    def gable(look, x0, x1, half, eave, rise):
        for side in (-1, 1):
            q = [s.at(x0, eave, side * half), s.at(x1, eave, side * half), s.at(x1, eave + rise, 0), s.at(x0, eave + rise, 0)]
            slope, long = math.hypot(half, rise), x1 - x0
            uv = [(0, slope), (long, slope), (long, 0), (0, 0)]
            n = np.cross(np.subtract(q[1], q[0]), np.subtract(q[3], q[0]))
            b.quad(look, *(q if n[1] > 0 else q[::-1]), uv if n[1] > 0 else uv[::-1])

    if pitched:
        rise = min(1.7, 0.27 * y)
        look = RED_TILE if kind in ("old", "villa") else tin
        gable(look, -x - 0.3, x + 0.3, y + 0.4, -0.05, rise * (y + 0.4) / y)
        wall = looks[0]["wall"] if kind in ("old", "villa", "shed", "cottage") else look
        for side in (-1, 1):
            q = [s.at(side * x, 0, side * y), s.at(side * x, 0, -side * y), s.at(side * x, rise, 0)]
            b.tri(wall, *q)
        return
    if one["floors"] == 1 and x * y < 14:
        return
    near, wall = one["close"], looks[0]["side"]
    edge = 0.35
    if kind in ("panel", "office") and one["fill"] > 0.9:  # 出簷的平屋頂
        out = 0.9 if kind == "panel" else 0.45
        s.block(WHITE if kind == "panel" else PLAIN, -x - out, x + out, 0.2, 0.42, -y - out, y + out)
        return
    if one.get("terrace"):  # 頂樓退縮的房間，前面是露台與遮陽棚
        f, wide, deep = frame(b, one, spot, top)
        room = deep * 2 * 0.58
        a, c, d = -wide + 0.02, wide - 0.02, -deep + room
        f.block(looks[0]["wall"], a, c, 0, 2.9, -deep + 0.02, d)
        f.block(PLAIN, a - 0.0, c + 0.0, 2.9, 3.02, -deep, d + 0.5)
        f.panel(looks[0]["frame"], -min(1.1, wide - 0.4), min(1.1, wide - 0.4), 0.05, 2.2, d + 0.02)
        for q in (-1, 1):
            h = min(1.05, wide - 0.45)
            f.panel(GLASS, min(0.02 * q, h * q), max(0.02 * q, h * q), 0.1, 2.15, d + 0.03)
        if near and rng.random() < 0.6:
            f.block(tin, a + 0.2, c - 0.2, 2.45, 2.52, d, deep - 0.4)
            for q in (a + 0.25, c - 0.32):
                f.block(STEEL, q, q + 0.07, 0, 2.45, deep - 0.5, deep - 0.43)
        return
    if one.get("style") == "greek" and one.get("dome") and y > 2.2:  # 白色圓塔與藍色圓頂
        r = min(2.0, y - 0.6)
        e, z, n = s.at(-x + r + 0.5, 0, 0)
        b.drum(WHITE, e, n, z, z + 2.3, r, r, 20)
        bend = np.linspace(0, math.pi / 2, 6)
        for a, c in zip(bend, bend[1:]):
            b.drum(BLUE, e, n, z + 2.3 + r * 0.85 * math.sin(a), z + 2.3 + r * 0.85 * math.sin(c), r * 1.04 * math.cos(a), max(r * 1.04 * math.cos(c), 0.02), 20)
        start = -x + 2 * r + 1.2
    elif one["tin"] and one["fill"] >= 0.8:  # 頂樓鐵皮加蓋：柱子、斜頂，有的圍起半邊
        eave, rise = 2.4, min(1.2, 0.22 * y)
        x0, x1 = -x + edge, x - edge
        if x > 5 and rng.random() < 0.5:
            x1 = x0 + 2 * (x - edge) * rng.uniform(0.45, 0.75)
        shut = rng.random() < 0.55
        gable(tin, x0 - 0.3, x1 + 0.3, y - edge + 0.35, eave, rise)
        for q in np.linspace(x0, x1, max(2, round((x1 - x0) / 3.5) + 1)):
            for side in (-1, 1):
                s.block(STEEL, q - 0.05, q + 0.05, 0, eave, side * (y - edge) - 0.05, side * (y - edge) + 0.05)
        if shut:
            s.block(tin, x0, x1, 0.9, eave, -(y - edge) - 0.03, -(y - edge) + 0.03)
            s.block(tin, x0 - 0.03, x0 + 0.03, 0.9, eave, -(y - edge), y - edge)
            s.block(tin, x1 - 0.03, x1 + 0.03, 0.9, eave, -(y - edge), 0)
        start = x1 + 0.6
    else:
        start = -x + 0.5
    if one["floors"] > 1 and x - start > 2.6 and y > 2:  # 樓梯間
        a, c = start, start + 2.5
        d = min(y - 0.4, 2.2)
        s.block(wall, a, c, 0, 2.5, -y + 0.4, -y + 0.4 + 2 * d - 0.4)
        s.block(PLAIN, a - 0.15, c + 0.15, 2.5, 2.62, -y + 0.25, -y + 0.15 + 2 * d)
        if near:
            s.block(STEEL, c, c + 0.03, 0.05, 2.05, -y + 0.8, -y + 1.6)
        start = c + 0.5
    count = 1 + (x * y > 60) + (x * y > 160) + int(rng.integers(3))  # 水塔常常好幾個排成一列
    for k in range(count):  # 不鏽鋼水塔，架在鐵架上
        at = start + 0.75 + 1.5 * k
        if at > x - 0.8 or y < 1.4:
            break
        e, z, n = s.at(at, 0, -y + 1.15)
        tank = town.look("Tank", (0.55, 0.57, 0.58), 0.25)
        b.drum(tank, e, n, z + 0.75, z + 2.25, 0.56, 0.56, 12 if near else 8)
        b.drum(tank, e, n, z + 2.25, z + 2.45, 0.56, 0.14, 12 if near else 8)
        if near:
            for q in (-0.38, 0.38):
                for d in (-0.38, 0.38):
                    s.block(STEEL, at + q - 0.03, at + q + 0.03, 0, 0.75, -y + 1.15 + d - 0.03, -y + 1.15 + d + 0.03)


def prepare(isle: dict, source, roof: np.ndarray, ground) -> dict:
    """在 isle 的每棟房屋補上外觀需要的資料，並加上店門口的燈。ground(xy) 為地面高度。"""
    import island
    import routes

    ring, homes = routes.sides(isle, streets.Ring(np.array(isle["path"]))), isle["houses"]
    plain = [k for k, x in enumerate(homes) if not (x["temple"] or x.get("pavilion") or x["open"])]
    tree = cKDTree([homes[k]["middle"] for k in plain])
    shape = {k: np.array(homes[k]["p"]) for k in plain}
    known = {"floors": 0, "roofs": 0, "trades": 0, "far": 0, "lower": 0}

    def holder(xy, reach):
        """點落在哪一棟，或離哪一棟最近。"""
        best = None
        for j in tree.query(xy, 12)[1]:
            p = shape[plain[j]]
            inner, far = True, math.inf
            for _, i, u, long, o in sides(p):
                q = xy - i
                inner &= float(q @ o) <= 0
                far = min(far, math.dist(xy, i + u * np.clip(q @ u, 0, long)))
            far = 0 if inner else far
            if best is None or far < best[0]:
                best = far, plain[j]
        return best[1] if best and best[0] <= reach else None

    tagged = set()
    for x, p in source.ways(lambda t: "building" in t):
        t, xy = x["tags"], p[:-1].mean(axis=0)
        k = holder(xy, 0.5)
        if k is None:
            continue
        if str(t.get("building:levels", "")).isdigit():
            homes[k]["floors"] = int(t["building:levels"])
            homes[k]["sure"] = True
            tagged.add(k)
            known["floors"] += 1
        if t["building"] in ("school", "industrial") or t.get("amenity") == "school":
            homes[k]["whole"] = True
            tagged.add(k)
        if t.get("roof:colour") in ROOFS:
            homes[k]["roof"] = t["roof:colour"]
            known["roofs"] += 1
    import landmarks

    found = [(x["tags"], np.array(p)[0]) for x, p in landmarks.dots(source)] + [(x["tags"], p[:-1].mean(axis=0)) for x, p in source.ways(lambda t: "amenity" in t or "shop" in t or "tourism" in t)]
    seen = []
    for tags, xy in found:
        name = trade(tags)
        if not name:
            continue
        if any(name == a and math.dist(xy, c) < 12 for a, c in seen):  # 同一家同時畫成點與房屋
            continue
        k = holder(xy, 22)
        if k is None:
            known["far"] += 1
            continue
        seen.append((name, xy))
        homes[k].setdefault("trades", []).append([BOARD[name], *xy.round(2).tolist()])
        if name in LODGING:
            homes[k]["whole"] = True
            sea = any(w in tags.get("name", "") for w in ("地中海", "大海", "藍", "海景"))
            homes[k]["style"] = "greek" if sea else ("greek", "pastel", "pastel", "modern", "modern")[int(dice(homes[k], 5).integers(5))]
            homes[k]["dome"] = "地中海" in tags.get("name", "") or "大海" in tags.get("name", "")
        known["trades"] += 1
        if name in PUBLIC:
            homes[k]["whole"] = True
            homes[k].setdefault("style", "panel" if homes[k]["floors"] > 1 else "office")
    lamps, styled = [], {}
    for k in plain:
        one, p = homes[k], shape[k]
        luck = dice(one, 4).random(3)
        if k not in tagged and (one["floors"] >= 4 and luck[0] < 0.85 or one["floors"] == 3 and luck[0] < 0.5):  # 島上以低矮的兩三層為主
            one["floors"] = 3 if one["floors"] >= 4 and luck[0] > 0.3 else 2
            known["lower"] += 1
        if "style" not in one and k not in tagged and not one.get("whole") and "trades" not in one:
            long, short, square = max(one["wide"], one["deep"]), min(one["wide"], one["deep"]), one["fill"] > 0.93
            road = ring.near(p)[0].min() < 30
            if square and one["floors"] <= 2 and 11 < long < 24 and 9 < short < 18 and luck[2] < (1 if one["floors"] == 1 else 0.14):  # 三合院
                one |= {"style": "court", "shop": False, "whole": True, "floors": 1}
            elif one["floors"] == 1 and long < 20:
                kind = "old" if luck[1] < 0.35 else "cottage" if luck[1] < 0.58 else "shed" if luck[1] < 0.82 else "office" if luck[1] < 0.92 else None
                if kind:
                    one["style"], one["shop"] = kind, one["shop"] and kind != "old"
            elif one["floors"] == 2 and square and long < 20 and short > 6 and luck[1] < 0.08:
                one |= {"style": "villa", "shop": False, "whole": True}
            elif one["floors"] == 2 and one["tin"] and long < 14 and luck[1] < 0.2:
                one["style"] = "shed"
            elif one["floors"] in (2, 3) and long * short > 50 and luck[1] < (0.24 if road else 0.14):  # 沒有資料的民宿
                one["style"], one["dome"] = ("greek" if luck[2] < 0.3 else "pastel"), bool(luck[2] < 0.1)
        styled[one.get("style", "house")] = styled.get(one.get("style", "house"), 0) + 1
        faces, rooms = [one["front"]], [9.0] * len(p)
        for n, i, u, long, o in sides(p):
            at = np.array([i + u * long * t for t in (0.1, 0.5, 0.9)])
            far, _, j = ring.near(at)
            rooms[n] = round(float(max(far.min() - HALF, 0)), 2)
            to = ring.line[j[1], :2] - at[1]
            out = np.rint(at[1] + o * 0.9 - [island.WEST, island.SOUTH]).astype(int)
            if n != one["front"] and long > 2.6 and far[1] < 16 and to @ o > 0.7 * np.hypot(*to) and not roof[out[1], out[0]]:
                faces.append(n)
        near = [n for n in faces if rooms[n] < 13 and n != one["front"]]
        if near:  # 面向環島公路的一面當正面
            faces = sorted(faces, key=lambda n: rooms[n] if n in near else 99)
            one["front"] = faces[0]
        one["faces"], one["rooms"] = faces, rooms
        one["close"] = bool(ring.near(p)[0].min() < CLOSE)
        if one["close"]:
            parts, walls = layout(one), {n: (i, u, o) for n, i, u, _, o in sides(p)}
            base = float(np.percentile(ground(p), 70)) + 0.12
            for n in shops(one, parts):
                x = parts[n]
                i, u, o = walls[x["k"]]
                room = rooms[x["k"]]
                at = i + u * (x["x0"] + x["x1"]) / 2 + o * min(0.6, max(room - 0.4, 0.15))
                wall = np.rint(i + u * (x["x0"] + x["x1"]) / 2 + o * 0.9 - [island.WEST, island.SOUTH]).astype(int)
                if room < 12 and not roof[wall[1], wall[0]] and all(math.dist(at, q[:2]) > 7 for q in lamps):
                    lamps.append([round(float(v), 3) for v in (*at, base + 2.5, 0, 0.85)])
    isle["objects"].setdefault("flood_down", []).extend(lamps)
    count = {}
    for k in plain:
        count[homes[k]["floors"]] = count.get(homes[k]["floors"], 0) + 1
    return {"facades": len(plain), "facades_close": sum(homes[k]["close"] for k in plain), "from_osm": known, "styles": styled, "floors": dict(sorted(count.items())), "shop_lamps": len(lamps)}


def doors(isle: dict) -> np.ndarray:
    """公路附近每個店門口的位置。"""
    out = []
    for one in isle["houses"]:
        if one.get("close"):
            parts, walls = layout(one), {n: (i, u) for n, i, u, _, _ in sides(np.array(one["p"]))}
            for n in shops(one, parts):
                i, u = walls[parts[n]["k"]]
                out.append(i + u * (parts[n]["x0"] + parts[n]["x1"]) / 2)
    return np.array(out).reshape(-1, 2)


def make(folder: Path, osm: Path, out: Path, data: Path | None = None):
    import clutter
    import export
    import island
    import landmarks
    import routes
    import stalls
    from tir_gis import package

    if out.exists():
        raise ValueError(f"{out} 已存在")
    isle, m = json.loads((folder / "island.json").read_text("utf-8")), island.M
    if any("faces" in x for x in isle["houses"]):
        raise ValueError("已經做過外觀")
    h, roof, street = np.zeros((m, m), "f4"), np.zeros((m, m), bool), np.zeros((m, m), "u1")
    tiles = sorted(folder.glob("tw121_*"))
    for t in tiles:
        a, b = (int(v) * 1000 - o for v, o in zip(t.name.split("_")[1:], (island.WEST, island.SOUTH)))
        cut = np.s_[b : b + 1001, a : a + 1001]
        h[cut] = export._terrain(t / "terrain.tif")
        with np.load(t / "extra.npz") as f:
            roof[cut] = f["roof"] > 0
            street[cut] = f["street"]
    report = prepare(isle, island.Source(osm), roof, lambda q: island.at(h, np.atleast_2d(q)))
    road = streets.Ring(np.array(isle["path"]))
    booths = stalls.place(isle, routes.sides(isle, road), doors(isle), roof, street, h, np.array([island.WEST, island.SOUTH]), road, landmarks.standing(data) if data else ())
    isle["marks"] = isle.get("marks", []) + booths
    things = clutter.place(isle, routes.sides(isle, road), roof, street, h, np.array([island.WEST, island.SOUTH]))
    isle["marks"] += things
    report["stalls"] = {k: n for k in stalls.SIZES if (n := sum(x["form"] == k for x in booths))} | {"on_road": sum("road" in x for x in booths)}
    report["clutter"] = len(things)
    isle["report"] |= report
    for t in tiles:
        (out / t.name).mkdir(parents=True)
        for name in ("terrain.tif", "extra.npz"):
            os.link(t / name, out / t.name / name)
    shutil.copyfile(folder / "land.npz", out / "land.npz")
    package.write_json(out / "island.json", isle)
    print(json.dumps(report, ensure_ascii=False))


def pictures(ffmpeg: Path):
    """重做 signs.jpg 與 tile_normal.jpg。"""
    here, font = Path(__file__).parent, str(streets.FONT).replace("\\", "/").replace(":", "\\:")
    inputs, graph = [], []
    for k, (text, back, fore) in enumerate(BOARDS):
        wide, size = " ".join(text) if len(text) < 4 else text, 92
        inputs += ["-f", "lavfi", "-i", f"color=0x{back}:s=512x128"]
        words = f",drawbox=x=5:y=5:w=502:h=118:color=0x{fore}@0.55:t=3,drawtext=fontfile='{font}':text='{wide}':fontsize={size}:fontcolor=0x{fore}:borderw=2:bordercolor=0x{fore}:x=(w-text_w)/2:y=(h-text_h)/2" if text else ""
        graph.append(f"[{k}]null{words}[v{k}]")
    for text, back, fore in ROUNDS:
        k = len(graph)
        inputs += ["-f", "lavfi", "-i", f"color=0x{back}:s=256x256"]
        size = 104 if len(text) > 1 else 150
        graph.append(f"[{k}]null,drawtext=fontfile='{font}':text='{text}':fontsize={size}:fontcolor=0x{fore}:borderw=3:bordercolor=0x{fore}:x=(w-text_w)/2:y=(h-text_h)/2[v{k}]")
    n, flat = len(graph), len(BOARDS)
    grid = "|".join(f"{k % 4 * 512}_{k // 4 * 128}" if k < flat else f"{(k - flat) % 8 * 256}_{(ROWS - 4) * 128 + (k - flat) // 8 * 256}" for k in range(n))
    subprocess.run([str(ffmpeg), "-v", "error", "-y", *inputs, "-filter_complex", ";".join(graph) + ";" + "".join(f"[v{k}]" for k in range(n)) + f"xstack=inputs={n}:layout={grid}[o]", "-map", "[o]", "-frames:v", "1", "-q:v", "3", str(here / "signs.jpg")], check=True)
    # 小口磚：每塊 24 × 8 公分，圖寬 96 公分
    size, rng = 1024, np.random.default_rng(3)
    y, x = np.mgrid[:size, :size]
    across, down = size // 4, size // 12
    down_n = 12
    row = np.minimum(y * down_n // size, down_n - 1)
    fy = (y * down_n / size - row) * size / down_n
    fx = x % across
    gap = np.minimum(np.minimum(fx, across - fx), np.minimum(fy, size / down_n - fy))
    high = np.clip((gap - 3) / 5, 0, 1) * 5
    tilt = rng.normal(0, 0.035, (2, down_n, 4))
    col = x // across
    nx = -(np.roll(high, -1, 1) - np.roll(high, 1, 1)) / 2 + tilt[0][row, col]
    ny = -(np.roll(high, -1, 0) - np.roll(high, 1, 0)) / 2 + tilt[1][row, col]
    n = np.stack([nx, ny, np.ones_like(nx)], axis=-1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    raw = np.rint((n * 0.5 + 0.5) * 255).astype(np.uint8).tobytes()
    subprocess.run([str(ffmpeg), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size}x{size}", "-i", "-", "-pix_fmt", "yuvj444p", "-q:v", "2", str(here / "tile_normal.jpg")], input=raw, check=True)


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("island", type=Path, nargs="?")
    a.add_argument("--osm", type=Path)
    a.add_argument("--data", type=Path, help="上一份 export.py 的輸出，攤位避開其中的電桿與路燈")
    a.add_argument("--pictures", type=Path, metavar="FFMPEG", help="只重做招牌與磁磚的貼圖")
    a.add_argument("out", type=Path, nargs="?")
    x = a.parse_args()
    if x.pictures:
        pictures(x.pictures)
    elif x.island and x.osm and x.out:
        make(x.island, x.osm, x.out, x.data)
    else:
        a.error("請指定輸入資料夾、--osm 與新資料夾")
