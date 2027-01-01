"""血桐、構樹、銀合歡的枝端葉簇，和林投、刺葵的整頂葉叢，給引擎的植物工具當葉片用。

用法：blender --background --python shoots.py -- <貼圖資料夾> <輸出資料夾>
原點在枝條接點，枝條朝上（Blender 的 +Z，GLB 的 +Y）。葉片大小、葉柄長與下垂的角度依台灣的植物誌與照片估計。
"""

import sys
from pathlib import Path

import bpy
import numpy as np

N = 1024
PLACE = {"macaranga": (0.375, 0.975, 0.14), "mulberry": (0.30, 0.975, 0.27), "leucaena": (0.03, 0.97, 0.03)}  # 接點、葉尖、葉片上緣離每格上緣的比例
UP = np.array((0.0, 0, 1))


def outline(alpha, count, hub):
    """各方向的葉緣半徑（以一格為 1），外推一點讓去背的邊落在面內。"""
    yx = np.argwhere(alpha > 0.4) / N - [hub, 0.5]
    a, r = np.arctan2(yx[:, 1], yx[:, 0]), np.hypot(*yx.T)  # 0 指向葉尖
    turns = np.linspace(0, 2 * np.pi, count, endpoint=False)
    turns = np.r_[0, turns[1:]]
    half = np.pi / count
    out = [max(r[np.abs((a - t + np.pi) % (2 * np.pi) - np.pi) < half], default=0.02) * (1.0 if t == 0 else 1.03) for t in turns]
    return turns, np.array(out)


class Part:
    def __init__(self):
        self.v, self.uv, self.f, self.m = [], [], [], []

    def add(self, v, uv, f, m):
        k = len(self.v)
        self.v += [tuple(map(float, x)) for x in v]
        self.uv += [tuple(map(float, x)) for x in uv]
        self.f += [tuple(i + k for i in x) for x in f]
        self.m += [m] * len(f)

    def tube(self, line, radius, sides, m):
        line = np.asarray(line, float)
        way = np.gradient(line, axis=0)
        way /= np.linalg.norm(way, axis=1)[:, None]
        v, uv, f = [], [], []
        x = np.cross(way[0], (0.3, 1, 0.2))
        for i, (p, w) in enumerate(zip(line, way)):
            x = x - w * (x @ w)
            x /= np.linalg.norm(x)
            y = np.cross(w, x)
            for j in range(sides + 1):
                t = 2 * np.pi * j / sides
                v.append(p + radius[i] * (np.cos(t) * x + np.sin(t) * y))
                uv.append((j / sides * 0.2, i * 0.2))
        for i in range(len(line) - 1):
            for j in range(sides):
                a = i * (sides + 1) + j
                f.append((a, a + 1, a + sides + 2, a + sides + 1))
        self.add(v, uv, f, m)

    def blade(self, hub, along, face, size, cell, shape, rng, rings, place):
        """along 為葉柄接點到葉尖，face 為葉面朝向，size 為葉長。"""
        along = along / np.linalg.norm(along)
        face = face - along * (face @ along)
        face /= np.linalg.norm(face)
        side = np.cross(along, face)
        turns, radius = shape
        scale = size / (place[1] - place[2])
        curl, fold = rng.uniform(0.5, 1.0), rng.uniform(0.10, 0.30)
        wave, phase = rng.uniform(0.02, 0.05), rng.uniform(0, 6.3)
        r, c = divmod(cell, 2)
        v, uv = [], []
        for share in rings:
            for t, q in zip(turns, radius) if share else [(0, 0)]:
                x, y = q * share * np.cos(t), q * share * np.sin(t)
                # 葉尖與葉緣往後彎，沿中肋微折，葉緣略有波浪
                z = -curl * (x if x > 0 else 0.7 * -x) ** 2 * 0.9 - fold * abs(y) - 0.5 * y * y + 0.03 + wave * share ** 2 * np.sin(3 * t + phase)
                if not share:
                    z = 0
                v.append(hub + scale * (along * x + side * y + face * z))
                uv.append(((c + 0.5 + y) / 2, 1 - (r + place[0] + x) / 2))
        n = len(turns)
        f = [(0, 1 + j, 1 + (j + 1) % n) for j in range(n)]
        if len(rings) > 2:
            f += [(1 + j, 1 + n + j, 1 + n + (j + 1) % n, 1 + (j + 1) % n) for j in range(n)]
        self.add(v, uv, f, 1)


    def strip(self, root, along, face, length, cell, wide, bend, parts):
        """長條的羽片或莢：由接點往外，往背面彎 bend 弧度。wide 為寬占長的比例。"""
        along = along / np.linalg.norm(along)
        face = face - along * (face @ along)
        face /= np.linalg.norm(face)
        side = np.cross(along, face)
        r, c = divmod(cell, 2)
        v, uv, p = [], [], np.array(root, float)
        for i in range(parts + 1):
            t = i / parts
            for h in (-0.5, 0.5):
                v.append(p + side * h * wide * length)
                uv.append(((c + 0.5 + h * wide * 0.94) / 2, 1 - (r + 0.03 + 0.94 * t) / 2))
            a = bend * (t + 0.5 / parts)
            p = p + (along * np.cos(a) - face * np.sin(a)) * length / parts
        self.add(v, uv, [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(parts)], 1)


    def ribbon(self, root, turn, rise, length, half, cell, sag, fold, parts, tail=1.0):
        """長葉：由 rise 仰角伸出，越往葉尖越下垂 sag 弧度，沿中肋折成 V 形。half 為貼圖一格的半寬（公尺）。"""
        flat, side = np.array((np.cos(turn), np.sin(turn), 0)), np.array((-np.sin(turn), np.cos(turn), 0))
        r, c = divmod(cell, 2)
        v, uv, p = [], [], np.array(root, float)
        for i in range(parts + 1):
            t = i / parts
            a = max(rise - sag * t ** 1.4, -1.5)
            up = UP * np.cos(a) - flat * np.sin(a)
            for h in (-1, 0, 1):
                v.append(p + h * side * half * np.cos(fold) + abs(h) * up * half * np.sin(fold))
                uv.append(((c + 0.5 + h * 0.49) / 2, 1 - (r + 0.005 + 0.98 * t * tail) / 2))
            p = p + (flat * np.cos(a) + UP * np.sin(a)) * length / parts
        self.add(v, uv, [f for i in range(parts) for f in ((3 * i, 3 * i + 1, 3 * i + 4, 3 * i + 3), (3 * i + 1, 3 * i + 2, 3 * i + 5, 3 * i + 4))], 1)

    def ball(self, middle, wide, tall, cell, light):
        """果實：上下半球都貼同一張正面圖。"""
        r, c = divmod(cell, 2)
        n, rows = (7, 4) if light else (12, 8)
        v, uv, f = [], [], []
        for i in range(rows + 1):
            a = np.pi * i / rows
            for j in range(n + 1):
                b = 2 * np.pi * j / n
                v.append(np.array(middle) + (wide * np.sin(a) * np.cos(b), wide * np.sin(a) * np.sin(b), tall * np.cos(a)))
                q = 0.42 * min(a, np.pi - a) / (np.pi / 2)
                uv.append(((c + 0.5 + q * np.cos(b)) / 2, 1 - (r + 0.5 + q * np.sin(b)) / 2))
        for i in range(rows):
            for j in range(n):
                k = i * (n + 1) + j
                f.append((k, k + n + 1, k + n + 2, k + 1))
        self.add(v, uv, f, 1)


def macaranga(seed, leaves, length, shapes, old, light):
    """血桐：放射的長柄盾形葉。越下面的葉柄越長、越垂，頂端的小而平。light 為面數較少的一級，位置與大小相同。"""
    rings = (0, 1.0) if light else (0, 0.55, 1.0)
    rng = np.random.default_rng(seed)
    out = Part()
    lean = np.array([rng.uniform(-0.12, 0.12), rng.uniform(-0.12, 0.12), 0])
    line = [length * t * UP + lean * length * t * t for t in np.linspace(0, 1, 2 if light else 5)]
    out.tube(line, np.linspace(0.011, 0.006, len(line)), 3 if light else 6, 0)
    turn = rng.uniform(0, 6.3)
    for k in range(leaves):
        at = k / (leaves - 1)  # 0 在下，1 在頂
        turn += np.radians(137.5) + rng.uniform(-0.25, 0.25)
        flat = np.array((np.cos(turn), np.sin(turn), 0))
        s = 0.35 + 0.63 * at
        root = length * s * UP + lean * length * s * s
        rise = np.radians(np.interp(at, [0, 0.6, 1], [12, 38, 66]) + rng.uniform(-10, 10))
        stalk = np.interp(at, [0, 0.7, 1], [0.27, 0.20, 0.10]) * rng.uniform(0.85, 1.15)
        way = flat * np.cos(rise) + UP * np.sin(rise)
        hub = root + way * stalk - UP * 0.035 * (1 - at)
        bend = [root, hub] if light else [root, root + way * stalk * 0.55, hub]
        out.tube(bend, np.linspace(0.0036, 0.0026, len(bend)), 3 if light else 4, 2)
        droop = np.radians(np.interp(at, [0, 0.5, 1], [76, 62, 30]) + rng.uniform(-12, 12))
        twist = turn + rng.uniform(-0.45, 0.45)
        out_way = np.array((np.cos(twist), np.sin(twist), 0))
        along = out_way * np.cos(droop) - UP * np.sin(droop)
        face = out_way * np.sin(droop) + UP * np.cos(droop)
        size = np.interp(at, [0, 0.6, 1], [0.30, 0.28, 0.15]) * rng.uniform(0.88, 1.12)
        cell = 3 if old and k == 0 else int(rng.integers(3))
        out.blade(hub, along, face, size, cell, shapes[cell], rng, rings, PLACE["macaranga"])
    return out


def mulberry(seed, leaves, length, shapes, old, light):
    """構樹：葉沿細枝互生，短柄，成層往外平伸後下垂，枝頂的葉小。"""
    rng = np.random.default_rng(seed)
    out, rings = Part(), (0, 1.0) if light else (0, 0.55, 1.0)
    lean = np.array([rng.uniform(-0.3, 0.3), rng.uniform(-0.3, 0.3), 0])
    spot = lambda s: length * s * UP + lean * length * s * s
    line = [spot(t) for t in np.linspace(0, 1, 3 if light else 6)]
    out.tube(line, np.linspace(0.007, 0.003, len(line)), 3 if light else 5, 0)
    turn = rng.uniform(0, 6.3)
    for k in range(leaves):
        at = k / (leaves - 1)
        turn += np.radians(137.5) + rng.uniform(-0.35, 0.35)
        flat = np.array((np.cos(turn), np.sin(turn), 0))
        root = spot(0.12 + 0.87 * at)
        rise = np.radians(np.interp(at, [0, 1], [25, 62]) + rng.uniform(-12, 12))
        stalk = np.interp(at, [0, 1], [0.12, 0.035]) * rng.uniform(0.8, 1.2)
        hub = root + (flat * np.cos(rise) + UP * np.sin(rise)) * stalk
        out.tube([root, hub], [0.0022, 0.0018], 3, 2)
        droop = np.radians(np.interp(at, [0, 0.6, 1], [46, 30, 8]) + rng.uniform(-15, 15))
        twist = turn + rng.uniform(-0.4, 0.4)
        way = np.array((np.cos(twist), np.sin(twist), 0))
        size = np.interp(at, [0, 0.6, 1], [0.20, 0.18, 0.085]) * rng.uniform(0.85, 1.15)
        cell = 3 if old and k == 0 else int(rng.choice(3, p=[0.5, 0.2, 0.3]))
        out.blade(hub, way * np.cos(droop) - UP * np.sin(droop), way * np.sin(droop) + UP * np.cos(droop), size, cell, shapes[cell], rng, rings, PLACE["mulberry"])
    return out


def leucaena(seed, leaves, length, shapes, old, light):
    """銀合歡：二回羽狀複葉互生在細枝上，羽片 5 到 7 對，整片葉往外平伸後下垂。old 為帶一束褐色熟莢。"""
    rng = np.random.default_rng(seed)
    out = Part()
    lean = np.array([rng.uniform(-0.35, 0.35), rng.uniform(-0.35, 0.35), 0])
    spot = lambda s: length * s * UP + lean * length * s * s
    line = [spot(t) for t in np.linspace(0, 1, 3 if light else 5)]
    out.tube(line, np.linspace(0.006, 0.0025, len(line)), 3 if light else 4, 0)
    turn = rng.uniform(0, 6.3)
    for k in range(leaves):
        at = k / (leaves - 1)
        turn += np.radians(137.5) + rng.uniform(-0.35, 0.35)
        flat = np.array((np.cos(turn), np.sin(turn), 0))
        across = np.array((-np.sin(turn), np.cos(turn), 0))
        reach = np.interp(at, [0, 0.7, 1], [0.21, 0.19, 0.10]) * rng.uniform(0.88, 1.12)
        rise = np.radians(np.interp(at, [0, 1], [18, 60]) + rng.uniform(-12, 12))
        axis, spots, p = [], [], spot(0.1 + 0.89 * at)
        for i in range(7):
            a = rise - 1.0 * (i / 6) ** 1.3
            way = flat * np.cos(a) + UP * np.sin(a)
            axis.append((p, way, UP * np.cos(a) - flat * np.sin(a)))
            p = p + way * reach / 6
        out.tube([axis[i][0] for i in ((0, 6) if light else (0, 3, 6))], [0.0016, 0.001] if light else [0.0016, 0.0013, 0.001], 3, 2)
        pairs = int(rng.integers(5, 8))
        for j in range(pairs):
            t = 0.24 + 0.76 * j / (pairs - 1)
            p, way, face = axis[int(round(t * 6))]
            p = p + way * reach * (t - round(t * 6) / 6)
            open_ = np.radians(np.interp(t, [0.24, 1], [72, 28]))
            size = reach * 0.47 * (0.8 + 0.4 * np.sin(np.pi * t)) * rng.uniform(0.92, 1.08)
            for hand in (1, -1):
                along = way * np.cos(open_) + across * hand * np.sin(open_)
                cell = 3 if at > 0.85 else int(rng.integers(2))
                out.strip(p, along, face, size, cell, 0.34, rng.uniform(0.25, 0.7), 1 if light else 2)
    if old:
        p = spot(0.45)
        for k in range(9):
            a = k * 2.4 + rng.uniform(-0.3, 0.3)
            flat = np.array((np.cos(a), np.sin(a), 0))
            along = flat * rng.uniform(0.25, 0.8) - UP
            out.strip(p + flat * 0.015, along, flat + UP * 0.3, rng.uniform(0.13, 0.18), 2, 0.2, rng.uniform(-0.2, 0.3), 1)
    return out


def material(name, colour, image=None, relief=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*colour, 1)
    b.inputs["Roughness"].default_value = 0.55 if image else 0.8
    if image:
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(str(image))
        m.node_tree.links.new(t.outputs["Color"], b.inputs["Base Color"])
        cut = m.node_tree.nodes.new("ShaderNodeMath")
        cut.operation, cut.inputs[1].default_value = "GREATER_THAN", 0.4
        m.node_tree.links.new(t.outputs["Alpha"], cut.inputs[0])
        m.node_tree.links.new(cut.outputs[0], b.inputs["Alpha"])
        n, k = m.node_tree.nodes.new("ShaderNodeTexImage"), m.node_tree.nodes.new("ShaderNodeNormalMap")
        n.image = bpy.data.images.load(str(relief))
        n.image.colorspace_settings.name = "Non-Color"
        m.node_tree.links.new(n.outputs["Color"], k.inputs["Color"])
        m.node_tree.links.new(k.outputs["Normal"], b.inputs["Normal"])
        m.use_backface_culling = False
    return m


def pandanus(seed, leaves, length, shapes, old, light):
    """林投：枝頂一叢螺旋排列的劍形葉，內層直立、外層拱起下垂，底下掛一圈枯葉。old 為「果實」或「枯葉多」。"""
    rng = np.random.default_rng(seed)
    out, parts = Part(), 5 if light else 9
    out.tube([(0, 0, 0), (0, 0, length), (0, 0, length + 0.04)], [0.045, 0.03, 0.002], 5 if light else 8, 0)
    turn = rng.uniform(0, 6.3)
    for k in range(leaves):
        at = k / (leaves - 1)  # 0 為外層
        turn += np.radians(123) + rng.uniform(-0.12, 0.12)  # 三列螺旋
        rise = np.radians(np.interp(at, [0, 0.35, 0.8, 1], [8, 45, 70, 85]) + rng.uniform(-9, 9))
        reach = np.interp(at, [0, 0.3, 0.8, 1], [1.05, 1.3, 1.1, 0.65]) * rng.uniform(0.85, 1.15)
        sag = np.interp(at, [0, 0.4, 0.8, 1], [1.6, 2.3, 1.7, 0.4]) * rng.uniform(0.7, 1.2)
        out.ribbon((0.03 * np.cos(turn), 0.03 * np.sin(turn), length * (0.35 + 0.6 * at)), turn, rise, reach, 0.088 * rng.uniform(0.9, 1.1), int(rng.random() < 0.25 + 0.6 * at), sag, 0.5, parts)
    dry = leaves * 2 // 3 if old == "枯葉多" else leaves // 4
    for k in range(dry):  # 枯葉貼著枝條往下垂
        a = k * 2.4 + rng.uniform(-0.3, 0.3)
        out.ribbon((0.05 * np.cos(a), 0.05 * np.sin(a), length * (0.3 - 0.5 * k / dry)), a, np.radians(rng.uniform(-75, -20)), rng.uniform(0.6, 1.05), 0.085, 2, rng.uniform(1.0, 2.0), 0.8, 3 if light else 5)
    if old == "果實":
        a = rng.uniform(0, 6.3)
        out.ball((0.17 * np.cos(a), 0.17 * np.sin(a), length * 0.55), 0.085, 0.105, 3, light)
    return out


def phoenix(seed, leaves, length, shapes, old, light):
    """刺葵：單幹頂端的羽狀葉冠，內層直立、外層拱起下垂，底下掛枯葉。old 為帶橙黃果序。"""
    rng = np.random.default_rng(seed)
    out, parts = Part(), 4 if light else 9
    out.tube([(0, 0, 0), (0, 0, length), (0, 0, length + 0.08)], [0.13, 0.06, 0.002], 6 if light else 10, 0)
    for k in range(leaves):
        at = k / (leaves - 1)
        turn = k * np.radians(137.5) + rng.uniform(-0.12, 0.12)
        rise = np.radians(np.interp(at, [0, 0.4, 0.8, 1], [-22, 22, 58, 82]) + rng.uniform(-6, 6))
        reach = np.interp(at, [0, 0.4, 0.8, 1], [1.45, 1.7, 1.45, 0.8]) * rng.uniform(0.88, 1.1)
        sag = np.interp(at, [0, 0.4, 0.8, 1], [1.1, 1.75, 1.35, 0.4]) * rng.uniform(0.8, 1.2)
        out.ribbon((0.08 * np.cos(turn), 0.08 * np.sin(turn), length * (0.3 + 0.65 * at)), turn, rise, reach, 0.34 * rng.uniform(0.9, 1.1), int(rng.random() < 0.15 + 0.5 * at), sag, 0.42, parts)
    for k in range(leaves // 5):
        a = k * 2.4 + rng.uniform(-0.3, 0.3)
        out.ribbon((0.1 * np.cos(a), 0.1 * np.sin(a), length * 0.2), a, np.radians(rng.uniform(-55, -25)), rng.uniform(0.9, 1.3), 0.26, 2, 0.8, 0.7, 2 if light else 5)
    if old:
        for k in range(4):
            a = k * 1.7 + rng.uniform(-0.3, 0.3)
            out.ribbon((0.08 * np.cos(a), 0.08 * np.sin(a), length * 0.6), a, np.radians(rng.uniform(25, 45)), rng.uniform(0.6, 0.75), 0.30, 3, 1.7, 0.3, 2 if light else 5)
    return out


def scaevola(seed, leaves, length, shapes, old, light):
    """草海桐：枝頂一叢匙形葉，螺旋密生，內層直立、外層平展。old 為帶一片黃葉。"""
    rng = np.random.default_rng(seed)
    out, parts = Part(), 2 if light else 4
    out.tube([(0, 0, 0), (0, 0, length)], [0.007, 0.006], 3 if light else 6, 0)
    if light:
        leaves = leaves * 3 // 4
    for k in range(leaves):
        at = k / (leaves - 1)  # 0 為外層
        turn = k * np.radians(137.5) + rng.uniform(-0.2, 0.2)
        rise = np.radians(np.interp(at, [0, 0.5, 1], [24, 60, 86]) + rng.uniform(-10, 10))
        flat = np.array((np.cos(turn), np.sin(turn), 0))
        along, face = flat * np.cos(rise) + UP * np.sin(rise), UP * np.cos(rise) - flat * np.sin(rise)
        cell = 2 if old and k == 1 else (0, 1, 3)[int(rng.choice(3, p=(0.45, 0.4, 0.15)))]
        out.strip(0.006 * flat + UP * length * (0.55 + 0.45 * at), along, face, np.interp(at, [0, 0.5, 1], [0.145, 0.165, 0.09]) * rng.uniform(0.85, 1.15) * (1.1 if light else 1), cell, 0.62, rng.uniform(0.3, 0.9), parts)
    return out


KINDS = {  # 名稱、亂數、葉數、枝長、是否帶老葉或熟莢
    "macaranga": (macaranga, [("a", 11, 11, 0.32, False), ("b", 12, 10, 0.28, False), ("c", 13, 12, 0.36, True), ("d", 14, 9, 0.24, False)]),
    "mulberry": (mulberry, [("a", 21, 11, 0.50, False), ("b", 22, 9, 0.42, False), ("c", 23, 12, 0.55, True), ("d", 24, 8, 0.34, False)]),
    "leucaena": (leucaena, [("a", 31, 9, 0.50, False), ("b", 32, 8, 0.42, False), ("c", 33, 10, 0.55, True), ("d", 34, 7, 0.34, False)]),
    "pandanus": (pandanus, [("a", 41, 36, 0.30, False), ("b", 42, 32, 0.26, False), ("c", 43, 36, 0.32, "果實"), ("d", 44, 32, 0.28, "枯葉多")]),
    "phoenix": (phoenix, [("a", 51, 56, 0.45, False), ("b", 52, 46, 0.40, False), ("c", 53, 58, 0.45, True), ("d", 54, 30, 0.30, False)]),
    "scaevola": (scaevola, [("a", 71, 18, 0.16, False), ("b", 72, 16, 0.14, False), ("c", 73, 18, 0.16, True), ("d", 74, 10, 0.10, False)]),
}
TWIG = {"macaranga": ((0.16, 0.20, 0.09), (0.26, 0.34, 0.12)), "mulberry": ((0.17, 0.14, 0.08), (0.22, 0.27, 0.10)), "leucaena": ((0.15, 0.13, 0.07), (0.20, 0.25, 0.09)), "pandanus": ((0.30, 0.25, 0.18), (0.30, 0.25, 0.18)), "phoenix": ((0.10, 0.08, 0.055), (0.10, 0.08, 0.055)), "scaevola": ((0.28, 0.24, 0.15), (0.26, 0.32, 0.12))}


def make(work, kind):
    image = bpy.data.images.load(str(work / f"{kind}_leaf.png"))
    pixels = np.array(image.pixels[:]).reshape(2 * N, 2 * N, 4)[::-1, :, 3]
    shapes = {light: [outline(pixels[r * N : (r + 1) * N, c * N : (c + 1) * N], 8 if light else 12, PLACE[kind][0]) for r in range(2) for c in range(2)] for light in (False, True)} if kind in PLACE and kind not in ("leucaena", "scaevola") else {False: None, True: None}
    title, (twig, stalk) = kind.capitalize(), TWIG[kind]
    skins = [material(f"M_{title}Twig", twig), material(f"M_{title}Leaf", (1, 1, 1), work / f"{kind}_leaf.png", work / f"{kind}_leaf_n.png"), material(f"M_{title}Stalk", stalk)]
    out, (draw, plans) = [], KINDS[kind]
    for (tag, seed, leaves, length, old), light in [(k, light) for light in (False, True) for k in plans]:
        name = f"{kind}_shoot_{tag}" + "_light" * light
        p = draw(seed, leaves, length, shapes[light], old, light)
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(p.v, [], p.f)
        for s in skins:
            mesh.materials.append(s)
        mesh.polygons.foreach_set("material_index", p.m)
        mesh.polygons.foreach_set("use_smooth", [True] * len(p.f))
        uv = mesh.uv_layers.new(name="UVMap")
        for loop in mesh.loops:
            uv.data[loop.index].uv = p.uv[loop.vertex_index]
        mesh.validate()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        mesh.calc_loop_triangles()
        print(name, len(mesh.loop_triangles), "三角形", np.round(np.ptp(np.array(p.v), axis=0), 2), "m")
        out.append(obj)
    return out


def main():
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    work, folder = Path(args[0]).resolve(), Path(args[1]).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for obj in [x for kind in args[2:] or KINDS for x in make(work, kind)]:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.ops.export_scene.gltf(filepath=str(folder / f"{obj.name}.glb"), use_selection=True, export_format="GLB", export_yup=True, export_image_format="NONE")


if __name__ == "__main__":
    main()
