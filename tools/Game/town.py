"""自製的街景模型：騎樓街屋、電線桿、路燈，以及稻叢用的尺寸。

外形是一般臺灣市鎮的樣子，不對應任何真實店家。街屋正面朝北（−Z），原點在正面牆腳中央，往南（+Z）為屋內。
招牌文字在 signs.jpg，4 欄 16 列，由 facades.py 以 Unreal 附的 Droid Sans Fallback（Apache 2.0）排成。
"""

import json
import math
from dataclasses import replace

import numpy as np

from tir_gis import glb

WALLS = {
    "cream": (0.62, 0.56, 0.45), "white": (0.66, 0.66, 0.63), "pink": (0.55, 0.37, 0.32), "mint": (0.42, 0.52, 0.46),
    "brick": (0.33, 0.14, 0.09), "grey": (0.40, 0.40, 0.38), "ochre": (0.52, 0.38, 0.22),
}
TIN = {"blue": (0.05, 0.13, 0.30), "green": (0.05, 0.20, 0.12), "red": (0.30, 0.06, 0.04), "silver": (0.42, 0.43, 0.43)}
FRAME, GLASS, DARK = (0.60, 0.60, 0.58), (0.025, 0.045, 0.055), (0.03, 0.03, 0.032)
STEEL, POLE = (0.45, 0.46, 0.47), (0.42, 0.41, 0.38)
FLOOR, HALL = 3.3, 3.2  # 樓高、騎樓深

# 名稱：寬、深、樓層、牆色、二樓以上的樣式、屋頂加蓋、招牌、直立招牌
SHOPS = {
    "shop_a": (4.8, 13, 3, "cream", "window", "blue", 0, 5), "shop_b": (4.6, 14, 4, "white", "balcony", None, 1, None),
    "shop_c": (5.2, 12, 2, "grey", "window", "silver", 2, 8), "shop_d": (4.8, 15, 3, "pink", "grille", "green", 3, None),
    "shop_e": (5.6, 13, 4, "mint", "window", None, 4, 11), "shop_f": (4.6, 12, 3, "brick", "balcony", "red", 6, None),
    "shop_g": (5.0, 14, 5, "white", "grille", None, 7, 9), "shop_h": (4.8, 13, 2, "ochre", "balcony", "blue", 10, None),
    "shop_i": (6.0, 14, 3, "white", "window", "green", 12, 13), "shop_j": (4.8, 13, 4, "cream", "grille", "silver", 14, 15),
}


class Build:
    def __init__(self):
        self.rows = {}

    def quad(self, look, a, b, c, d, uv=None):
        """四角由外側看為逆時針。uv 省略時以公尺計。"""
        q = np.array([a, b, c, d], float)
        n = np.cross(q[1] - q[0], q[2] - q[0])
        w, h = np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[3] - q[0])
        self.rows.setdefault(look, []).append((q, n / np.linalg.norm(n), np.array(uv or [(0, h), (w, h), (w, 0), (0, 0)], float)))

    def box(self, look, low, high, skip=""):
        """skip 列出不必畫的面：n 正面、s 背面、w 左、e 右、t 上、b 下。"""
        (x0, y0, z0), (x1, y1, z1) = low, high
        for key, q in {
            "n": [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)], "s": [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)],
            "w": [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], "e": [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)],
            "t": [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)], "b": [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)],
        }.items():
            if key not in skip:
                self.quad(look, *q)

    def drum(self, look, x, z, y0, y1, r0, r1, n=10):
        a = np.linspace(0, math.tau, n + 1)
        ring = lambda r, y: [(x + r * math.cos(t), y, z + r * math.sin(t)) for t in a]
        low, high = ring(r0, y0), ring(r1, y1)
        for k in range(n):
            self.quad(look, low[k + 1], low[k], high[k], high[k + 1])
        for k in range(1, n - 1):
            p = np.array([high[0], high[k + 1], high[k]], float)
            self.rows.setdefault(look, []).append((np.vstack([p, p[2:]]), np.array([0, 1.0, 0]), np.zeros((4, 2))))

    def tube(self, look, x, z, y0, y1, r0, r1, n=20, slant=None):
        """圓柱面，沒有上下蓋，轉角的明暗是連續的，看不出多邊形的稜。
        slant 為 (兩色各多高, 兩色繞一圈升高幾組, 兩色的外觀) 時畫成斜的條紋，條紋就是柱面本身，不另外套一層。"""
        def put(look, corners):  # corners 為 (角度, 高度)，由外側看為逆時針
            q = np.array(corners + corners[-1:] * (4 - len(corners)), float)
            r = r0 + (r1 - r0) * (q[:, 1] - y0) / (y1 - y0)
            c, s = np.cos(q[:, 0]), np.sin(q[:, 0])
            self.rows.setdefault(look, []).append((np.column_stack([x + r * c, q[:, 1], z + r * s]), np.column_stack([c, 0 * c, s]), np.column_stack([-q[:, 0] * r0, -q[:, 1]])))

        for k in range(n):
            a, b = math.tau * k / n, math.tau * (k + 1) / n
            if slant is None:
                put(look, [(b, y0), (a, y0), (a, y1), (b, y1)])
                continue
            tall, turns, looks = slant
            rise = lambda t: -2 * tall * turns * t / math.tau  # 由外側看往右上斜
            for j in range(math.floor((y0 - rise(a)) / tall) - 1, math.ceil((y1 - rise(b)) / tall) + 1):
                q = [(b, j * tall + rise(b)), (a, j * tall + rise(a)), (a, (j + 1) * tall + rise(a)), (b, (j + 1) * tall + rise(b))]
                for edge, side in ((y0, 1), (y1, -1)):  # 超出上下緣的部分切掉
                    kept = []
                    for p, e in zip(q, q[1:] + q[:1]):
                        if side * (p[1] - edge) >= 0:
                            kept.append(p)
                        if (p[1] - edge) * (e[1] - edge) < 0:
                            f = (edge - p[1]) / (e[1] - p[1])
                            kept.append((p[0] + (e[0] - p[0]) * f, edge))
                    q = kept
                for i in range(1, len(q) - 1):
                    if abs((q[i][0] - q[0][0]) * (q[i + 1][1] - q[0][1]) - (q[i + 1][0] - q[0][0]) * (q[i][1] - q[0][1])) * r0 > 1e-5:
                        put(looks[j % 2], [q[0], q[i], q[i + 1]])

    def pack(self, name) -> bytes:
        parts = []
        for (material, colour, rough), items in self.rows.items():
            k = np.arange(len(items))[:, None] * 4
            xyz = np.vstack([i[0] for i in items]).astype("<f4")
            tri = (k + [0, 1, 2, 0, 2, 3]).reshape(-1, 3)
            tri = tri[np.linalg.norm(np.cross(xyz[tri[:, 1]] - xyz[tri[:, 0]], xyz[tri[:, 2]] - xyz[tri[:, 0]]), axis=1) > 1e-7]
            parts.append(glb.Part(material, (*colour, 1.0), xyz,
                                  np.vstack([np.broadcast_to(i[1], (4, 3)) for i in items]).astype("<f4"), np.vstack([i[2] for i in items]).astype("<f4"),
                                  tri.reshape(-1).astype("<u2"), rough))
        return glb.pack(name, parts)


# 晚上會亮的比例與名稱。原本的名稱、幾個頂點算一扇（窗戶左右兩片一起亮）
LIGHTS = {"M_Town_Glass": (8, ((0.28, "M_Town_LitWarm"), (0.12, "M_Town_LitCool"))), "M_Town_Shop": (4, ((0.65, "M_Town_LitShop"),))}


def lit(data: bytes) -> bytes:
    """把一部分窗戶與店面改用另外的材質名稱，白天看起來一樣，天黑時遊戲讓它們發光。依位置決定，每次結果相同。"""
    info = json.loads(data[20 : 20 + int.from_bytes(data[12:16], "little")])
    rough = [m["pbrMetallicRoughness"].get("roughnessFactor", 1.0) for m in info["materials"]]
    out = []
    for part, r in zip(glb.read(data), rough, strict=True):
        part = replace(part, roughness=r)
        if part.material not in LIGHTS:
            out.append(part)
            continue
        size, kinds = LIGHTS[part.material]
        group = np.arange(len(part.positions)) // size
        draw = np.abs(np.sin(np.round(part.positions[::size].astype(float), 1) @ [12.9898, 78.233, 37.719]) * 43758.5453) % 1
        kind = np.searchsorted(np.cumsum([share for share, _ in kinds]), draw, side="right")[group]
        tri = part.indices.reshape(-1, 3)
        for k, name in enumerate([name for _, name in kinds] + [part.material]):
            mine, faces = kind == k, tri[kind[tri[:, 0]] == k]
            if len(faces):
                to = np.cumsum(mine) - 1
                out.append(replace(part, material=name, positions=part.positions[mine], normals=part.normals[mine], uv=None if part.uv is None else part.uv[mine], indices=to[faces].reshape(-1).astype("<u2")))
    return glb.pack(info["meshes"][0].get("name", "house"), out)


def look(kind, colour, rough=0.8):
    return f"M_Town_{kind}", tuple(colour), rough


def sign(index: int, aspect: float):
    """招牌在貼圖中的範圍。aspect 為寬高比，過窄時只取中間。"""
    u, v, h = index % 4 / 4, index // 4 / 16, 1 / 16
    return [(u, v + h), (u + 0.25, v + h), (u + 0.25, v), (u, v)]


def shop(name: str, detail: int) -> bytes:
    """detail 2 近、1 中、0 遠。"""
    wide, deep, floors, wall, style, tin, board, upright = SHOPS[name]
    b, w, top = Build(), wide / 2, FLOOR * floors + 0.3
    side = look("Wall_" + wall, WALLS[wall])
    plain, frame, glass = look("Concrete", WALLS["grey"]), look("Frame", FRAME, 0.6), look("Glass", GLASS, 0.12)
    # 騎樓：兩側柱、天花與退縮的店面
    for s in (-1, 1):
        x0, x1 = sorted((s * w, s * (w - 0.42)))
        b.box(side, (x0, 0, 0), (x1, FLOOR, 0.5), "tb")
    b.box(plain, (-w, 0, HALL), (w, FLOOR, deep), "ntb")
    b.quad(plain, (w, FLOOR, 0), (-w, FLOOR, 0), (-w, FLOOR, HALL), (w, FLOOR, HALL))
    b.quad(look("Shutter", TIN["silver"], 0.5), (w, 0, HALL), (-w, 0, HALL), (-w, FLOOR, HALL), (w, FLOOR, HALL))
    if detail:
        b.quad(look("Shop", (0.045, 0.042, 0.036), 0.15), (0.9, 0.05, HALL - 0.02), (-w + 0.3, 0.05, HALL - 0.02), (-w + 0.3, 2.6, HALL - 0.02), (0.9, 2.6, HALL - 0.02))
    # 樓上牆面
    b.box(side, (-w, FLOOR, 0), (w, top, deep), "bt")
    b.box(plain, (-w, top - 0.02, 0), (w, top, deep), "bnswe")
    if detail:
        b.box(side, (-w, top, 0), (w, top + 0.9, 0.15), "b")
        for s in (-1, 1):
            b.box(side, (min(s * w, s * (w - 0.12)), top, 0.15), (max(s * w, s * (w - 0.12)), top + 0.9, deep), "bn")
    for f in range(1, floors):
        y = FLOOR * f + 0.3
        half = w - 0.55
        front = -0.03
        b.quad(glass, (half, y + 0.75, front), (-half, y + 0.75, front), (-half, y + 2.25, front), (half, y + 2.25, front))
        b.quad(glass, (-w + 0.9, y + 0.8, deep + 0.03), (w - 0.9, y + 0.8, deep + 0.03), (w - 0.9, y + 2.1, deep + 0.03), (-w + 0.9, y + 2.1, deep + 0.03))
        if not detail:
            continue
        for x in np.linspace(-half, half, 4 if wide > 5 else 3):
            b.box(frame, (x - 0.04, y + 0.75, -0.08), (x + 0.04, y + 2.25, 0), "sb")
        for h in (0.70, 2.25):
            b.box(frame, (-half - 0.08, y + h, -0.12), (half + 0.08, y + h + 0.07, 0), "s")
        if style == "balcony" and f > 1:  # 二樓留給招牌
            b.box(side, (-w + 0.05, y - 0.25, -1.1), (w - 0.05, y + 0.75, -0.98), "b")
            b.box(plain, (-w + 0.05, y - 0.35, -1.08), (w - 0.05, y - 0.25, 0), "s")
        elif style == "grille" and detail == 2:
            for x in np.linspace(-half, half, round(2 * half / 0.32) + 1):
                b.box(frame, (x - 0.02, y + 0.6, -0.5), (x + 0.02, y + 2.35, -0.46), "stb")
            for h in (0.6, 1.45, 2.33):
                b.box(frame, (-half, y + h, -0.52), (half, y + h + 0.03, -0.0), "s")
        else:
            b.box(plain, (-half - 0.2, y + 2.4, -0.55), (half + 0.2, y + 2.48, 0), "s")
        if detail == 2 and f > 1:
            x = (-1) ** f * (w - 0.85)
            b.box(look("Machine", (0.58, 0.58, 0.55), 0.6), (x - 0.4, y + 0.02, -0.42), (x + 0.4, y + 0.56, -0.08), "s")
            b.quad(look("Dark", DARK), (x + 0.12, y + 0.08, -0.43), (x - 0.34, y + 0.08, -0.43), (x - 0.34, y + 0.5, -0.43), (x + 0.12, y + 0.5, -0.43))
    # 招牌
    paint, back = look("Sign", (1, 1, 1), 0.5), look("Frame", FRAME, 0.6)
    y0 = FLOOR - 0.35
    b.box(back, (-w + 0.05, y0, -0.3), (w - 0.05, y0 + 1.2, 0), "sn")
    b.quad(paint, (w - 0.05, y0, -0.3), (-w + 0.05, y0, -0.3), (-w + 0.05, y0 + 1.2, -0.3), (w - 0.05, y0 + 1.2, -0.3), sign(board, 1))
    if upright is not None and detail:
        x, y = w - 0.2, FLOOR + 1.6
        b.box(back, (x - 0.12, y, -1.35), (x + 0.12, y + 0.75, -0.15), "we")
        for s in (-1, 1):
            at = x + s * 0.125
            q = [(at, y, -1.35), (at, y, -0.15), (at, y + 0.75, -0.15), (at, y + 0.75, -1.35)]
            b.quad(paint, *(q if s < 0 else [q[1], q[0], q[3], q[2]]), sign(upright, 1))
    # 屋頂：鐵皮加蓋，或樓梯間與水塔
    if tin:
        c, z0, z1 = look("Tin_" + tin, TIN[tin], 0.55), 0.6, deep - 0.4
        ridge, eave = top + 3.5, top + 2.5
        n = w - 0.06  # 在女兒牆的厚度內，不和牆面同一平面
        for s in (-1, 1):
            q = [(0, ridge, z0), (0, ridge, z1), (s * (w + 0.02), eave, z1), (s * (w + 0.02), eave, z0)]
            b.quad(c, *(q[::-1] if s < 0 else q))
            b.quad(c, *([(s * n, top, z0), (s * n, top, z1), (s * n, eave, z1), (s * n, eave, z0)][:: s if s < 0 else -1]))
        for z, turn in ((z0 + 0.2, 1), (z1 - 0.2, -1)):
            b.quad(c, *([(n, top, z), (-n, top, z), (-n, eave, z), (n, eave, z)][::turn]))
            b.quad(c, *([(n, eave, z), (-n, eave, z), (-0.01, ridge, z), (0.01, ridge, z)][::turn]))
    else:
        b.box(side, (-w + 0.06, top, deep - 4.5), (0.2, top + 2.7, deep - 0.5), "b")
        b.drum(look("Tank", (0.55, 0.57, 0.58), 0.25), w - 1.2, deep - 2.6, top + 0.5, top + 2.3, 0.65, 0.62, 12 if detail == 2 else 6)
        if detail == 2:
            for x, z in ((-0.4, -0.4), (0.4, -0.4), (0.4, 0.4), (-0.4, 0.4)):
                b.box(back, (w - 1.2 + x - 0.04, top, deep - 2.6 + z - 0.04), (w - 1.2 + x + 0.04, top + 0.55, deep - 2.6 + z + 0.04), "tb")
    return b.pack(name)


ARM = 9.3  # 橫擔高度
WIRES = [(-0.85, ARM + 0.22), (0.0, ARM + 0.55), (0.85, ARM + 0.22), (0.0, 7.0)]  # 電線相對桿位的左右與高度


HAZARD = look("Wall_hazard_yellow", (0.52, 0.30, 0.03)), look("Wall_hazard_black", (0.028, 0.028, 0.030))  # 油漆褪色；Wall_ 開頭會用有髒污的材質


def pole(name: str, box: bool, sides: int = 20) -> bytes:
    """水泥電桿，由下到上是同一根圓柱。橫擔沿東西向，電線走南北向。
    下段照實景漆成斜的黃黑條紋，一路到地面，約 1.8 m 高；上方是藍色的桿號牌。"""
    b, grey, steel = Build(), look("Concrete", POLE), look("Steel", STEEL, 0.5)
    foot, paint, top = -0.3, 1.8, 10.2
    wide = lambda y: 0.17 - 0.07 * (y - foot) / (top - foot)
    b.tube(None, 0, 0, foot, paint, wide(foot), wide(paint), sides, (0.175, 2, HAZARD))
    b.tube(grey, 0, 0, paint, top, wide(paint), wide(top), sides)
    b.drum(grey, 0, 0, top - 0.01, top, wide(top), wide(top), sides)
    if sides > 10:
        for middle in (math.pi / 2, -math.pi / 2):  # 桿號牌貼著桿面，朝兩個來車方向
            r, turn = wide(2.1) + 0.004, np.linspace(middle - 0.36, middle + 0.36, 5)
            at = lambda t, y: (r * math.cos(t), y, r * math.sin(t))
            for a, c in zip(turn, turn[1:]):
                b.quad(look("Plate", (0.02, 0.09, 0.32), 0.5), at(c, 2.0), at(a, 2.0), at(a, 2.36), at(c, 2.36))
    b.box(steel, (-1.0, ARM - 0.05, -0.05), (1.0, ARM + 0.05, 0.05))
    for x, y in WIRES[:3]:
        b.box(look("Porcelain", (0.55, 0.53, 0.50), 0.3), (x - 0.05, y - 0.22, -0.05), (x + 0.05, y, 0.05), "b")
    if box:
        for x in (-0.55, 0.55):
            b.drum(look("Machine", (0.45, 0.47, 0.45), 0.5), x, -0.1, 7.6, 8.6, 0.26, 0.26, 10 if sides < 20 else 16)
        b.box(steel, (-0.85, 7.5, -0.2), (0.85, 7.6, 0.1))
    return b.pack(name)


def lamp(sides: int = 16) -> bytes:
    """路燈。燈臂朝北，伸向車道。"""
    b, steel = Build(), look("Steel", STEEL, 0.4)
    b.tube(steel, 0, 0, -0.2, 8.6, 0.10, 0.06, sides)
    b.box(steel, (-0.04, 8.5, -2.2), (0.04, 8.6, 0.05))
    b.box(look("Machine", (0.5, 0.5, 0.48), 0.5), (-0.16, 8.45, -2.9), (0.16, 8.6, -2.1), "b")
    b.quad(look("Lens", (0.8, 0.78, 0.7), 0.3), (-0.14, 8.45, -2.85), (0.14, 8.45, -2.85), (0.14, 8.45, -2.15), (-0.14, 8.45, -2.15))
    return b.pack("lamp")


def build() -> dict[str, list[bytes]]:
    """各模型由近到遠的版本。"""
    out = {name: [shop(name, k) for k in (2, 1, 0)] for name in SHOPS}
    return out | {"pole": [pole("pole", False, k) for k in (20, 10, 6)], "pole_box": [pole("pole_box", True, k) for k in (20, 10, 6)], "lamp": [lamp(k) for k in (16, 8, 5)]}
