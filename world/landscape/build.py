"""產生草叢、灌木與闊葉樹 GLB。用法見 README.md。

軸向、單位、網格與匯出方式沿用 world/plants/build.py。外形為一般植株，不代表特定樹種。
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
Mesh, UP, unit = base.Mesh, base.UP, base.unit

VERSION = "0.1.0"
COLUMNS = 8  # 草葉貼圖的顏色欄數


# ---- 貼圖 ----

def blades(folder):
    """每欄一種草色，由下往上從枯褐轉綠。最右一欄為芒穗。"""
    rng = np.random.default_rng(1)
    v = (np.arange(256) + 0.5)[:, None] / 256 * np.ones((1, 16 * COLUMNS))
    out = np.zeros((256, 16 * COLUMNS, 3))
    fine = textures.noise(v.shape, 0.8, 2)
    for k in range(COLUMNS):
        part = np.s_[:, 16 * k : 16 * k + 16]
        tint = np.array((0.25, 0.37, 0.11)) * rng.uniform(0.8, 1.2) + np.array((0.10, 0.05, 0.0)) * rng.random()
        colour = textures.mix((0.30, 0.25, 0.12), tint, textures.smooth(0.0, 0.4, v[part]))
        colour = textures.mix(colour, (0.50, 0.48, 0.22), 0.55 * textures.smooth(0.75, 1.0, v[part]))
        if k == COLUMNS - 1:
            colour = np.full_like(colour, 1) * (0.62, 0.55, 0.42)
        edge = np.abs(np.linspace(-1, 1, 16))[None, :]
        out[part] = colour * (1 + 0.08 * fine[part] - 0.12 * edge)[..., None]
    return textures.save(folder, "grass_blade", out)


def leaves(folder, name, tint, size, seed):
    """2×2 葉簇，每格約四十片小葉，留透明邊。"""
    rng = np.random.default_rng(seed)
    out = np.zeros((1024, 1024, 4))
    for index in range(4):
        tile = np.zeros((512, 512, 4))
        tile[..., :3] = np.array(tint) * 0.8
        for k in range(5):
            textures._stroke(tile, (0.5, 0.03), np.pi / 2 + rng.uniform(-0.75, 0.75), rng.uniform(0.5, 0.75), 0.012, (0.24, 0.19, 0.11), veins=0, power=0.3)
        for k in range(46):
            depth = k / 45
            a, r = rng.uniform(0, 2 * np.pi), 0.34 * np.sqrt(rng.random())
            spot = np.array([0.5 + r * np.cos(a), 0.5 + r * np.sin(a)])
            colour = np.array(tint) * (0.62 + 0.55 * depth) * rng.uniform(0.88, 1.14)
            length = size * rng.uniform(0.8, 1.15)
            textures._stroke(tile, spot, a + rng.uniform(-0.8, 0.8), length, length * 0.46, colour, veins=5)
        row, col = divmod(index, 2)
        out[row * 512 : row * 512 + 512, col * 512 : col * 512 + 512] = tile
    return textures.save(folder, name, out)


def surface(folder, name, tint, seed):
    """樹冠內層與遠景的密葉面，可無縫拼接。"""
    rng = np.random.default_rng(seed)
    canvas = np.zeros((512, 512, 4))
    canvas[..., :3] = np.array(tint) * 0.22
    for k in range(520):
        depth = k / 519
        length = rng.uniform(0.07, 0.12)
        textures._stroke(canvas, rng.random(2), rng.uniform(0, 2 * np.pi), length, length * 0.45,
                         np.array(tint) * (0.35 + 0.65 * depth) * rng.uniform(0.85, 1.15), wrap=True)
    return textures.save(folder, name, canvas[..., :3])


def bark(folder):
    n = 256
    streak = textures.noise((n, n), 1.0, 5)
    lines = textures.noise((8, n), 0.6, 6).repeat(n // 8, 0)
    shade = 1 + 0.14 * streak + 0.16 * lines
    return textures.save(folder, "bark", np.array((0.36, 0.31, 0.25)) * shade[..., None])


# ---- 草 ----

def blade(mesh, root, azimuth, length, width, lean, column, steps):
    """一片草葉，lean 為末端倒伏角。"""
    out = np.array([np.cos(azimuth), np.sin(azimuth), 0])
    across = np.array([-out[1], out[0], 0])
    s = np.linspace(0, 1, steps + 1)
    angle = 0.12 + lean * s**1.3
    d = np.sin(angle)[:, None] * out + np.cos(angle)[:, None] * UP
    line = root + np.vstack([np.zeros(3), np.cumsum((d[1:] + d[:-1]) / 2 * length / steps, axis=0)])
    half = width / 2 * np.interp(s, [0, 0.3, 0.7, 1], [0.7, 1, 0.75, 0.08])
    rows = np.stack([line + across * half[:, None], line - across * half[:, None]], axis=1)
    u = (column + 0.5) / COLUMNS
    uv = [[(u - 0.4 / COLUMNS, y), (u + 0.4 / COLUMNS, y)] for y in s]
    face = np.cross(-across, d[len(d) // 2])
    if face[2] < 0:
        rows, face = rows[:, ::-1], -face
    mesh.grid(rows, uv, 0, np.tile(unit(UP + face * 0.3), (len(s) * 2, 1)))


def grass(name, height, radius, counts, width, plumes, seed, lod, materials):
    rng = np.random.default_rng(seed)
    mesh = Mesh()
    count, steps = counts[lod], [4, 2, 1][lod]
    for k in range(count):
        a, r = rng.uniform(0, 2 * np.pi), radius * np.sqrt(rng.random())
        tall = height * rng.uniform(0.55, 1.1) * (1 - 0.25 * r / radius)
        root = np.array([r * np.cos(a), r * np.sin(a), -0.05])
        blade(mesh, root, a + rng.uniform(-1.2, 1.2), tall, width * [1, 1.8, 3.6][lod], rng.uniform(0.35, 1.35), rng.integers(COLUMNS - 1), steps)
    for k in range(plumes if lod < 2 else plumes // 2):
        a = rng.uniform(0, 2 * np.pi)
        root = np.array([0.4 * radius * np.cos(a), 0.4 * radius * np.sin(a), -0.05])
        tall = height * rng.uniform(1.15, 1.35)
        blade(mesh, root, a, tall, 0.012 if lod == 0 else 0.03, 0.25, 2, steps)
        tip = root + UP * tall * 0.80 + 0.17 * tall * np.array([np.cos(a), np.sin(a), 0])
        for j in range([9, 4, 2][lod]):
            blade(mesh, tip + UP * 0.012 * j, a + rng.uniform(-0.9, 0.9), rng.uniform(0.18, 0.27), [0.012, 0.03, 0.06][lod], 0.9, COLUMNS - 1, max(steps // 2, 1))
    return mesh.build(name, materials)


# ---- 灌木與樹 ----

def lobe(mesh, centre, radius, sides, rings, material, tile):
    """樹冠的一團，法線朝外。"""
    a, p = np.meshgrid(np.linspace(0, 2 * np.pi, sides + 1), np.linspace(-np.pi / 2 * 0.95, np.pi / 2 * 0.95, rings + 1))
    n = np.stack([np.cos(p) * np.cos(a), np.cos(p) * np.sin(a), np.sin(p)], axis=-1)
    uv = np.stack([a / (2 * np.pi) * max(round(2 * np.pi * radius[0] / tile), 1), (p / np.pi + 0.5) * np.pi * radius[2] / tile], axis=-1)
    points = centre + n * radius
    normal = n / radius
    mesh.grid(points, uv, material, normal / np.linalg.norm(normal, axis=-1, keepdims=True))


def cards(mesh, lobes, middle, count, size, rng, material, ceiling):
    """葉簇卡片沿各團表面分布，法線取樹冠外向，避免卡片感。"""
    share = np.array([r[0] * r[2] for _, r in lobes])
    share = share / share.sum()
    for _ in range(count):
        centre, radius = lobes[rng.choice(len(lobes), p=share)]
        n = unit(rng.standard_normal(3) + UP * 0.35)
        p = centre + n * radius * rng.uniform(0.82, 1.06)
        soft = unit(0.6 * n + 0.6 * unit(p - middle) + 0.25 * UP)
        face = unit(n + 0.75 * rng.standard_normal(3))
        if face @ soft < 0.15:
            face = unit(face + soft * (0.4 - face @ soft))
        x = unit(np.cross(face, rng.standard_normal(3)))
        y = np.cross(face, x)
        half = size * rng.uniform(0.75, 1.2) / 2
        rows = np.array([[p - x * half - y * half, p + x * half - y * half], [p - x * half + y * half, p + x * half + y * half]])
        rows[..., 2] -= max(rows[..., 2].max() - ceiling, 0)  # 各 LOD 頂端一致
        col, row = rng.integers(2), rng.integers(2)
        uv = [[((col + i) / 2, (row + j) / 2) for i in (0.01, 0.99)] for j in (0.01, 0.99)]
        mesh.grid(rows, uv, material, np.tile(soft, (4, 1)))


def woody(name, plan, seed, lod, materials):
    """plan 含總高 height、冠幅 spread、枝下高 clear、樹幹半徑 trunk、團數、各級卡片數與大小。"""
    shape = np.random.default_rng(seed)  # 各 LOD 共用，輪廓一致
    rng = np.random.default_rng(seed * 10 + lod)
    mesh = Mesh()
    height, spread, clear = plan["height"], plan["spread"], plan["clear"]
    deep = height - clear
    middle = np.array([0, 0, clear + deep * 0.42])
    lobes = [(np.array([0, 0, height - deep * 0.40]), np.array([0.30 * spread, 0.30 * spread, 0.38 * deep]))]
    count = plan["lobes"]
    for k in range(count):
        a = 2 * np.pi * (k + shape.uniform(-0.25, 0.25)) / count
        out = spread * shape.uniform(0.21, 0.29)
        up = clear + deep * shape.uniform(0.26, 0.62)
        wide = spread * shape.uniform(0.17, 0.24)
        lobes.append((np.array([out * np.cos(a), out * np.sin(a), up]), np.array([wide, wide, deep * shape.uniform(0.20, 0.28)])))

    sides, rings = [(10, 6), (8, 4), (6, 3)][lod]
    inner = [0.80, 0.84, 0.86][lod]
    for centre, radius in lobes:
        lobe(mesh, centre, radius * inner, sides, rings, 0, plan["tile"])
    cards(mesh, lobes, middle, plan["cards"][lod], plan["size"][lod], rng, 1, height * 1.03)

    bow = shape.uniform(-1, 1, 2) * 0.03 * height
    stems = plan["stems"]
    for k in range(stems):
        turn = 2 * np.pi * k / stems + 0.7
        foot = np.array([np.cos(turn), np.sin(turn), 0]) * (0.10 if stems > 1 else 0)
        top = lobes[0][0] if stems == 1 else lobes[1 + k % count][0]
        t = np.linspace(0, 1, [7, 4, 2][lod])
        path = foot * (1 - t)[:, None] + top * t[:, None]
        path[:, :2] += np.outer(np.sin(np.pi * t), bow)
        path[0, 2] = -0.2
        radius = plan["trunk"] * (1 - 0.72 * t) * (1 + 0.45 * np.exp(-t * height / 0.5))
        mesh.tube(path, radius, [10, 6, 4][lod], 2, (0, max(round(2 * np.pi * plan["trunk"] / 0.5), 1)), t * height / 1.0)
    if stems == 1 and lod < 2:
        for centre, _ in lobes[1:]:
            start = np.array([0, 0, clear * 0.9 + 0.12 * deep])
            t = np.linspace(0, 1, 4 if lod == 0 else 3)
            path = start + (centre - start) * t[:, None] - UP * (0.06 * deep * np.sin(np.pi * t))[:, None]
            mesh.tube(path, plan["trunk"] * 0.42 * (1 - 0.7 * t), 6 if lod == 0 else 4, 2, (0, 1), t * 2)
    return mesh.build(name, materials)


SHRUB = {"clear": 0.12, "trunk": 0.03, "stems": 4, "tile": 0.9, "size": (0.42, 0.62, 0.8)}
TREE = {"stems": 1, "tile": 1.6, "size": (0.95, 1.45, 2.0)}


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    out = Path(args[0]).resolve() / VERSION
    if out.exists():
        raise SystemExit(f"{out} 已存在，版本不可變")
    work = Path(args[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    green, olive = (0.17, 0.30, 0.09), (0.25, 0.34, 0.11)
    turf = [base.material("M_GrassBlade", blades(work), None, 0.8)]
    trunk = base.material("M_Bark", bark(work), None, 0.9)
    tree = [base.material("M_TreeInner", surface(work, "tree_inner", green, 11), None, 0.9),
            base.material("M_TreeLeaf", leaves(work, "tree_leaf", green, 0.15, 12), None, 0.7, cutout=True), trunk]
    bush = [base.material("M_ShrubInner", surface(work, "shrub_inner", olive, 13), None, 0.9),
            base.material("M_ShrubLeaf", leaves(work, "shrub_leaf", olive, 0.18, 14), None, 0.7, cutout=True), trunk]
    plans = [
        ("grass_low", "低矮雜草，約 1.2 m 寬一叢", lambda n, l: grass(n, 0.38, 0.62, (260, 100, 34), 0.020, 0, 1, l, turf), None),
        ("grass_tall", "高草叢，帶穗", lambda n, l: grass(n, 1.25, 0.32, (110, 40, 14), 0.020, 7, 2, l, turf), None),
        ("shrub_a", "雜木灌叢，矮", lambda n, l: woody(n, SHRUB | {"height": 1.5, "spread": 2.0, "lobes": 5, "cards": (420, 130, 55)}, 3, l, bush), None),
        ("shrub_b", "雜木灌叢，高", lambda n, l: woody(n, SHRUB | {"height": 2.7, "spread": 2.8, "lobes": 6, "cards": (620, 180, 70)}, 4, l, bush), None),
        ("tree_a", "闊葉樹，中株", lambda n, l: woody(n, TREE | {"height": 8.5, "spread": 7.0, "clear": 2.2, "trunk": 0.16, "lobes": 7, "cards": (1000, 300, 100)}, 5, l, tree), (0.16, 2.6)),
        ("tree_b", "闊葉樹，高株", lambda n, l: woody(n, TREE | {"height": 12.5, "spread": 8.5, "clear": 3.6, "trunk": 0.22, "lobes": 8, "cards": (1500, 420, 120)}, 6, l, tree), (0.22, 4.2)),
    ]
    out.mkdir(parents=True)
    assets = []
    for asset, label, make, trunk_size in plans:
        lods = []
        for lod in range(3):
            obj = make(f"{asset}_lod{lod}", lod)
            base.used_only(obj)
            path = out / f"{asset}_lod{lod}.glb"
            base.export(obj, path)
            obj.data.calc_loop_triangles()
            lods.append({"path": path.name, "triangles": len(obj.data.loop_triangles), "bytes": path.stat().st_size,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        collision = {"shape": "capsule", "radius_m": trunk_size[0], "height_m": trunk_size[1]} if trunk_size else None
        assets.append({"asset": asset, "label": label, "lods": lods, "collision": collision})
        print("ASSET", asset, [(x["triangles"], x["bytes"] // 1024) for x in lods])
    data = {
        "version": VERSION, "license": "project-internal", "source": "專案自製，程式產生，未使用外部模型或照片",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "地面中心", "assets": assets,
    }
    (out / "plants.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
