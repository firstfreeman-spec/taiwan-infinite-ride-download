"""小琉球路邊的攤位：推車攤、帆布棚與大陽傘。

位置沒有資料，是依影片中看到的情形推估：店家多的路段、港口與熱門景點旁，放在真的空著的路邊。
多數攤位像實景那樣壓進車道一點，但留出機車與汽車會經過的寬度；不壓到街道、房屋與其他物件，也不擋住店門，路邊停的車讓位給攤位。樣子是看過影片後自行建模，招牌只寫種類。
由 facades.py 在最後呼叫 place，記在 island.json 的 marks（kind 為 stall）；畫在各格的房屋模型裡，export.py 會讓停車、電桿與草木避開。
"""

import math

import numpy as np
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

import facades
import streets
import town

SIZES = {"cart": (2.1, 1.3), "parasol": (2.3, 2.3), "tent": (3.4, 2.5), "long": (5.2, 2.7)}  # 沿路的寬、離路的深，含帆布外緣
FOOD = {"飲料": 4, "冰品": 3, "香腸": 3, "小吃部": 3, "燒烤": 2, "麻花捲": 2, "早餐店": 1}
GOODS = {"伴手禮": 3, "服飾": 3, "浮潛": 1}
SIGHTS = "花瓶岩", "美人洞", "蛤板灣", "烏鬼洞", "白沙觀光港", "大福漁港"
GAP = 0.45  # 不壓車道的攤位，帆布外緣離路緣至少多遠
CLEAR = 2.9  # 離環島公路中線這麼近以內是車子會經過的地方：行駛線 1.75 m，機車再靠邊 0.55 m 加半個車寬
OVER = 0.65  # 有多少攤位壓進車道
CORNER = 14.0  # 離切換路線的街道這麼近就不壓，轉彎的車會經過


def spots(at, face, wide: float, deep: float, step: float = 0.5) -> np.ndarray:
    """攤位佔地上每半公尺一點。face 朝向馬路。"""
    f = np.asarray(face, float)
    r = np.array([-f[1], f[0]])
    x, y = (np.linspace(-v / 2, v / 2, max(2, math.ceil(v / step) + 1)) for v in (wide, deep))
    return np.array([np.asarray(at) + r * a + f * c for a in x for c in y])


def touches(mark: dict, posts: list, room: float = 0.2) -> bool:
    """有沒有電桿、路燈或護欄在攤位的範圍裡。posts 為點位，護欄拆成一點一點。"""
    if not len(posts):
        return False
    f = np.array(mark["face"])
    d = np.asarray(posts) - mark["at"]
    return bool(((np.abs(d @ [-f[1], f[0]]) < mark["size"][0] / 2 + room) & (np.abs(d @ f) < mark["size"][1] / 2 + room)).any())


def place(isle: dict, ring, doors: np.ndarray, roof: np.ndarray, street: np.ndarray, h: np.ndarray, corner, main=None, posts=()) -> list[dict]:
    """決定攤位的位置。doors 為店門口，roof、street、h 以 [北, 東] 排列、每公尺一點。ring 含切換路線，main 只有環島公路。posts 為電桿與路燈。"""
    main = main or ring
    if not len(doors):
        return []
    roof, street = roof.astype("f4"), street.astype("f4")
    pick = lambda grid, q: map_coordinates(grid, (q - corner).T[::-1], order=1, mode="nearest")
    shop = cKDTree(doors)
    sights = [x["at"] for x in isle.get("marks", ()) if x["kind"] in ("sign", "stone") and x.get("title") in SIGHTS]
    famous = cKDTree(np.array(sights)) if sights else None
    solid = [x["at"][:2] for x in isle.get("marks", ())] + [x[:2] for v in isle["objects"].values() for x in v] + [x[:2] for x in posts]
    solid = cKDTree(np.array(solid, float)) if solid else None
    out, taken = [], np.empty((0, 2))
    roads = ring.line
    extra = cKDTree(roads[len(main.line):, :2]) if len(roads) > len(main.line) else None
    k = 0
    while k < len(roads) - 1:
        xy, ahead = roads[k, :2], ring.ahead[k]
        rng = np.random.default_rng([int(abs(v) * 10) for v in xy] + [77])
        step = 5.0
        for side in (-1, 1):
            busy = min(len(shop.query_ball_point(xy, 45)), 6) / 6
            near = famous is not None and famous.query(xy)[0] < 70
            roll = rng.random(5)
            if roll[0] > max(0.55 * busy, 0.3 if near else 0):
                continue
            form = ("cart", "parasol", "tent", "long")[int(rng.choice(4, p=(0.34, 0.24, 0.28, 0.14)))]
            out_side = side * np.array([ahead[1], -ahead[0]])
            for name in dict.fromkeys((form, "cart") if roll[3] < 0.45 else (form,)):  # 放不下就換小一點的
                wide, deep = SIZES[name]
                over = roll[4] < OVER and k < len(main.line) and (extra is None or extra.query(xy)[0] > CORNER)
                edge = CLEAR + 0.05 + 0.35 * roll[1] if over else streets.HALF + GAP + 0.05 + 0.5 * roll[1]
                at = xy + out_side * (edge + deep / 2)
                q = spots(at, -out_side, wide, deep)
                z = pick(h, q)
                clear = (ring.tree.query(q)[0].min() > (CLEAR if over else streets.HALF + GAP - 0.02) and pick(roof, q).max() < 0.02 and pick(street, q).max() < 40 and np.ptp(z) < (0.4 if over else 0.3) and z.min() > 1.2 and shop.query(q)[0].min() > 1.6
                         and (solid is None or solid.query(q)[0].min() > 1.2) and (not len(taken) or cKDTree(taken).query(q)[0].min() > 0.6))
                if clear:
                    kinds = FOOD if name in ("cart", "parasol") or roll[2] < 0.45 else GOODS
                    board = list(kinds)[int(rng.choice(len(kinds), p=np.array(list(kinds.values())) / sum(kinds.values())))]
                    out.append({"kind": "stall", "form": name, "at": at.round(3).tolist(), "face": (-out_side).round(5).tolist(), "board": facades.BOARD[board], "goods": board in GOODS, "seed": int(rng.integers(1 << 30)), "size": [wide, deep]} | ({"road": round(float(main.near(at)[1]) + streets.LIFT, 3)} if over else {}))
                    taken = np.vstack([taken, q])
                    break
        k += round(step / 0.5)
    return out


CANVAS = {"blue": (0.03, 0.13, 0.42), "orange": (0.62, 0.21, 0.03), "green": (0.03, 0.19, 0.12), "red": (0.42, 0.03, 0.03), "white": (0.66, 0.66, 0.63), "maroon": (0.24, 0.03, 0.05), "pink": (0.62, 0.30, 0.36), "lilac": (0.36, 0.27, 0.50), "mint": (0.33, 0.55, 0.46)}
cloth = lambda name: town.look("Canvas_" + name, CANVAS[name], 0.9)
STEEL, FOAM = town.look("Steel", town.STEEL, 0.45), town.look("Wall_foam", (0.72, 0.73, 0.73), 0.9)
LAMP = town.look("LitWarm", town.GLASS, 0.5)


def sheet(s, look, *q):
    """兩面都看得到的一片帆布。"""
    q = [s.at(*v) for v in q]
    s.b.quad(look, *q)
    s.b.quad(look, *q[::-1])


def curtain(s, colors, a, c, high, low):
    """直條紋的帆布簾。a、c 為 (x, d)。"""
    long = math.dist(a, c)
    count = max(3, round(long / 0.16))
    at = lambda t: (a[0] + (c[0] - a[0]) * t, a[1] + (c[1] - a[1]) * t)
    for k in range(count):
        (x0, d0), (x1, d1) = at(k / count), at((k + 1) / count)
        sheet(s, cloth(colors[k % len(colors)]), (x0, low, d0), (x1, low, d1), (x1, high, d1), (x0, high, d0))


def sign(s, board: int, x0, x1, y0, d):
    tall = (x1 - x0) / 4
    s.b.quad(town.look("LitSign", (1, 1, 1), 0.5), s.at(x0, y0, d), s.at(x1, y0, d), s.at(x1, y0 + tall, d), s.at(x0, y0 + tall, d), town.sign(board, 1))
    s.panel(FOAM, x0 - 0.02, x1 + 0.02, y0 - 0.02, y0 + tall + 0.02, d - 0.006)


def wares(s, rng, x0, x1, y, d0, d1, goods: bool):
    """檯面上的東西。"""
    tint = [town.look("Goods_" + k, c, 0.7) for k, c in (("yellow", (0.62, 0.45, 0.04)), ("red", (0.45, 0.04, 0.03)), ("green", (0.12, 0.34, 0.08)), ("cyan", (0.05, 0.33, 0.42)), ("pink", (0.58, 0.20, 0.30)), ("tan", (0.42, 0.28, 0.13)))]
    x = x0
    while x < x1 - 0.1:
        w = float(rng.uniform(0.14, 0.38))
        if rng.random() < 0.85:
            look = tint[int(rng.integers(len(tint)))] if goods or rng.random() < 0.6 else FOAM
            s.block(look, x, min(x + w, x1), y, y + float(rng.uniform(0.08, 0.3)), d0 + 0.05, d1 - 0.05)
        x += w + 0.04


def stool(s, x, d, look):
    s.block(look, x - 0.15, x + 0.15, 0.4, 0.44, d - 0.15, d + 0.15)
    for a in (-0.13, 0.1):
        for c in (-0.13, 0.1):
            s.block(look, x + a, x + a + 0.03, 0, 0.4, d + c, d + c + 0.03)


def canopy(s, look, x, d0, d1, low, high, drop, rim=None):
    """單斜的帆布頂，前緣垂下一截。"""
    sheet(s, look, (-x, low, d1), (x, low, d1), (x, high, d0), (-x, high, d0))
    count = max(4, round(2 * x / 0.3))
    for k in range(count):
        a, c = (-x + 2 * x * v / count for v in (k, k + 1))
        sheet(s, rim if rim and k % 2 else look, (a, low - drop, d1), (c, low - drop, d1), (c, low, d1), (a, low, d1))


def draw(b, mark: dict, ground, spot):
    import landmarks

    rng, xy = np.random.default_rng(mark["seed"]), np.array(mark["at"])
    z = ground(spots(xy, mark["face"], *mark["size"]))
    level = max(float(np.median(z)), mark.get("road", -99))  # 壓在車道上的，不低於路面
    s = landmarks.Stand(b, spot, xy, mark["face"], level)
    x, y = mark["size"][0] / 2, mark["size"][1] / 2
    foot = float(z.min()) - level - 0.05
    pick = lambda *q: q[int(rng.integers(len(q)))]
    form, goods = mark["form"], mark["goods"]
    seat = town.look("Goods_" + pick("red", "cyan"), (0.45, 0.04, 0.03) if rng.random() < 0.5 else (0.05, 0.33, 0.42), 0.7)
    if form == "cart":  # 不鏽鋼推車攤
        body = pick(STEEL, STEEL, cloth("pink"), cloth("orange"), cloth("mint"))
        s.block(body, -0.88, 0.88, 0.28, 0.92, -0.42, 0.30)
        s.block(STEEL, -0.95, 0.95, 0.92, 0.96, -0.46, 0.40)
        for q in (-0.7, 0.62):
            s.block(town.look("Dark", town.DARK), q, q + 0.08, foot, 0.32, -0.3, 0.02)
        for q in (-0.92, 0.88):
            for d in (-0.42, 0.34):
                s.block(STEEL, q, q + 0.04, foot, 2.12, d, d + 0.04)
        canopy(s, cloth(pick("blue", "red", "orange", "green")), x, -y, y, 2.05, 2.35, 0.2, cloth("white"))
        s.block(town.look("Shop", (0.045, 0.042, 0.036), 0.15), -0.8, 0.1, 0.96, 1.36, -0.3, 0.2)
        wares(s, rng, 0.2, 0.85, 0.96, -0.35, 0.3, goods)
        sign(s, mark["board"], -0.8, 0.8, 0.45, 0.32)
        stool(s, float(rng.uniform(-0.5, 0.5)), -y + 0.12, seat)
        s.block(LAMP, -0.6, 0.6, 1.98, 2.02, 0, 0.05)
    elif form == "parasol":  # 大陽傘、小桌與保麗龍箱
        two = pick(("pink", "lilac"), ("blue", "white"), ("mint", "white"), ("red", "white"), ("orange", "white"))
        r, count = 1.12, 8
        s.block(STEEL, -0.025, 0.025, foot, 2.5, -0.025, 0.025)
        for k in range(count):
            a, c = math.tau * k / count, math.tau * (k + 1) / count
            p, q = ((r * math.cos(v), 2.02, r * math.sin(v)) for v in (a, c))
            look = cloth(two[k % 2])
            tip = s.at(0, 2.5, 0)
            b.tri(look, s.at(*p), s.at(*q), tip)
            b.tri(look, s.at(*q), s.at(*p), tip)
            sheet(s, look, (p[0], 1.86, p[2]), (q[0], 1.86, q[2]), q, p)
        s.block(FOAM, -0.75, 0.75, 0.68, 0.72, -0.35, 0.45)
        for q in (-0.7, 0.66):
            s.block(STEEL, q, q + 0.04, foot, 0.68, -0.3, 0.4)
        wares(s, rng, -0.7, 0.7, 0.72, -0.25, 0.4, goods)
        s.block(FOAM, -0.9, -0.35, foot, 0.42, -0.85, -0.45)
        stool(s, 0.35, -0.7, seat)
        sign(s, mark["board"], -0.62, 0.62, 0.36, 0.47)
        s.block(LAMP, -0.08, 0.08, 1.78, 1.9, 0.03, 0.12)
    else:  # 帆布棚：鐵管架、斜頂、背面與側面掛條紋布
        top, stripe = pick("blue", "blue", "green", "orange", "maroon"), pick(("blue", "white", "red"), ("orange", "white"), ("blue", "white"), ("green", "white"))
        low, high = 2.15, 2.75
        ix, back, front = x - 0.2, -y + 0.15, y - 0.35
        poles = [-ix, ix] + ([0.0] if form == "long" else [])
        for q in poles:
            s.block(STEEL, q - 0.03, q + 0.03, foot, high - 0.05, back - 0.03, back + 0.03)
            s.block(STEEL, q - 0.03, q + 0.03, foot, low + 0.05, front - 0.03, front + 0.03)
        for d, up in ((back, high - 0.08), (front, low)):
            s.block(STEEL, -ix, ix, up, up + 0.05, d - 0.025, d + 0.025)
        canopy(s, cloth(top), x, -y, y, low, high, 0.28, cloth("white") if rng.random() < 0.5 else None)
        curtain(s, stripe, (-ix, back), (ix, back), high - 0.1, 0.15)
        for side in (-1, 1):
            if rng.random() < 0.7:
                curtain(s, stripe, (side * ix, back), (side * ix, back + (front - back) * float(rng.uniform(0.5, 1))), low + 0.05, float(rng.uniform(0.2, 0.9)))
        a, c = -ix + 0.15, ix - 0.15
        s.block(cloth(pick("maroon", "blue", "white")), a, c, 0.05, 0.76, front - 0.7, front - 0.12)  # 鋪布的檯子
        s.block(FOAM, a, c, 0.76, 0.79, front - 0.74, front - 0.08)
        wares(s, rng, a + 0.05, c - 0.05, 0.79, front - 0.7, front - 0.1, goods)
        if mark["board"] == facades.BOARD["服飾"]:  # 掛著的衣服
            for q in np.arange(a + 0.1, c - 0.4, 0.42):
                s.block(cloth(pick(*CANVAS)), q, q + 0.34, 1.25, 1.85, back + 0.35, back + 0.38)
        else:
            s.block(STEEL, a, a + 0.75, 0, 1.75, back + 0.1, back + 0.6)  # 冰箱
        wide = min(2 * ix - 0.3, 2.4)
        sign(s, mark["board"], -wide / 2, wide / 2, 0.12 if wide < 1.9 else 0.08, front - 0.1)
        for q in np.linspace(a + 0.4, c - 0.4, 2 if form == "tent" else 3):
            s.block(LAMP, q - 0.05, q + 0.05, low - 0.22, low - 0.1, front - 0.45, front - 0.35)
        stool(s, float(rng.uniform(a + 1.1, c - 0.2)), back + 0.75, seat)
