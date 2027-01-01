"""把負責人提供的整車模型（來源資料，不放進儲存庫）做成遊戲的車頭，放進轉好的素材資料夾。

    python tools/Game/scooter.py --blender <blender.exe> --work <暫存資料夾> <模型.fbx> <轉好的素材>

模型是一整塊、沒有貼圖。這裡沿著零件的接縫分塊再上色，儀表照實拍影片重畫，鏡面沿用 bike.py。
輸出 bike*.glb 與 bike.json（指針與握把的位置）。之後要用 arms.py 重做雙手。
模型座標為右、上、前（公尺），與 bike.py 相同。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

GAUGE = np.array([0, 1.1005, 0.2885])  # 模型的儀表中心
AT = np.array([0, -0.335, 0.610])  # 儀表中心放在眼睛前方何處（水平座標），照實拍影片的構圖
SCALE = 1.09  # 握把寬度對準影片
LIP = 0.016  # 上緣白邊往騎士這側加寬多少，照影片的寬度
NOSE = 8  # 車頭以儀表為中心仰起幾度，才看得到上緣的白邊
STEM = np.array([0, 0.9016, 0.395])  # 轉向柱通過龍頭與車身接縫的一點
AXIS = np.array([0, np.cos(np.radians(28)), -np.sin(np.radians(28))])  # 轉向柱往後傾 28 度，由前叉量出；接縫正好與它垂直
NECK = 0.085  # 頸部的半徑
JOINT = np.array([0.272, 1.228, 0.307])  # 後照鏡與支架相接的位置
INWARD = 0.8  # 後照鏡往內轉到正對攝影機的幾成
GROW = 1.0  # 後照鏡放大的倍數，由支架末端往外長。負責人 2026-12-28 試過 2 倍後改回原本大小
WIDE = 0.090  # 儀表面半寬
# 儀表面的外形，以半寬為 1。上緣拱起、兩側有尖角，照實拍影片描出；模型原本是橢圓
OUTLINE = [(0, 0.56), (0.36, 0.53), (0.70, 0.41), (0.98, 0.24), (1.0, 0.10), (0.84, -0.42), (0.60, -0.50), (0, -0.52)]
HUB = np.array([-0.20, -0.06])  # 時速指針的軸心
ZERO, SPREAD = 225, 1.25  # 時速 0 的方向（度，逆時針由右算起），每公里順時針轉幾度
# 模型上一點與它所在的零件。沒有列出的都是黑色
SEEDS = {
    "WHITE": [(0, 0.75, 0.62), (0, 1.14, 0.42), (0.19, 0.60, 0.60), (-0.19, 0.60, 0.60), (0.12, 1.06, 0.42), (-0.12, 1.06, 0.42)],
    "RING": [(0, 1.05, 0.46)],
}
INNER = [(0, 0.62, 0.36), (0, 0.78, 0.42), (0.12, 0.90, 0.40), (-0.12, 0.90, 0.40)]  # 騎士這一側的擋板，黑色


def split(v, f, bend=7, least=1.5e-4):
    """沿接縫分塊：相鄰兩面的夾角小於 bend 度算同一塊，太小的塊併入接縫最緩的鄰居。"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    area = np.linalg.norm(n, axis=1) / 2
    n /= np.maximum(2 * area, 1e-15)[:, None]
    e = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    order = np.lexsort((e[:, 1], e[:, 0]))
    e, own = e[order], np.tile(np.arange(len(f)), 3)[order]
    same = (e[1:] == e[:-1]).all(axis=1)
    a, b, e = own[:-1][same], own[1:][same], e[1:][same]
    long = np.linalg.norm(v[e[:, 0]] - v[e[:, 1]], axis=1)
    angle = np.degrees(np.arccos(np.clip((n[a] * n[b]).sum(axis=1), -1, 1)))
    near = angle < bend
    count, part = connected_components(coo_matrix((np.ones(near.sum()), (a[near], b[near])), shape=(len(f),) * 2), directed=False)
    weight = np.tile(long * np.exp(-angle / 12), 2)
    for _ in range(60):
        size = np.bincount(part, area, minlength=count)
        p, q = np.concatenate([part[a], part[b]]), np.concatenate([part[b], part[a]])
        go = (p != q) & (size[p] < least) & ((size[q] >= least) | (size[q] > size[p]))
        if not go.any():
            break
        links = coo_matrix((weight[go], (p[go], q[go])), shape=(count, count)).tocsr()
        found = links.max(axis=1).toarray().ravel() > 0
        to = np.where(found, np.asarray(links.argmax(axis=1)).ravel(), np.arange(count))
        for _ in range(20):
            to = to[to]
        part = to[part]
    return part, area, n


def on_dial(c, n, reach=1.0):
    """錶面上的面：與錶面同高、同方向，並在橢圓範圍內。"""
    out, up = np.array([0, 0.83, -0.557]), np.array([0, 0.557, 0.83])
    d = c - GAUGE
    return (n @ out > 0.95) & (np.abs(d @ out) < 0.008) & ((d[:, 0] / 0.086) ** 2 + (d @ up / 0.050) ** 2 < reach**2)


def shape(times=3):
    import bike

    right = np.array(OUTLINE, float)
    return bike.rounded(np.vstack([right, right[-2:0:-1] * [-1, 1]]), times)


def reshape(v):
    """把橢圓的儀表面與黑框推成 OUTLINE 的形狀，越往外影響越小。"""
    out, up = np.array([0, 0.83, -0.557]), np.array([0, 0.557, 0.83])
    d = v - GAUGE
    a, b, h = d[:, 0], d @ up, np.abs(d @ out)
    q = shape() * WIDE
    turn = np.arctan2(q[:, 1], q[:, 0])
    order = np.argsort(turn)
    angle = np.arctan2(b, a)
    far = np.interp(angle, turn[order], np.linalg.norm(q[order], axis=1), period=2 * np.pi)
    was = 1 / np.hypot(np.cos(angle) / 0.086, np.sin(angle) / 0.050)
    weight = np.clip((1.7 - np.hypot(a, b) / was) / 0.5, 0, 1) * np.clip((0.05 - h) / 0.03, 0, 1)
    k = (far / was - 1) * weight
    return v + np.outer(a * k, [1, 0, 0]) + np.outer(b * k, up)


def gauge(model):
    """照實拍影片畫儀表。座標以儀表面半寬為 1，原點在中央。"""
    import bike

    size = WIDE * SCALE

    def lines(look, points, wide, out=0.0014):
        p = np.array(points, float) * size
        for a, b in zip(p, p[1:]):
            bike.line(model, look, a, b, wide * size, out)

    def arc(look, middle, r, start, end, wide, out=0.0014):
        t = np.radians(np.linspace(start, end, max(3, int(abs(end - start) / 7) + 1)))
        lines(look, np.array(middle) + r * np.stack([np.cos(t), np.sin(t)], axis=1), wide, out)

    def word(look, letters, at, high, out=0.0016, wide=0.8):
        bike.text(model, look, letters, np.array(at) * size, high * size, out, wide)

    def box(look, middle, wide, high, out):
        x, y = np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)]).T * np.array([[wide / 2], [high / 2]])
        model.flat(look, bike.face((middle[0] + x) * size, (middle[1] + y) * size, out), bike.OUT)

    q = shape() * size
    model.flat(bike.FACE, bike.face(q[:, 0], q[:, 1], 0.0006), bike.OUT)
    # 時速表：刻度在左側，右側是兩道銀色弧線
    for v in range(0, 141, 10):
        a = np.radians(ZERO - v * SPREAD)
        d = np.array([np.cos(a), np.sin(a)])
        big = v % 20 == 0
        lines(bike.LIT if big else bike.RING, [HUB + d * (0.335 if big else 0.37), HUB + d * 0.41], 0.020 if big else 0.008)
        if big:
            word(bike.LIT, str(v), HUB + d * [0.50, 0.478], 0.062)
    for r, wide in ((0.395, 0.010), (0.42, 0.014)):
        arc(bike.RING, HUB, r, 42, -78, wide)
    # 里程窗、km/h 與歸零鈕
    box(bike.LCD, HUB + [0.0, 0.165], 0.32, 0.090, 0.0010)
    word(bike.BLACK, "2206", HUB + [0.045, 0.165], 0.060, wide=0.62)
    for letter in ([(0, 0), (0, 2)], [(1, 1.3), (0, 0.6), (1, 0)], [(1.6, 0), (1.6, 1.2), (2.3, 1.2), (2.3, 0)], [(2.3, 1.2), (3, 1.2), (3, 0)], [(3.6, 0), (4.3, 2)], [(4.9, 2), (4.9, 0)], [(4.9, 1.2), (5.7, 1.2), (5.7, 0)]):
        lines(bike.MARK, HUB + [-0.05, 0.245] + np.array(letter) * 0.018, 0.006)
    box(bike.BLACK, HUB + [0.0, -0.30], 0.20, 0.10, 0.0030)
    # 銀色飾線
    lines(bike.RING, bike.curve([(0.03, 0.53), (0.20, 0.43), (0.32, 0.31), (0.44, 0.275), (0.70, 0.27), (0.965, 0.25)]), 0.016)
    lines(bike.RING, bike.curve([(0.12, -0.50), (0.26, -0.44), (0.38, -0.37), (0.60, -0.35), (0.85, -0.335)]), 0.016)
    lines(bike.RING, bike.curve([(-0.50, 0.44), (-0.60, 0.27), (-0.75, 0.12), (-0.94, 0.07)]), 0.013)
    lines(bike.RING, bike.curve([(-0.90, -0.23), (-0.78, -0.27), (-0.68, -0.36), (-0.60, -0.48)]), 0.013)
    lines(bike.RING, [(0.28, 0.22), (0.28, -0.32)], 0.005)
    # 兩側蜂巢點紋
    t = np.linspace(0, 2 * np.pi, 6, endpoint=False)
    for row in range(-14, 15):
        for k in range(-34, 35):
            x, y = (k + row % 2 / 2) * 0.030, row * 0.026
            right = -0.29 < y < 0.23 and 0.80 - 0.10 * np.cos(y * 5) < x < 0.955 - max(0.0, -y - 0.02) * 0.32
            left = -0.19 < y < 0.04 and -0.93 + max(0.0, -y) * 0.3 < x < -0.76
            if right or left:
                model.flat(bike.MARK, bike.face((x + 0.0085 * np.cos(t)) * size, (y + 0.0085 * np.sin(t)) * size, 0.0010), bike.OUT)
    # 油表：左側白弧，下端紅色，指針指在接近滿格
    tank = np.array([0.62, -0.14])
    arc(bike.LIT, tank, 0.19, 172, 112, 0.045)
    arc(bike.HOT, tank, 0.19, 187, 175, 0.045)
    word(bike.HOT, "E", tank + [-0.19, -0.115], 0.050)
    word(bike.LIT, "F", tank + [0.0, 0.235], 0.045)
    lines(bike.HAND, [tank + [0.035, -0.085], tank + [-0.065, 0.165]], 0.017, 0.0034)
    x, y = 0.022 * np.cos(np.linspace(0, 2 * np.pi, 12, endpoint=False)), 0.022 * np.sin(np.linspace(0, 2 * np.pi, 12, endpoint=False))
    model.flat(bike.BLACK, bike.face((tank[0] + x) * size, (tank[1] + y) * size, 0.0038), bike.OUT)
    # 遠燈指示燈：左邊五道光、右邊半圓的燈
    high = np.array([0.43, -0.425])
    for k in range(-2, 3):
        lines(bike.HIGH, [high + [-0.050, k * 0.015], high + [-0.008, k * 0.015]], 0.007)
    lines(bike.HIGH, [high + [0.002, 0.036], high + [0.002, -0.036]], 0.007)
    t = np.radians(np.linspace(90, -90, 9))
    lines(bike.HIGH, high + [0.002, 0] + np.stack([0.046 * np.cos(t), 0.036 * np.sin(t)], axis=1), 0.007)
    # 方向燈
    for s in (-1, 1):
        x, y = np.array([(0.055, 0), (0.028, 0.030), (0.028, 0.012), (0.010, 0.012), (0.010, -0.012), (0.028, -0.012), (0.028, -0.030)][::s]).T
        model.flat(bike.GREEN, bike.face((0.45 + s * x) * size, (0.335 + y) * size, 0.0016), bike.OUT)


def rim(model, c, n):
    """儀表外框。模型的框邊緣粗糙，沿它的高度蓋上一圈平滑的框。c、n 是龍頭各面的中心與方向，遊戲座標。"""
    import bike
    from scipy.ndimage import gaussian_filter1d
    from scipy.spatial import cKDTree

    q = shape(5) * WIDE * SCALE
    d = c - bike.CENTRE
    seen = (n @ bike.OUT > 0.2) & (np.abs(d @ bike.OUT) < 0.04)
    tree, high = cKDTree(np.stack([d @ bike.RIGHT, d @ bike.UP], axis=1)[seen]), (d @ bike.OUT)[seen]
    rings = [bike.face(q[:, 0] * 0.985, q[:, 1] * 0.985, 0.0008)]
    for k, lift in ((1.0, 0.0015), (1.04, 0.0015), (1.09, 0.0015), (1.15, 0.0015), (1.22, 0.0012), (1.30, 0.0006), (1.36, -0.002)):
        near = high[tree.query(q * k, 24, workers=4)[1]]
        rings.append(bike.face(q[:, 0] * k, q[:, 1] * k, 0) + np.outer(gaussian_filter1d(np.median(near, axis=1), 6, mode="wrap") + lift, bike.OUT))
    model.skin(bike.BLACK, rings, inside=np.array(rings) - bike.OUT)


def pointer(needle):
    """時速指針，以軸心為原點，畫在時速 0 的位置。"""
    import bike

    size, a = WIDE * SCALE, np.radians(ZERO)
    d, side = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    q = np.array([d * along + side * wide for along, wide in ((-0.12, -0.013), (-0.12, 0.013), (0.36, 0.006), (0.36, -0.006))]) * size
    needle.flat(bike.HAND, np.outer(q[:, 0], bike.RIGHT) + np.outer(q[:, 1], bike.UP) + bike.OUT * 0.004, bike.OUT)
    t = np.linspace(0, 2 * np.pi, 20, endpoint=False)
    needle.flat(bike.BLACK, np.outer(0.034 * size * np.cos(t), bike.RIGHT) + np.outer(0.034 * size * np.sin(t), bike.UP) + bike.OUT * 0.0046, bike.OUT)


def cut(v, f, faces, height):
    """把 faces 中跨過 height = 0 的面沿著交界切開。回傳新的點、面，與每個新面原來的編號。"""
    from_, v, new = np.arange(len(f)), list(v), {}
    out, own, gone = [], [], []

    def at(a, b):
        key = min(a, b), max(a, b)
        if key not in new:
            t = height[key[0]] / (height[key[0]] - height[key[1]])
            new[key] = len(v)
            v.append(v[key[0]] * (1 - t) + v[key[1]] * t)
        return new[key]

    for k in faces:
        side = height[f[k]] >= 0
        if side.all() or not side.any():
            continue
        lone = int(np.flatnonzero(side == (side.sum() == 1))[0])  # 獨自在一側的頂點
        a, b, c = np.roll(f[k], -lone)
        ab, ac = at(a, b), at(a, c)
        out += [(a, ab, ac), (ab, b, c), (ab, c, ac)]
        own += [k] * 3
        gone.append(k)
    keep = np.setdiff1d(from_, gone)
    return np.array(v), np.concatenate([f[keep], np.array(out, int).reshape(-1, 3)]), np.concatenate([keep, np.array(own, int)])


def looks(v, f):
    """每個面的外觀名稱，與左右鏡面各是哪些面。白邊會沿曲線切開，所以點與面也一併回傳。"""
    c = v[f].mean(axis=1)
    part, area, n = split(v, f)
    look = np.full(len(f), "BLACK", dtype="<U8")
    for name, seeds in SEEDS.items():
        for seed in seeds:
            ahead = np.flatnonzero(n[:, 2] > 0.1 if name == "RING" or seed[1] < 1.1 else n[:, 1] > 0.5)  # 朝外的一面
            look[part == part[ahead[np.argmin(np.linalg.norm(c[ahead] - seed, axis=1))]]] = name
    back = np.flatnonzero(n[:, 2] < -0.2)
    for seed in INNER:
        look[part == part[back[np.argmin(np.linalg.norm(c[back] - seed, axis=1))]]] = "BLACK"
    look[on_dial(c, n)] = "BLACK"  # 錶面另外畫，見 gauge()
    x, y, z = np.abs(c[:, 0]), c[:, 1], c[:, 2]
    # 上緣白與黑的交界改成一條平滑的曲線，去掉沿接縫的鋸齒
    lip = (y > 1.10) & (x < 0.165) & (z > 0.31) & (z < 0.48) & (n[:, 1] > 0)
    bins = np.linspace(0, 0.165, 34)
    white = lip & (look == "WHITE")
    front = [np.percentile(z[white & (x >= l) & (x < h)], 3) for l, h in zip(bins, bins[1:])]
    soft = lambda x: np.hypot(x, 0.02) - 0.004  # 中央磨圓，不留尖角
    line = np.polyfit((bins[1:] + bins[:-1]) / 2, front, 4)
    over = z - np.polyval(line, soft(x)) + LIP  # 往騎士這側移，從正常視角才看得到
    lip &= x < 0.15
    height = v[:, 2] - np.polyval(line, soft(v[:, 0])) + LIP
    v, f, own = cut(v, f, np.flatnonzero(lip & (np.abs(over) < 0.01)), height)
    c = v[f].mean(axis=1)
    look, lip, part, area, n = look[own], lip[own], part[own], area[own], n[own]
    x, y, z = np.abs(c[:, 0]), c[:, 1], c[:, 2]
    over = z - np.polyval(line, soft(x)) + LIP
    look[lip & (over < 0)] = "BLACK"
    look[lip & (over >= 0) & (over < 0.022)] = "WHITE"
    # 白邊兩端沿左右對稱的直線切齊
    side = np.abs(v[:, 0]) - 0.132
    v, f, own = cut(v, f, np.flatnonzero((look == "WHITE") & (y > 1.10) & (np.abs(x - 0.132) < 0.02)), side)
    look, part, area, n = look[own], part[own], area[own], n[own]
    c = v[f].mean(axis=1)
    x, y, z = np.abs(c[:, 0]), c[:, 1], c[:, 2]
    look[(look == "WHITE") & (y > 1.10) & (x > 0.132)] = "BLACK"
    look[(x > 0.240) & (y > 1.0) & (y < 1.12) & (z < 0.299)] = "RUBBER"
    look[(x > 0.213) & (y > 1.005) & (y < 1.07) & (z > 0.316) & (z < 0.36)] = "STEEL"
    whole = np.bincount(part, area)
    button = (whole[part] < 9e-4) & (x > 0.10) & (x < 0.232) & (y > 1.0) & (y < 1.105) & (z < 0.30)
    look[button] = "STEEL"
    look[(x < 0.05) & (y > 0.84) & (y < 0.93) & (z < 0.372)] = "STEEL"  # 鑰匙
    glass = {}
    for s in (-1, 1):
        face = np.flatnonzero((n[:, 2] < -0.9) & (y > 1.2))
        glass[s] = np.flatnonzero(part == part[face[np.argmin(np.linalg.norm(c[face] - [s * 0.357, 1.28, 0.279], axis=1))]])
        glass[s] = glass[s][n[glass[s], 2] < -0.9]
    return v, f, look, glass


def smooth(v, f):
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    out = np.zeros_like(v)
    for k in range(3):
        np.add.at(out, f[:, k], n)
    return out / np.maximum(np.linalg.norm(out, axis=1), 1e-15)[:, None]


def tip(p):
    """仰起車頭。方向也用這個轉。"""
    a = np.radians(NOSE)
    return p @ np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])


def above(p):
    """在接縫以上多高，大於 0 的跟著龍頭轉。中央的頸部沿轉向柱量，外圍是車殼上緣與龍頭之間的空隙。"""
    up = (p - STEM) @ AXIS
    out = np.linalg.norm(p - STEM - np.outer(up, AXIS), axis=1)
    return np.where(out < NECK, up, p[:, 1] - 0.97)


def turn_in(v, eye):
    """後照鏡以支架末端為軸往內轉，讓攝影機看到最大的鏡面。eye 是攝影機在模型座標的位置。"""
    v = v.copy()
    for s in (-1, 1):
        joint, far = JOINT * [s, 1, 1], s * v[:, 0]
        part = (far > JOINT[0] - 0.012) & (v[:, 1] > 1.2)
        to = eye - np.array([s * 0.357, 1.28, 0.305])
        full = np.arctan2(-s * to[0], -to[2]) * INWARD
        own = np.clip((far[part] - JOINT[0] + 0.012) / 0.020, 0, 1)
        a = s * full * own
        d = v[part] - joint
        v[part] = joint + np.stack([d[:, 0] * np.cos(a) + d[:, 2] * np.sin(a), d[:, 1], d[:, 2] * np.cos(a) - d[:, 0] * np.sin(a)], axis=1)
        v[part] += (v[part] - joint) * (own * (GROW - 1))[:, None]
    return v


def place(p):
    import bike

    return bike.level(tip((p - GAUGE) * SCALE) + AT)


def run(blender: Path, work: Path, model: Path, ready: Path):
    import bike
    from scipy.spatial import cKDTree

    work.mkdir(parents=True, exist_ok=True)
    subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", Path(__file__).resolve()],
                   env=os.environ | {"TIR_SCOOTER": str(work.resolve()), "TIR_MODEL": str(model.resolve())}, check=True, stdout=subprocess.DEVNULL)
    full, less = (np.load(work / name) for name in ("full.npz", "less.npz"))
    v, f = full["v"], full["f"]
    v, f, look, glass = looks(v, f)
    # place() 是旋轉、縮放加平移，用四個點就能反推攝影機在模型座標的位置
    four = np.vstack([np.zeros(3), np.eye(3)])
    v = turn_in(reshape(v), np.linalg.solve((place(four[1:]) - place(four[:1])).T, bike.EYE - place(four[:1])[0]))
    # 沿接縫切齊，再決定哪些面跟著龍頭轉
    up = (v - STEM) @ AXIS
    out = np.linalg.norm(v - STEM - np.outer(up, AXIS), axis=1)
    pick = np.flatnonzero((out[f] < NECK).all(axis=1) & (np.abs(up[f]) < 0.03).all(axis=1))
    marked = {s: np.isin(np.arange(len(f)), faces) for s, faces in glass.items()}
    v, f, own = cut(v, f, pick, up)
    look, glass = look[own], {s: np.flatnonzero(m[own]) for s, m in marked.items()}
    c = v[f].mean(axis=1)
    made = {name: bike.Model() for name in ("bike", "bike_body", "bike_glass", "bike_needle")}

    def add(model, p, faces, names):
        normal = smooth(p, faces)
        turned = bike.level(tip(normal))
        at = place(p)
        for name in np.unique(names):
            used, index = np.unique(faces[names == name], return_inverse=True)
            if len(used) > 65535:
                sys.exit(f"{name} 有 {len(used)} 點，匯入程式單一材質只能讀 65535 點")
            model.parts.setdefault(getattr(bike, name), []).append((at[used], turned[used], index.reshape(-1, 3)))

    high = above(c) > 0
    add(made["bike"], v, f[high], look[high])
    lv, lf = less["v"], less["f"]
    lc = lv[lf].mean(axis=1)
    rise = (lc - STEM) @ AXIS
    column = np.linalg.norm(lc - STEM - np.outer(rise, AXIS), axis=1) < NECK
    low = (above(lc) < 0) | (column & (rise < 0.04))
    shade = look[cKDTree(c).query(lc[low], workers=4)[1]]
    # 車身的頸部往上多留一段並縮小，藏在龍頭裡，轉向時接縫不會透空
    up = (lv - STEM) @ AXIS
    core = STEM + np.outer(up, AXIS)
    inside = (up > -0.002) & (np.linalg.norm(lv - core, axis=1) < NECK)
    lv = np.where(inside[:, None], core + (lv - core) * 0.94, lv)
    add(made["bike_body"], lv, lf[low], shade)

    # 儀表面：由模型的錶面量出中心與傾斜，刻度與指針照這個面畫
    n = smooth(v, f)[f].mean(axis=1)
    dial = on_dial(c, n, 0.7)
    out = bike.level(tip(n[dial].mean(axis=0) * [0, 1, 1]))
    bike.OUT = out / np.linalg.norm(out)
    bike.UP = np.array([0, -bike.OUT[2], bike.OUT[1]])
    bike.RIGHT = np.array([1.0, 0, 0])
    top = ((place(c[dial]) - place(GAUGE)) @ bike.OUT).max()
    bike.CENTRE = place(GAUGE) + bike.OUT * top
    gauge(made["bike"])
    rim(made["bike"], place(c[high]), bike.level(tip(n[high])))
    pointer(made["bike_needle"])
    for s, faces in glass.items():
        # 只取外框重做成一片：原本的點太密，法線存成 8 位元後鏡中的景物會扭曲
        p = v[np.unique(f[faces])]
        middle = (p.min(axis=0) + p.max(axis=0)) / 2
        d = p[:, :2] - middle[:2]
        turn = np.linspace(-np.pi, np.pi, 49)
        slot = np.digitize(np.arctan2(d[:, 1], d[:, 0]), turn) - 1
        far = np.array([np.flatnonzero(slot == k)[np.argmax(np.linalg.norm(d[slot == k], axis=1))] for k in range(48) if (slot == k).any()])
        p = place(np.vstack([middle[None], p[far]]))
        p[0] = p[1:].mean(axis=0)
        whole = place(v[np.unique(f[faces])])
        level = np.linalg.svd(p[1:] - p[0])[2][2]
        p[1:] -= np.outer((p[1:] - p[0]) @ level, level)
        level *= -np.sign(level[2])
        if s > 0:  # 鏡面的中心、往外與往上的方向、半寬，遊戲用來把手機畫面貼在鏡面上。左邊是對稱的
            across = np.array([1.0, 0, 0]) - level * level[0]
            across /= np.linalg.norm(across)
            rise = np.cross(level, across)
            rise *= np.sign(rise[1])
            flat = np.stack([(p[1:] - p[0]) @ across, (p[1:] - p[0]) @ rise], axis=1)
            shift = (flat.min(axis=0) + flat.max(axis=0)) / 2
            mirror = (p[0] + across * shift[0] + rise * shift[1], across, rise, np.ptp(flat[:, 0]) / 2)
        bent = bike.aim(p[0], s) + (p - p[0]) / bike.BULGE
        k = np.arange(len(far))
        made["bike_glass"].bent(bike.GLASS, p + level * (((whole - p[0]) @ level).max() + 0.0005), np.stack([0 * k, k + 1, (k + 1) % len(k) + 1], axis=1), bent / np.linalg.norm(bent, axis=1)[:, None])

    # 握把的軸線與半徑，給 arms.py
    grip = []
    rubber = v[np.unique(f[(look == "RUBBER") & (c[:, 0] > 0)])]
    for x in (0.278, 0.372):
        ring = rubber[np.abs(rubber[:, 0] - x) < 0.006]
        grip.append((ring.min(axis=0) + ring.max(axis=0)) / 2 * [0, 1, 1] + [x, 0, 0])
    wide = np.ptp(rubber[np.abs(rubber[:, 0] - 0.278) < 0.006][:, 1]) / 2 * SCALE
    pivot = bike.face(*(HUB * WIDE * SCALE))
    stem, axis = place(STEM), bike.level(tip(AXIS))
    spot, across, rise, half = mirror
    data = {"glass_cm": [round(float(x), 4) for x in (*(spot[[2, 0, 1]] * 100), *across[[2, 0, 1]], *rise[[2, 0, 1]], half * 100)], "steer_cm": [round(float(x), 4) for x in (*(stem[[2, 0, 1]] * 100), *axis[[2, 0, 1]])], "dial_cm": [round(float(x), 3) for x in (*(pivot[[2, 0, 1]] * 100), *bike.OUT[[2, 0, 1]], SPREAD)],
            "grip": [np.round(place(p), 4).tolist() for p in grip], "grip_radius": round(float(wide), 4)}
    for name, model in made.items():
        (ready / f"{name}.glb").write_bytes(model.pack(name))
    (ready / "bike.json").write_text(json.dumps(data))
    print("完成", data, {name: {look[0]: sum(len(i[0]) for i in items) for look, items in model.parts.items()} for name, model in made.items()})


def make(work: Path, model: str):
    """在 Blender 內執行：取出騎士前方的部分，另存一份簡化的車身。"""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=model)
    o = max((x for x in bpy.data.objects if x.type == "MESH"), key=lambda x: len(x.data.polygons))
    o.data.transform(o.matrix_world)
    o.matrix_world.identity()

    def save(mesh, name):
        v, f = np.empty(len(mesh.vertices) * 3, "f4"), np.empty(len(mesh.loops), "i4")
        mesh.vertices.foreach_get("co", v)
        mesh.loops.foreach_get("vertex_index", f)
        v, back = np.unique(np.round(v.reshape(-1, 3), 6), axis=0, return_inverse=True)
        f = back.reshape(-1)[f].reshape(-1, 3)
        c = v[f].mean(axis=1)
        f = f[(c[:, 1] < 0.02) & (c[:, 2] > 0.3)]
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
        used, f = np.unique(f, return_inverse=True)
        v = v[used].astype(float)
        np.savez(work / name, v=np.stack([-v[:, 0], v[:, 2], -v[:, 1]], axis=1), f=f.reshape(-1, 3)[:, ::-1])  # 左右手座標不同，翻面
        return v, f.reshape(-1, 3)

    v, f = save(o.data, "full.npz")
    mesh = bpy.data.meshes.new("less")
    mesh.from_pydata(v.tolist(), [], f.tolist())
    less = bpy.data.objects.new("less", mesh)
    bpy.context.scene.collection.objects.link(less)
    less.modifiers.new("less", "DECIMATE").ratio = 0.15
    save(bpy.data.meshes.new_from_object(less.evaluated_get(bpy.context.evaluated_depsgraph_get())), "less.npz")


if __name__ == "__main__":
    if "TIR_SCOOTER" in os.environ:
        make(Path(os.environ["TIR_SCOOTER"]), os.environ["TIR_MODEL"])
    else:
        import argparse

        parser = argparse.ArgumentParser()
        for name in ("--blender", "--work"):
            parser.add_argument(name, type=Path, required=True)
        parser.add_argument("model", type=Path)
        parser.add_argument("ready", type=Path)
        x = parser.parse_args()
        run(x.blender, x.work, x.model, x.ready)
