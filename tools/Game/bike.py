"""騎士眼前的車頭，造型參考 2026 年式三陽迪爵 125 白色與負責人 2026-12-26 的行車影片，不含商標。

座標為右、上、前（公尺，由騎士眼睛起算；攝影機實際掛在胸前，見 LOWER、FORTH），寫出時轉成 +X 右、+Y 上、−Z 前。
位置照影片的構圖擺放。鏡面與指針另存一檔，遊戲才能分別處理。
"""

import numpy as np

from tir_gis import glb

WHITE = "M_Bike_White", (0.72, 0.73, 0.77, 1.0), 0.35
BLACK = "M_Bike_Black", (0.022, 0.022, 0.024, 1.0), 0.5
RUBBER = "M_Bike_Rubber", (0.006, 0.006, 0.006, 1.0), 0.9
STEEL = "M_Bike_Steel", (0.03, 0.03, 0.032, 1.0), 0.3
FACE = "M_Bike_Face", (0.15, 0.19, 0.20, 1.0), 0.35
RING = "M_Bike_Ring", (0.42, 0.46, 0.48, 1.0), 0.35
MARK = "M_Bike_Mark", (0.8, 0.8, 0.78, 1.0), 0.8
RED = "M_Bike_Red", (0.75, 0.05, 0.02, 1.0), 0.7
AMBER = "M_Bike_Amber", (0.45, 0.14, 0.02, 1.0), 0.7
GREEN = "M_Bike_Green", (0.02, 0.3, 0.12, 1.0), 0.6
BLUE = "M_Bike_Blue", (0.02, 0.06, 0.4, 1.0), 0.6
# 儀表裡晚上會亮的零件。遊戲依名稱中的 Dial 找到它們，天黑時換成會發光的材質
LIT = "M_Bike_DialMark", (0.8, 0.74, 0.60, 1.0), 0.8
LCD = "M_Bike_DialLcd", (0.40, 0.43, 0.38, 1.0), 0.5
HOT = "M_Bike_DialRed", (0.75, 0.05, 0.02, 1.0), 0.7
HAND = "M_Bike_DialHand", (0.75, 0.10, 0.02, 1.0), 0.7
HIGH = "M_Bike_DialHigh", (0.03, 0.05, 0.14, 1.0), 0.6
GLASS = "M_Bike_Glass", (0.0, 0.0, 0.0, 1.0), 0.9
LOOK = 9.0  # 騎士視線朝下的度數，與 TirRider.cpp 的 Pitch 相同
LOWER, FORTH = 0.09, 0.12  # 攝影機比眼睛低、往前幾公尺，與 TirRider.h 的 Lower、Forth 相同。只用來對準後照鏡
BULGE = 1.3  # 鏡面微凸的曲率半徑（公尺）

# 儀表面朝後上方傾斜 45 度。面上一點以「右、往上、離開面板」表示
LIFT = 0.050  # 握把與後照鏡座跟著儀表一起抬高
CENTRE = np.array([0, -0.285 + LIFT, 0.655])
RIGHT = np.array([1.0, 0, 0])
UP = np.array([0, 1, 1]) / 2**0.5
OUT = np.array([0, 1, -1]) / 2**0.5
WIDER = 1.14  # 儀表放大到影片中的比例
PIVOT = -0.03  # 時速表軸心在面板中央偏左


def level(points):
    """水平座標（右、離眼睛的高低、前）轉成視線朝下的座標。"""
    p, a = np.asarray(points, float), np.radians(LOOK)
    return np.stack([p[..., 0], p[..., 1] * np.cos(a) + p[..., 2] * np.sin(a), p[..., 2] * np.cos(a) - p[..., 1] * np.sin(a)], axis=-1)


EYE = level([0, -LOWER, FORTH])  # 攝影機的位置


class Model:
    def __init__(self):
        self.parts = {}

    def add(self, look, points, faces, hint=None):
        """hint 為每個頂點大致朝外的方向，用來統一正面並算平滑法線。"""
        p, f = np.asarray(points, float), np.asarray(faces, int)
        f = f[np.linalg.norm(np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]]), axis=1) > 1e-10]
        n = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
        if hint is not None:
            flip = (n * np.asarray(hint, float)[f].sum(axis=1)).sum(axis=1) < 0
            f[flip], n[flip] = f[flip][:, ::-1], -n[flip]
        v = np.zeros_like(p)
        for k in range(3):
            np.add.at(v, f[:, k], n)
        v /= np.maximum(np.linalg.norm(v, axis=1), 1e-12)[:, None]
        self.parts.setdefault(look, []).append((p, v, f))

    def bent(self, look, points, faces, normals):
        """自訂法線的面，例如看起來是平的凸面鏡。"""
        p, f = np.asarray(points, float), np.asarray(faces, int).copy()
        turn = (np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]]) * normals[f].sum(axis=1)).sum(axis=1) < 0
        f[turn] = f[turn][:, ::-1]
        self.parts.setdefault(look, []).append((p, normals, f))

    def flat(self, look, outline, facing):
        """平面多邊形，由中心向外分成三角形。"""
        p = np.vstack([np.mean(outline, axis=0), outline])
        k = np.arange(len(outline))
        self.add(look, p, np.stack([0 * k, k + 1, (k + 1) % len(k) + 1], axis=1), np.broadcast_to(facing, p.shape))

    def skin(self, look, rings, closed=True, inside=None):
        """把相同點數的斷面接成曲面。"""
        rings = np.asarray(rings, float)
        m, n = rings.shape[:2]
        a = np.arange(m * n).reshape(m, n)
        b = np.roll(a, -1, axis=1) if closed else a[:, 1:]
        a = a if closed else a[:, :-1]
        q = [x.reshape(-1) for x in (a[:-1], b[:-1], b[1:], a[1:])]
        middle = rings.mean(axis=1, keepdims=True) if inside is None else np.asarray(inside, float)
        self.add(look, rings.reshape(-1, 3), np.concatenate([np.stack([q[0], q[1], q[2]], 1), np.stack([q[0], q[2], q[3]], 1)]),
                 (rings - middle).reshape(-1, 3))

    def tube(self, look, path, radii, n=18):
        path = np.asarray(path, float)
        radii = np.broadcast_to(radii, len(path))
        along = np.gradient(path, axis=0)
        along /= np.linalg.norm(along, axis=1)[:, None]
        side = np.cross(along, [0.13, 0.2, 1.0])
        side /= np.linalg.norm(side, axis=1)[:, None]
        other = np.cross(along, side)
        t = np.linspace(0, 2 * np.pi, n, endpoint=False)
        rings = [c + r * (np.outer(np.cos(t), s) + np.outer(np.sin(t), o)) for c, r, s, o in zip(path, radii, side, other)]
        self.skin(look, rings)
        self.flat(look, rings[0], -along[0])
        self.flat(look, rings[-1], along[-1])

    def pack(self, name):
        out = []
        for (material, colour, rough), items in self.parts.items():
            base = np.cumsum([0] + [len(p) for p, _, _ in items])
            p, v = (np.concatenate([i[k] for i in items]) * [1, 1, -1] for k in (0, 1))
            f = np.concatenate([i[2] + b for i, b in zip(items, base)])[:, ::-1]
            out.append(glb.Part(material, colour, p.astype("<f4"), v.astype("<f4"), None, f.reshape(-1).astype("<u2"), rough))
        return glb.pack(name, out)


def rounded(corners, times=3):
    """削角，讓多邊形的轉角變圓。"""
    p = np.asarray(corners, float)
    for _ in range(times):
        q = np.roll(p, -1, axis=0)
        p = np.stack([0.8 * p + 0.2 * q, 0.2 * p + 0.8 * q], axis=1).reshape(-1, p.shape[1])
    return p


def curve(points, n=14):
    """通過各點的平滑曲線。"""
    p = np.asarray(points, float)
    p = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = []
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        t = np.linspace(0, 1, n, endpoint=False)[:, None]
        out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t**2 + (3 * b - a - 3 * c + d) * t**3))
    return np.vstack([*out, p[-2]])


def face(right, up, out=0.0):
    return CENTRE + np.multiply.outer(right, RIGHT) + np.multiply.outer(up, UP) + np.multiply.outer(np.zeros(np.shape(right)) + out, OUT)


def line(model, look, a, b, wide, out):
    """面板上的一條短線。"""
    a, b = np.array(a, float), np.array(b, float)
    side = np.array([a[1] - b[1], b[0] - a[0]]) / np.linalg.norm(b - a) * wide / 2
    q = np.array([a - side, b - side, b + side, a + side])
    model.flat(look, face(q[:, 0], q[:, 1], out), OUT)


_STROKES = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "F": "afge", "E": "afged"}
_ENDS = {"a": (0, 2, 1, 2), "b": (1, 2, 1, 1), "c": (1, 1, 1, 0), "d": (0, 0, 1, 0), "e": (0, 1, 0, 0), "f": (0, 2, 0, 1), "g": (0, 1, 1, 1)}


def text(model, look, word, at, high, out, wide=0.5):
    w = high * wide
    gap = w + high * 0.25
    left = at[0] - (len(word) * gap - high * 0.25) / 2
    for k, letter in enumerate(word):
        for s in _STROKES[letter]:
            x0, y0, x1, y1 = _ENDS[s]
            o = np.array([left + k * gap, at[1] - high / 2])
            line(model, look, o + [x0 * w, y0 * high / 2], o + [x1 * w, y1 * high / 2], high * 0.17, out)


def cowl(model):
    """黑色內罩與白色前罩。騎士看得到白色上緣，前方整片在視線之外。"""
    x = np.linspace(-0.25, 0.25, 61)
    r = np.abs(x) / 0.25
    top = 0.084 - 0.068 * r**1.12  # 中央尖起，往兩側斜下
    low = np.full_like(x, -0.12) + 0.075 * r**2
    dip = 0.016 * r**2  # 兩側往前收
    rear = []
    for up, out in ((0, -0.02), (0.05, -0.002), (0.5, 0), (0.93, 0), (0.985, -0.002), (1, -0.008)):
        rear.append(face(x, low + (top - low) * up, out - dip))
    model.skin(BLACK, np.swapaxes(rear, 0, 1), closed=False, inside=np.swapaxes(rear, 0, 1) - OUT)
    lip = rear[-1]
    size = (1 - 0.55 * r**2)[:, None]
    shell = [lip + size * [0, y, z] for y, z in ((-0.002, 0.002), (0.007, 0.004), (0.017, 0.016), (0.024, 0.036), (0.022, 0.06), (0.008, 0.082), (-0.05, 0.1))]
    core = lip + np.array([0, -0.05, 0.04])
    model.skin(WHITE, np.swapaxes(shell, 0, 1), closed=False, inside=np.repeat(core[:, None], len(shell), axis=1))


def dial(model):
    shape = rounded([(-0.092, 0.004), (-0.066, 0.044), (0.0, 0.054), (0.066, 0.044), (0.092, 0.004), (0.058, -0.040), (0.0, -0.050), (-0.058, -0.040)]) * WIDER
    rings = [face(shape[:, 0] * s, shape[:, 1] * s, o) for s, o in ((1.12, 0.0), (1.09, 0.007), (1.04, 0.008), (1.0, 0.002))]
    model.skin(BLACK, rings, inside=np.array(rings) - OUT)
    model.flat(FACE, face(shape[:, 0], shape[:, 1], 0.002), OUT)
    marks(model)


def marks(model):
    """儀表上的刻度、數字與燈號。"""
    t = np.linspace(0, 2 * np.pi, 49)
    for r in (0.0318, 0.0475):  # 時速表的銀色外圈
        for a, b in zip(t, t[1:]):
            line(model, RING, (PIVOT + r * np.cos(a), r * np.sin(a)), (PIVOT + r * np.cos(b), r * np.sin(b)), 0.0009, 0.0024)
    for v in range(0, 141, 5):
        # 0 在正下方，順時針，每 20 公里 30 度
        a = np.radians(-90 - v * 1.5)
        d = np.array([np.cos(a), np.sin(a)])
        o = np.array([PIVOT, 0])
        big = v % 20 == 0
        line(model, RED if v >= 100 else MARK, o + d * (0.0235 if big else 0.0265), o + d * 0.030, 0.0014 if big else 0.0008, 0.0028)
        if big:
            text(model, MARK, str(v), o + d * [0.0385, 0.0365], 0.0062, 0.0028)
    # 右側油表與燈號
    o = np.array([0.055, 0.010])
    for k in range(5):
        a = np.radians(200 - k * 32)
        d = np.array([np.cos(a), np.sin(a)])
        line(model, RED if k == 0 else MARK, o + d * 0.012, o + d * 0.017, 0.0013, 0.0028)
    text(model, RED, "E", o + [-0.022, -0.008], 0.0055, 0.0028)
    text(model, MARK, "F", o + [0.014, 0.018], 0.0055, 0.0028)
    line(model, RED, o, o + [0.002, 0.0145], 0.0014, 0.0034)
    line(model, AMBER, (0.010, 0.022), (0.034, 0.022), 0.0085, 0.0026)
    t = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    for look, x, y in ((GREEN, 0.012, -0.024), (BLUE, 0.029, -0.024), (AMBER, 0.046, -0.022)):
        model.flat(look, face(x + 0.0042 * np.cos(t), y + 0.0042 * np.sin(t), 0.0028), OUT)


def handle(model, s):
    """握把、煞車拉桿與開關座。s 為 −1 左、1 右。"""
    bar = np.array([[0.225, -0.292, 0.665], [0.275, -0.296, 0.650], [0.42, -0.306, 0.600]]) * [s, 1, 1] + [0, LIFT, 0]
    model.tube(BLACK, [bar[0], (bar[0] + bar[1]) / 2, bar[1]], [0.027, 0.026, 0.022])
    model.tube(RUBBER, np.linspace(bar[1], bar[2], 23), np.where(np.arange(23) % 2, 0.0165, 0.0178))
    model.tube(BLACK, [bar[2], bar[2] + (bar[2] - bar[1]) * 0.07], 0.0195)
    model.tube(STEEL, curve([(s * 0.235, -0.283, 0.700), (s * 0.29, -0.283, 0.712), (s * 0.36, -0.290, 0.692), (s * 0.425, -0.294, 0.664)]) + [0, LIFT, 0], 0.0058)
    end = np.array([s * 0.425, -0.294 + LIFT, 0.664])
    model.tube(STEEL, end + np.outer([-0.009, -0.005, 0, 0.005, 0.009], [s, 0, 0]), [0.003, 0.008, 0.0095, 0.008, 0.003])
    at = np.array([s * 0.205, 0.0])
    q = rounded([(-0.014, -0.010), (0.014, -0.010), (0.014, 0.010), (-0.014, 0.010)], 2)
    rings = [face(at[0] + q[:, 0] * k, at[1] + q[:, 1] * k, o) for k, o in ((1.15, -0.014), (1.0, -0.006), (0.92, -0.004))]
    model.skin(STEEL, rings, inside=np.array(rings) - OUT)
    model.flat(STEEL, rings[-1], OUT)
    line(model, MARK if s < 0 else AMBER, at + [-0.006, 0], at + [0.006, 0], 0.002, -0.0032)


def aim(middle, s):
    """鏡面角度：看到正後方略偏外側的路面。騎士視線朝下 9 度，再往下 4 度才會同時看到路與地平線。"""
    back = np.array([s * 0.12, -np.sin(np.radians(LOOK + 4)), -np.cos(np.radians(LOOK + 4))]) - (middle - EYE) / np.linalg.norm(middle - EYE)
    return back / np.linalg.norm(back)


def mirror(model, glass, s):
    """六角圓角的黑框後照鏡。鏡面單獨一片，遊戲在上面貼手機畫面。"""
    middle = np.array([s * 0.485, -0.020, 0.68])
    back = aim(middle, s)
    right = np.cross([0, 1.0, 0], back)
    right *= np.sign(right[0]) / np.linalg.norm(right)
    up = np.cross(back, right)
    up *= np.sign(up[1])
    shape = rounded(np.array([(-0.50, -0.06), (-0.30, 0.42), (0.36, 0.50), (0.50, 0.20), (0.28, -0.42), (-0.22, -0.50)]) * [0.225, 0.130])

    def ring(scale, out):
        return middle + np.outer(shape[:, 0] * scale * s, right) + np.outer(shape[:, 1] * scale, up) + out * back

    shell = [ring(k, o) for k, o in ((0.93, 0.0), (0.955, 0.0045), (0.985, 0.0045), (1.0, 0.0), (1.0, -0.010), (0.93, -0.024), (0.72, -0.038), (0.35, -0.045))]
    core = middle - back * 0.012
    hint = np.broadcast_to(core, np.shape(shell)).copy()
    hint[0:2] = np.array(shell[0:2]) + (np.array(shell[0:2]) - middle) * 0.3 - back * 0.01  # 框的內側朝向鏡面中央
    model.skin(BLACK, shell, inside=hint)
    model.flat(BLACK, shell[-1], -back)
    face_of = np.vstack([middle + 0.0006 * back, ring(0.935, 0.0006)])
    bent = back + (face_of - middle) / BULGE
    k = np.arange(len(shape))
    glass.bent(GLASS, face_of, np.stack([0 * k, k + 1, (k + 1) % len(k) + 1], axis=1), bent / np.linalg.norm(bent, axis=1)[:, None])
    foot = np.array([s * 0.215, -0.268 + LIFT, 0.705])
    joint = middle - right * s * 0.085 * np.sign(right[0]) - up * 0.030 - back * 0.022
    model.tube(BLACK, [foot, foot + [s * 0.002, 0.020, 0], foot + [s * 0.005, 0.040, 0]], [0.0135, 0.0115, 0.0085])
    model.tube(STEEL, curve([foot + [s * 0.004, 0.034, 0], foot + [s * 0.030, 0.085, 0.0], joint - right * s * 0.02 - up * 0.012, joint + right * s * 0.012]), 0.0055)


def front(model):
    """兩側的開關座。"""
    block(model, BLACK, [0.215, -0.205, 0.60], 0.036, 0.085, 0.045, 4)
    block(model, BLACK, [-0.205, -0.228, 0.60], 0.036, 0.060, 0.045, 0)


def shield(model):
    """龍頭下方的車身：黑色內側擋板、白色外緣、置物箱、掛勾與鑰匙孔。轉龍頭時不會跟著轉。"""
    # 離地高度、半寬、離眼睛的前後距離
    high, wide, ahead = curve([(1.08, 0.17, 0.600), (0.95, 0.215, 0.640), (0.80, 0.245, 0.660), (0.55, 0.245, 0.655), (0.25, 0.215, 0.620)], 10).T
    across = np.linspace(-1, 1, 41)

    def at(h, x, lift=0.0):
        """擋板表面上一點，x 為公尺，lift 為離開板面朝向騎士的距離。"""
        half = np.interp(-h, -high, wide)
        r = np.abs(x) / half
        return level(np.stack(np.broadcast_arrays(x, h - 1.45, np.interp(-h, -high, ahead) + 0.075 * r**3 - lift), axis=-1))

    rows = np.stack([at(h, across * w) for h, w in zip(high, wide)])
    model.skin(BLACK, rows, closed=False, inside=rows + [0, 0, 1.0])
    for s in (-1, 1):
        model.tube(WHITE, np.stack([at(h, s * w) for h, w in zip(high, wide)]), 0.013)
    # 置物箱蓋：微微凸起，四周有斜邊
    lid = rounded(np.array([(-0.135, 0.70), (0.135, 0.70), (0.145, 0.885), (-0.145, 0.885)]), 2)
    middle = np.array([0, 0.795])
    rings = np.stack([at((middle + (lid - middle) * k)[:, 1], (middle + (lid - middle) * k)[:, 0], out) for k, out in ((1.03, -0.002), (1.0, 0.007), (0.975, 0.010), (0.5, 0.011), (0.02, 0.011))])
    model.skin(BLACK, rings, inside=rings + [0, 0, 1.0])
    model.tube(STEEL, np.stack([at(0.845, x, 0.013) for x in (-0.022, 0.0, 0.022)]), 0.005, 10)
    model.tube(BLACK, np.stack([at(0.945, 0.0, 0.0), at(0.935, 0.0, 0.030), at(0.950, 0.0, 0.040)]), 0.008, 12)
    model.tube(STEEL, np.stack([at(0.975, 0.105, -0.002), at(0.975, 0.105, 0.010)]), 0.016)


def block(model, look, at, wide, high, deep, tilt, corner=0.2):
    """削角的方塊，正面朝向騎士。tilt 為順時針角度。"""
    q = rounded(np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)]) * [wide / 2, high / 2], 2)
    return plate(model, look, at, q, deep, tilt)


def plate(model, look, at, outline, deep, tilt):
    a = np.radians(tilt)
    turn = np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
    ring = lambda k, z: np.column_stack([(outline * k) @ turn.T + np.array(at[:2]), np.full(len(outline), at[2] + z)])
    rings = [ring(0.95, -deep / 2), ring(1.0, -deep / 2 + 0.003), ring(1.0, deep / 2)]
    model.skin(look, rings, inside=np.broadcast_to(np.array(at), np.shape(rings)))
    model.flat(look, rings[0], [0, 0, -1.0])
    model.flat(look, rings[-1], [0, 0, 1.0])


def hand(needle):
    """指針，以軸心為原點，朝下為 0。"""
    q = np.array([(-0.0011, 0.006), (0.0011, 0.006), (0.0004, -0.0275), (-0.0004, -0.0275)])
    needle.flat(RED, np.outer(q[:, 0], RIGHT) + np.outer(q[:, 1], UP) + OUT * 0.005, OUT)
    t = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    needle.flat(BLACK, np.outer(0.0038 * np.cos(t), RIGHT) + np.outer(0.0038 * np.sin(t), UP) + OUT * 0.006, OUT)


def build() -> dict[str, bytes]:
    body, glass, needle, lower = Model(), Model(), Model(), Model()
    shield(lower)
    front(body)
    cowl(body)
    dial(body)
    for s in (-1, 1):
        handle(body, s)
        mirror(body, glass, s)
    hand(needle)
    return {"bike": body.pack("bike"), "bike_needle": needle.pack("bike_needle"), "bike_glass": glass.pack("bike_glass"), "bike_body": lower.pack("bike_body")}
