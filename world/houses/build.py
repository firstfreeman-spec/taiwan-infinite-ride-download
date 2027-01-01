"""產生透天厝與鐵皮屋 GLB。用法見 README.md。

一般鄉間外形，不對應任何真實住戶。Blender 內 Z 向上、+Y 為北，房屋正面朝北，單位公尺。
網格與匯出工具取自 world/plants。
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import bpy
import numpy as np

PLANTS = Path(__file__).resolve().parents[1] / "plants"
sys.path.insert(0, str(PLANTS))
import textures  # noqa: E402

spec = importlib.util.spec_from_file_location("plant_build", PLANTS / "build.py")
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
unit = base.unit

VERSION = "0.1.0"
SINK = 0.3  # 基礎埋入地面，緩坡上不露縫


# ---- 貼圖，全部可無縫拼接 ----

def tile(folder, name, tint, seed):
    """二丁掛面磚，一格 0.96 m：4 塊 × 14 排，交錯排列。"""
    n, rng = 1024, np.random.default_rng(seed)
    v, u = np.meshgrid(np.arange(n) / n, np.arange(n) / n, indexing="ij")
    row = np.floor(v * 14).astype(int)
    x = (u * 4 + 0.5 * (row % 2)) % 4
    fu, fv = np.minimum(x % 1, 1 - x % 1) / 4, np.minimum(v * 14 % 1, 1 - v * 14 % 1) / 14
    joint = 1 - textures.smooth(0.0022, 0.0040, np.minimum(fu, fv))
    tone = rng.uniform(0.90, 1.08, (14, 4))[row, x.astype(int)]
    fine, broad = textures.noise((n, n), 0.6, seed + 1), textures.noise((n, n), 1.6, seed + 2)
    colour = np.array(tint) * (tone * (1 + 0.05 * fine + 0.05 * broad))[..., None]
    colour = textures.mix(colour, np.array((0.52, 0.50, 0.46)), 0.8 * joint)
    return textures.save(folder, name, colour), textures.save(folder, name + "_n", textures.normal_map(0.12 * fine - 1.4 * joint, 0.6), color=False)


def plaster(folder, name, tint, seed, dirt):
    """水泥粉光牆，一格 4 m，帶縱向水痕。"""
    n = 1024
    fine, broad = textures.noise((n, n), 0.7, seed), textures.noise((n, n), 1.7, seed + 1)
    streak = np.repeat(textures.noise((1, n), 0.7, seed + 2), n, 0) * (0.6 + 0.4 * textures.noise((n, n), 1.8, seed + 3))
    colour = np.array(tint) * (1 + 0.05 * fine + 0.08 * broad)[..., None]
    colour = textures.mix(colour, np.array(tint) * (0.45, 0.45, 0.43), dirt * textures.smooth(0.15, 0.95, streak))
    return textures.save(folder, name, colour)


def ribbed(folder, name, tint, seed, rust, ribs=20):
    """浪板，一格 4 m，u 方向為浪。鏽痕沿縱向流下。"""
    n = 1024
    u = np.arange(n) / n * np.ones((n, 1))
    wave = textures.smooth(-0.35, 0.35, np.sin(2 * np.pi * ribs * u))
    fine, broad = textures.noise((n, n), 0.9, seed), textures.noise((n, n), 1.5, seed + 1)
    colour = np.array(tint) * ((0.86 + 0.18 * wave) * (1 + 0.04 * fine + 0.07 * broad))[..., None]
    long = np.stack([np.interp(np.arange(n) / 6, np.arange(n), textures.noise((n, n), 1.0, seed + 2)[:, k], period=n) for k in range(n)], axis=1)
    fade = textures.smooth(0, 0.15, np.arange(n) / n) * textures.smooth(0, 0.15, 1 - np.arange(n) / n)  # 上下緣淡出以便拼接
    colour = textures.mix(colour, (0.38, 0.24, 0.15), rust * textures.smooth(0.30, 1.0, long) * fade[:, None])
    return textures.save(folder, name, colour), textures.save(folder, name + "_n", textures.normal_map(2.5 * wave, 1.0), color=False)


def shutter(folder):
    """鐵捲門，一格 0.8 m 共 10 片橫條。"""
    n = 512
    v = np.arange(n)[:, None] / n * np.ones((1, n))
    slat = np.abs(np.sin(np.pi * 10 * v)) ** 0.35
    fine, broad = textures.noise((n, n), 1.0, 61), textures.noise((n, n), 1.6, 62)
    colour = np.array((0.60, 0.61, 0.60)) * ((0.62 + 0.40 * slat) * (1 + 0.03 * fine + 0.06 * broad))[..., None]
    return textures.save(folder, "shutter", colour), textures.save(folder, "shutter_n", textures.normal_map(4 * slat, 1.0), color=False)


def library(work):
    flat = lambda name, colour, rough: base.material(name, colour, None, rough)
    made = {
        "tile_cream": base.material("M_House_TileCream", *tile(work, "tile_cream", (0.74, 0.68, 0.56), 71), 0.45),
        "tile_pink": base.material("M_House_TilePink", *tile(work, "tile_pink", (0.66, 0.50, 0.44), 74), 0.45),
        "plaster": base.material("M_House_Plaster", plaster(work, "plaster", (0.62, 0.61, 0.57), 81, 0.45), None, 0.95),
        "concrete": base.material("M_House_Concrete", plaster(work, "concrete", (0.48, 0.47, 0.45), 85, 0.60), None, 0.95),
        "blue": base.material("M_House_SheetBlue", *ribbed(work, "sheet_blue", (0.20, 0.36, 0.50), 91, 0.35), 0.55),
        "green": base.material("M_House_SheetGreen", *ribbed(work, "sheet_green", (0.22, 0.42, 0.33), 93, 0.45), 0.55),
        "grey": base.material("M_House_SheetGrey", *ribbed(work, "sheet_grey", (0.58, 0.59, 0.57), 95, 0.70), 0.55),
        "shutter": base.material("M_House_Shutter", *shutter(work), 0.5),
        "glass": flat("M_House_Glass", (0.035, 0.05, 0.055), 0.12), "alu": flat("M_House_Aluminium", (0.42, 0.42, 0.41), 0.4),
        "steel": flat("M_House_Stainless", (0.55, 0.56, 0.57), 0.25), "door": flat("M_House_Door", (0.22, 0.07, 0.05), 0.5),
        "dark": flat("M_House_Dark", (0.05, 0.05, 0.05), 0.8), "white": flat("M_House_White", (0.70, 0.70, 0.68), 0.6),
    }
    return list(made), list(made.values())


SCALE = {"tile_cream": 0.96, "tile_pink": 0.96, "plaster": 4.0, "concrete": 4.0, "shutter": 0.8, "blue": 4.0, "green": 4.0, "grey": 4.0}


# ---- 建構工具 ----

class House(base.Mesh):
    """width 沿東西向，depth 沿南北向。面的 u 座標：前後面為東向，左右面為北向。"""

    def __init__(self, width, depth, lod, names):
        super().__init__()
        self.w, self.d, self.lod, self.names = width, depth, lod, names

    def quad(self, points, outward, material):
        p = np.asarray(points, float)
        if np.cross(p[1] - p[0], p[3] - p[0]) @ np.asarray(outward, float) < 0:
            p = p[[1, 0, 3, 2]]
        n = unit(np.cross(p[1] - p[0], p[3] - p[0]))
        flat = np.array([n[1], -n[0], 0.0])  # 水平方向，浪板與面磚都依此對齊
        x = unit(flat) if np.linalg.norm(flat) > 1e-6 else np.array([1.0, 0, 0])
        y = np.cross(n, x)
        uv = np.stack([p @ x, p @ y], axis=1) / SCALE.get(material, 1.0)
        order = [[0, 1], [3, 2]]
        self.grid(p[order], uv[order], self.names.index(material), np.tile(n, (4, 1)))

    def box(self, low, high, material, hide=()):
        """hide 列出不需要的面，例如貼牆的一側。"""
        a, b = np.minimum(low, high).astype(float), np.maximum(low, high).astype(float)
        for axis in range(3):
            for sign in (-1, 1):
                if (axis, sign) in hide:
                    continue
                i, j = [k for k in range(3) if k != axis]
                corner = lambda s, t: [(b if s else a)[k] if k == i else (b if t else a)[k] if k == j else (b if sign > 0 else a)[k] for k in range(3)]
                n = np.zeros(3)
                n[axis] = sign
                self.quad([corner(0, 0), corner(1, 0), corner(1, 1), corner(0, 1)], n, material)

    def slab(self, corners, thick, material):
        """斜屋頂：corners 為上表面四角，向下加厚。"""
        top = np.asarray(corners, float)
        low = top - [0, 0, thick]
        self.quad(top, [0, 0, 1], material)
        self.quad(low, [0, 0, -1], material)
        middle = top.mean(0)
        for k in range(4):
            m = (k + 1) % 4
            out = (top[k] + top[m]) / 2 - middle
            self.quad([low[k], low[m], top[m], top[k]], out, material)

    def at(self, face, u, z, out):
        return {"front": (u, self.d / 2 + out, z), "back": (u, -self.d / 2 - out, z),
                "left": (-self.w / 2 - out, u, z), "right": (self.w / 2 + out, u, z)}[face]

    INWARD = {"front": (1, -1), "back": (1, 1), "left": (0, 1), "right": (0, -1)}

    def on(self, face, u0, u1, z0, z1, o0, o1, material):
        """貼在牆面上的方塊，凸出 o0 到 o1，省略看不到的背面。"""
        self.box(self.at(face, u0, z0, o0), self.at(face, u1, z1, o1), material, (self.INWARD[face],) if o0 <= 0 else ())

    def flat(self, face, u0, u1, z0, z1, out, material):
        n = np.subtract(self.at(face, 0, 0, 1), self.at(face, 0, 0, 0))
        self.quad([self.at(face, u0, z0, out), self.at(face, u1, z0, out), self.at(face, u1, z1, out), self.at(face, u0, z1, out)], n, material)

    def body(self, height, front, side, roof):
        w, d = self.w / 2, self.d / 2
        for face, half in (("front", w), ("back", w), ("left", d), ("right", d)):
            self.flat(face, -half, half, -SINK, height, 0, front if face == "front" else side)
        self.quad([(-w, -d, height), (w, -d, height), (w, d, height), (-w, d, height)], [0, 0, 1], roof)

    def rim(self, face, u, z, wide, high, out=0.05, bar=0.06, material="alu"):
        a, b = u - wide / 2, u + wide / 2
        self.on(face, a - bar, a, z - bar, z + high + bar, 0, out, material)
        self.on(face, b, b + bar, z - bar, z + high + bar, 0, out, material)
        self.on(face, a, b, z + high, z + high + bar, 0, out, material)
        self.on(face, a, b, z - bar, z, 0, out, material)

    def window(self, face, u, z, wide, high, panes=2, grille=False):
        self.flat(face, u - wide / 2, u + wide / 2, z, z + high, 0.02, "glass")
        if self.lod == 2:
            return
        self.rim(face, u, z, wide, high)
        for k in range(1, panes):
            x = u - wide / 2 + wide * k / panes
            self.on(face, x - 0.025, x + 0.025, z, z + high, 0, 0.045, "alu")
        if self.lod == 0:
            self.on(face, u - wide / 2 - 0.12, u + wide / 2 + 0.12, z - 0.16, z - 0.06, 0, 0.10, "concrete")
            if grille:
                self.grille(face, u, z, wide, high)

    def grille(self, face, u, z, wide, high, reach=0.38):
        """外凸的不鏽鋼鐵窗。"""
        a, b, t = u - wide / 2 - 0.10, u + wide / 2 + 0.10, 0.012
        z0, z1 = z - 0.10, z + high + 0.10
        for h in (z0, z0 + 0.35, (z0 + z1) / 2, z1):
            self.on(face, a, b, h - t, h + t, reach - t, reach + t, "steel")
            for x in (a, b):
                self.on(face, x - t, x + t, h - t, h + t, 0, reach, "steel")
        for x in np.linspace(a, b, max(int((b - a) / 0.13), 2) + 1):
            self.on(face, x - 0.007, x + 0.007, z0, z1, reach - 0.007, reach + 0.007, "steel")
        for o in (reach / 3, 2 * reach / 3):
            for x in (a, b):
                self.on(face, x - 0.007, x + 0.007, z0, z1, o - 0.007, o + 0.007, "steel")
        self.on(face, a, b, z0 - 0.02, z0, 0, reach, "steel")
        self.on(face, a - 0.05, b + 0.05, z1, z1 + 0.02, 0, reach + 0.08, "steel")

    def shutter(self, face, u, wide, high):
        self.flat(face, u - wide / 2, u + wide / 2, 0.02, high, 0.045, "shutter")
        if self.lod < 2:
            for x in (u - wide / 2, u + wide / 2):
                self.on(face, x - 0.05, x + 0.05, 0, high, 0, 0.07, "alu")
            self.on(face, u - wide / 2 - 0.08, u + wide / 2 + 0.08, high, high + 0.34, 0, 0.16, "alu")

    def door(self, face, u, wide, high, material="door"):
        self.flat(face, u - wide / 2, u + wide / 2, 0.02, high, 0.045, material)
        if self.lod < 2:
            self.rim(face, u, 0.08, wide, high - 0.08, 0.06, 0.07, "steel" if material == "door" else "alu")
        if self.lod == 0:
            for z in (0.35, 1.15):
                self.on(face, u - wide * 0.32, u + wide * 0.32, z, z + 0.62, 0.045, 0.062, material)
            self.on(face, u + wide * 0.36, u + wide * 0.42, 0.95, 1.12, 0.045, 0.10, "steel")

    def balcony(self, z, wide, reach, wall):
        """樓板、矮牆與扶手。"""
        a, b = -wide / 2, wide / 2
        self.on("front", a, b, z - 0.16, z, 0, reach, "concrete")
        self.on("front", a, b, z, z + 0.62, reach - 0.12, reach, wall)
        for x in (a, b - 0.12):
            self.on("front", x, x + 0.12, z, z + 0.62, 0, reach - 0.12, wall)
        if self.lod == 2:
            return
        for h in ([0.80, 0.94, 1.08] if self.lod == 0 else [0.86, 1.06]):
            self.on("front", a + 0.03, b - 0.03, z + h - 0.02, z + h + 0.02, reach - 0.08, reach - 0.04, "steel")
            for x in (a + 0.03, b - 0.07):
                self.on("front", x, x + 0.04, z + h - 0.02, z + h + 0.02, 0, reach - 0.08, "steel")
        if self.lod == 0:
            for x in np.linspace(a + 0.05, b - 0.05, int(wide / 0.9) + 2):
                self.on("front", x - 0.018, x + 0.018, z + 0.62, z + 1.08, reach - 0.078, reach - 0.042, "steel")

    def parapet(self, z, high, front, side):
        w, d, t = self.w / 2, self.d / 2, 0.13
        for low, top, m in (((-w, d - t), (w, d), front), ((-w, -d), (w, -d + t), side), ((-w, -d + t), (-w + t, d - t), side), ((w - t, -d + t), (w, d - t), side)):
            self.box((*low, z), (*top, z + high), m, ((2, -1),))
        if self.lod == 0:
            self.box((-w - 0.04, d - t - 0.04, z + high), (w + 0.04, d + 0.04, z + high + 0.05), "concrete")

    def tank(self, x, y, z):
        """不鏽鋼水塔與腳架。"""
        sides, r = (16, 10, 6)[self.lod], 0.62
        foot, top = z + 0.55, z + 2.05
        path = [(x, y, foot - 0.01), (x, y, foot), (x, y, foot + 0.12), (x, y, top - 0.10), (x, y, top + 0.08), (x, y, top + 0.13)]
        radii = [0.02, r * 0.9, r, r, r * 0.55, 0.02]
        steel = self.names.index("steel")
        if self.lod == 2:
            path, radii = [path[0], path[2], path[3], path[5]], [0.02, r, r, 0.02]
        self.tube(np.array(path), radii, sides, steel, (0, 1), np.linspace(0, 1, len(path)))
        if self.lod < 2:
            for a in (0.8, 2.37, 3.94, 5.51):
                cx, cy = x + 0.48 * np.cos(a), y + 0.48 * np.sin(a)
                self.box((cx - 0.025, cy - 0.025, z), (cx + 0.025, cy + 0.025, foot + 0.06), "alu")

    def cooler(self, face, u, z):
        """分離式冷氣室外機。"""
        if self.lod == 2:
            return
        self.on(face, u - 0.40, u + 0.40, z, z + 0.56, 0.08, 0.38, "white")
        if self.lod == 0:
            self.flat(face, u - 0.32, u + 0.12, z + 0.06, z + 0.50, 0.385, "dark")
            for x in (u - 0.3, u + 0.3):
                self.on(face, x - 0.02, x + 0.02, z - 0.05, z, 0, 0.38, "alu")
            self.on(face, u + 0.30, u + 0.36, 0.3, z + 0.15, 0, 0.05, "white")

    def pipe(self, face, u, top):
        if self.lod == 0:
            self.on(face, u - 0.045, u + 0.045, 0.1, top, 0, 0.09, "white")


# ---- 房屋 ----

def townhouse_a(lod, names):
    """三層樓窄面透天，一樓鐵捲門，樓上陽台，屋頂有樓梯間與水塔。"""
    h = House(4.5, 12.0, lod, names)
    floors, top = (0.0, 3.5, 6.7), 9.9
    h.body(top, "tile_cream", "plaster", "concrete")
    h.shutter("front", -0.62, 2.7, 2.75)
    h.door("front", 1.55, 0.95, 2.2)
    for z in floors[1:]:
        h.balcony(z, 4.5, 1.15, "tile_cream")
        h.window("front", -0.65, z + 0.06, 2.3, 2.2, 3)
        h.window("front", 1.45, z + 1.0, 0.85, 1.2, 1)
        h.window("back", -0.9, z + 1.0, 1.5, 1.25, 2, True)
        h.window("back", 1.2, z + 1.5, 0.6, 0.6, 1)
        h.window("left", 2.4, z + 1.0, 1.2, 1.15, 2)
        h.window("left", -2.8, z + 1.0, 1.2, 1.15, 2, z < 5)
    h.door("back", -1.2, 0.9, 2.1, "alu")
    h.window("back", 0.8, 1.2, 1.3, 1.0, 2, True)
    h.cooler("left", 0.3, 4.4)
    h.cooler("left", 0.3, 7.6)
    h.pipe("left", 5.6, top)
    h.pipe("back", 2.0, top)
    h.parapet(top, 1.05, "tile_cream", "plaster")
    h.box((-2.25, -4.9, top), (0.25, -1.7, top + 2.6), "plaster", ((2, -1),))  # 樓梯間
    h.box((-2.4, -5.05, top + 2.6), (0.4, -1.55, top + 2.75), "concrete")
    if lod < 2:
        h.box((-1.5, -1.70, top + 0.05), (-0.6, -1.66, top + 2.05), "alu", ((1, -1),))
    h.tank(-1.0, -3.4, top + 2.75)
    return h, [((0, 0, top / 2), (4.5, 12.0, top))]


def townhouse_b(lod, names):
    """兩層樓獨棟透天，粉色面磚，頂樓以鐵皮加蓋。"""
    h = House(7.2, 10.0, lod, names)
    top = 6.7
    h.body(top, "tile_pink", "plaster", "concrete")
    h.door("front", 0.0, 1.5, 2.3, "door")
    h.window("front", -2.3, 0.9, 1.7, 1.4, 2, True)
    h.window("front", 2.3, 0.9, 1.7, 1.4, 2, True)
    h.balcony(3.4, 7.2, 1.3, "tile_pink")
    for u, wide, panes in ((-2.2, 1.9, 2), (0.2, 1.5, 2), (2.45, 1.5, 2)):
        h.window("front", u, 3.46, wide, 2.15, panes)
    if lod < 2:
        for x in (-3.35, 3.35):  # 陽台下的柱
            h.box((x - 0.15, 6.0, -SINK), (x + 0.15, 6.3, 3.24), "tile_pink", ((2, 1), (2, -1)))
    else:
        for x in (-3.35, 3.35):
            h.box((x - 0.15, 6.0, -SINK), (x + 0.15, 6.3, 3.24), "tile_pink", ((2, 1), (2, -1), (1, -1)))
    for face in ("left", "right"):
        for z in (1.0, 4.4):
            h.window(face, 2.4, z, 1.5, 1.2, 2, z < 2)
            h.window(face, -2.2, z, 1.2, 1.2, 2, z < 2)
    for u, z, wide in ((-2.0, 4.4, 1.5), (1.6, 4.4, 1.5), (2.2, 1.0, 1.4)):
        h.window("back", u, z, wide, 1.2, 2)
    h.door("back", -1.0, 0.9, 2.1, "alu")
    h.cooler("right", 0.1, 4.2)
    h.cooler("left", 0.1, 4.2)
    h.pipe("right", 4.6, top)
    h.pipe("left", 4.6, top)
    h.parapet(top, 0.95, "tile_pink", "plaster")
    # 鐵皮加蓋：四周立柱，後半圍起，雙斜屋頂
    w, d, eave, ridge = 3.9, 5.35, top + 2.35, top + 3.3
    if lod < 2:
        for x in (-3.45, 3.45):
            for y in np.linspace(-4.8, 4.8, 4):
                h.box((x - 0.05, y - 0.05, top), (x + 0.05, y + 0.05, eave), "alu", ((2, -1), (2, 1)))
    h.box((-3.4, -4.8, top + 0.95), (3.4, -0.6, eave), "blue", ((2, -1), (2, 1)))
    for y, out in ((-4.8, -1), (-0.6, 1)):
        rise = eave + (ridge - eave) * (1 - 3.4 / w)
        h.quad([(-3.4, y, eave), (0, y, eave), (0, y, ridge - 0.06), (-3.4, y, rise - 0.06)], [0, out, 0], "blue")
        h.quad([(0, y, eave), (3.4, y, eave), (3.4, y, rise - 0.06), (0, y, ridge - 0.06)], [0, out, 0], "blue")
    for s in (-1, 1):
        h.slab([(0, -d, ridge), (s * w, -d, eave), (s * w, d, eave), (0, d, ridge)], 0.05, "blue")
    h.tank(2.2, 2.6, top)
    return h, [((0, 0, top / 2), (7.2, 10.0, top))]


def gable(h, eave, ridge, wall, roof, over=0.45, open_front=False):
    """雙斜鐵皮屋，屋脊沿南北向。"""
    w, d = h.w / 2, h.d / 2
    base_z = 0.45  # 下段為水泥矮牆
    for face, half in (("back", w), ("left", d), ("right", d)) + (() if open_front else (("front", w),)):
        h.flat(face, -half, half, base_z, eave, 0, wall)
        h.on(face, -half, half, -SINK, base_z, 0, 0.04, "concrete")
    for y, out in ((-d, -1), (d, 1)):
        h.quad([(-w, y, eave), (0, y, eave), (0, y, ridge), (-w, y, eave + 0.001)], [0, out, 0], wall)
        h.quad([(0, y, eave), (w, y, eave), (w, y, eave + 0.001), (0, y, ridge)], [0, out, 0], wall)
    drop = (ridge - eave) / w * over
    for s in (-1, 1):
        h.slab([(0, -d - over, ridge + 0.07), (s * (w + over), -d - over, eave - drop + 0.07), (s * (w + over), d + over, eave - drop + 0.07), (0, d + over, ridge + 0.07)], 0.05, roof)
    if h.lod < 2:
        h.box((-0.22, -d - over, ridge + 0.04), (0.22, d + over, ridge + 0.10), "alu")
    if h.lod == 0:
        for s in (-1, 1):  # 天溝與落水管
            x = s * (w + over)
            h.box((x - 0.07, -d - over, eave - drop - 0.12), (x + 0.07, d + over, eave - drop - 0.01), "alu")
            h.box((s * w, d - 0.35, 0.1), (s * (w + 0.09), d - 0.26, eave - drop - 0.05), "white")


def metal_a(lod, names):
    """鐵皮廠房，正面大鐵捲門。"""
    h = House(9.0, 13.0, lod, names)
    gable(h, 4.4, 6.0, "green", "grey")
    h.shutter("front", -1.3, 4.2, 3.7)
    h.door("front", 2.7, 0.95, 2.15, "alu")
    h.window("front", 2.7, 2.75, 1.5, 0.8, 2)
    for face in ("left", "right"):
        for u in (-4.2, 0.0, 4.2):
            h.window(face, u, 2.2, 2.0, 0.95, 3)
    h.window("back", 0.0, 2.2, 2.4, 0.95, 3)
    h.cooler("right", 5.4, 2.5)
    if lod == 0:
        for u in np.linspace(-1.1, 1.1, 2):  # 山牆百葉
            for z in np.linspace(4.65, 5.05, 5):
                h.on("front", u - 0.45, u + 0.45, z, z + 0.045, 0, 0.05, "alu")
    h.slab([(-3.8, 6.5, 4.32), (1.2, 6.5, 4.32), (1.2, 7.7, 4.08), (-3.8, 7.7, 4.08)], 0.04, "grey")
    return h, [((0, 0, 2.2), (9.0, 13.0, 4.4))]


def metal_b(lod, names):
    """農用工寮，正面敞開，單側放置農具間。"""
    h = House(6.0, 5.0, lod, names)
    gable(h, 2.7, 3.6, "grey", "blue", 0.4, True)
    w, d = 3.0, 2.5
    for face, half in (("back", w), ("left", d), ("right", d)):  # 內側牆面
        inner = {"back": [(-w, -d + 0.03), (w, -d + 0.03)], "left": [(-w + 0.03, -d), (-w + 0.03, d)], "right": [(w - 0.03, -d), (w - 0.03, d)]}[face]
        out = {"back": (0, 1, 0), "left": (1, 0, 0), "right": (-1, 0, 0)}[face]
        (x0, y0), (x1, y1) = inner
        h.quad([(x0, y0, 0), (x1, y1, 0), (x1, y1, 2.7), (x0, y0, 2.7)], out, "grey")
    h.box((-w, -d, -SINK), (w, d, 0.05), "concrete", ((2, -1),))
    for x in (-w + 0.06, 0.5, w - 0.06):
        h.box((x - 0.05, d - 0.10, 0), (x + 0.05, d, 2.7), "alu", ((2, -1), (2, 1)))
    if lod < 2:
        h.box((-w, d - 0.09, 2.58), (w, d - 0.01, 2.70), "alu")
        h.box((0.5, -d + 0.03, 0.05), (0.54, d - 0.1, 2.3), "grey", ((2, -1),))
        h.box((-2.6, -2.2, 0.05), (-1.3, -1.5, 0.85), "door", ((2, -1),))
        h.box((-1.1, -2.2, 0.05), (-0.4, -1.6, 0.60), "white", ((2, -1),))
    h.window("left", 0.2, 1.2, 1.2, 0.8, 2)
    walls = [((0, -2.475, 1.35), (6.0, 0.05, 2.7)), ((-2.975, 0, 1.35), (0.05, 5.0, 2.7)), ((2.975, 0, 1.35), (0.05, 5.0, 2.7))]
    return h, walls


PLANS = [
    ("townhouse_a", "三層樓窄面透天厝，米色面磚", townhouse_a), ("townhouse_b", "兩層樓獨棟透天厝，粉色面磚，頂樓鐵皮加蓋", townhouse_b),
    ("metal_a", "鐵皮廠房", metal_a), ("metal_b", "農用鐵皮工寮，正面敞開", metal_b),
]


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    out = Path(args[0]).resolve() / VERSION
    if out.exists():
        raise SystemExit(f"{out} 已存在，版本不可變")
    work = Path(args[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    names, materials = library(work)
    out.mkdir(parents=True)
    assets = []
    for asset, label, make in PLANS:
        lods = []
        for lod in range(3):
            mesh, solids = make(lod, names)
            obj = mesh.build(f"{asset}_lod{lod}", materials)
            base.used_only(obj)
            path = out / f"{asset}_lod{lod}.glb"
            base.export(obj, path)
            obj.data.calc_loop_triangles()
            lods.append({"path": path.name, "triangles": len(obj.data.loop_triangles), "bytes": path.stat().st_size,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        collision = [{"shape": "box", "center_enh": list(map(float, c)), "size_enh": list(map(float, s))} for c, s in solids]
        assets.append({"asset": asset, "label": label, "footprint_m": [mesh.w, mesh.d], "lods": lods, "collision": collision})
        print("ASSET", asset, [(x["triangles"], x["bytes"] // 1024) for x in lods])
    data = {
        "version": VERSION, "license": "project-internal", "source": "專案自製，程式產生，未使用外部模型或照片",
        "represents": "一般鄉間外形，不對應任何真實住戶或地址", "dimensions": "估計值，未經現場量測",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "建物地面中心", "front": "yaw 0 時正面朝北", "assets": assets,
    }
    (out / "houses.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
