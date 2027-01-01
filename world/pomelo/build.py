"""產生文旦樹 GLB。用法見 README.md。

樹冠骨架、葉叢排列、貼圖與匯出工具取自 world/mahogany、world/landscape 與 world/plants。
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import bpy
import numpy as np

spec = importlib.util.spec_from_file_location("mahogany_build", Path(__file__).resolve().parents[1] / "mahogany" / "build.py")
mahogany = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mahogany)
land, base, textures, UP = mahogany.land, mahogany.base, mahogany.textures, mahogany.UP

VERSION = "0.1.0"
BARK_M = 0.8  # 樹皮貼圖一格代表的長度


# ---- 貼圖 ----

def shoots(folder):
    """2×2 枝端葉叢：單葉互生，寬橢圓，葉柄有小翼。一格約代表 0.65 m。"""
    rng = np.random.default_rng(5)
    out = np.zeros((1024, 1024, 4))
    for index in range(4):
        tile = np.zeros((512, 512, 4))
        tile[..., :3] = (0.12, 0.22, 0.06)
        twigs = [((0.5, 0.0), np.pi / 2, 0.80), ((0.5, 0.16), np.pi / 2 + 0.75, 0.52), ((0.5, 0.20), np.pi / 2 - 0.75, 0.52),
                 ((0.5, 0.36), np.pi / 2 + 0.42, 0.42), ((0.5, 0.40), np.pi / 2 - 0.42, 0.42)]
        for root, angle, length in twigs:
            textures._stroke(tile, root, angle, length, 0.014, (0.30, 0.36, 0.16), veins=0, power=0.2)
        young = rng.random() < 0.6
        for number in rng.permutation(len(twigs)):  # 前後交疊
            root, angle, length = twigs[number]
            count = int(round(length * 13))
            for k in range(count):
                at = 0.22 + 0.74 * k / max(count - 1, 1)
                side = 1 if (k + number) % 2 else -1
                spot = np.array(root) + length * at * np.array([np.cos(angle), np.sin(angle)])
                lean = angle + side * np.radians(74 - 48 * at) + rng.uniform(-0.22, 0.22)
                tint = np.array((0.165, 0.30, 0.075)) * rng.uniform(0.78, 1.22)
                if young and number == 0 and at > 0.75:
                    tint = np.array((0.34, 0.46, 0.13))
                size = rng.uniform(0.17, 0.215)
                stalk = 0.045
                textures._stroke(tile, spot, lean, stalk, 0.022, tint * 1.05, veins=0, power=1.4)
                spot = spot + stalk * 0.9 * np.array([np.cos(lean), np.sin(lean)])
                textures._stroke(tile, spot, lean, size, size * 0.50, tint, veins=7, power=0.82)
        edge = np.minimum.reduce(np.meshgrid(*[np.minimum(np.arange(512), 511 - np.arange(512))] * 2))
        edge[:12, 236:276] = 9  # 枝條由下緣進入
        tile[..., 3] *= edge > 3
        row, col = divmod(index, 2)
        out[row * 512 : row * 512 + 512, col * 512 : col * 512 + 512] = tile
    return textures.save(folder, "pomelo_shoot", out)


def bark(folder):
    """灰褐色樹皮，較平滑，有細縱紋、橫向皮孔與淺色地衣。可無縫拼接。"""
    n = 512
    fine, broad = textures.noise((n, n), 0.7, 21), textures.noise((n, n), 1.5, 22)
    line = textures.noise((1, n), 0.7, 23) * 0.6 + 0.4 * textures.noise((n, n), 1.1, 24)
    spots = textures.smooth(0.30, 0.65, textures.noise((n, n), 1.35, 25))
    colour = np.array((0.39, 0.35, 0.29)) * (1 + 0.10 * fine + 0.14 * broad + 0.12 * line)[..., None]
    colour = textures.mix(colour, (0.60, 0.61, 0.54), 0.50 * spots)
    return textures.save(folder, "pomelo_bark", colour), textures.save(folder, "pomelo_bark_n", textures.normal_map(line + 0.4 * fine, 0.6), color=False)


def peel(folder):
    """採收前後的果皮：黃綠色，果蒂端較綠，有細小油胞。"""
    n = 256
    v = (np.arange(n) + 0.5)[:, None] / n * np.ones((1, n))
    fine, broad = textures.noise((n, n), 0.3, 31), textures.noise((n, n), 1.5, 32)
    colour = textures.mix((0.66, 0.69, 0.25), (0.50, 0.60, 0.19), textures.smooth(0.35, 1.0, v + 0.25 * broad))
    return textures.save(folder, "pomelo_peel", colour * (1 + 0.07 * fine + 0.05 * broad)[..., None])


# ---- 樹 ----

def fruit_spots(plan, clumps, middle):
    """果實位置，各 LOD 共用：樹冠外緣的中下部，不埋進其他葉團。"""
    rng = np.random.default_rng(plan["seed"] + 500)
    spots = []
    for _ in range(20000):
        if len(spots) == plan["fruit"]:
            break
        centre, radius = clumps[rng.integers(len(clumps))]
        a = np.arctan2(centre[1] - middle[1], centre[0] - middle[0]) + rng.uniform(-1.1, 1.1)
        z = rng.uniform(-0.75, 0.15)
        n = np.array([np.sqrt(1 - z * z) * np.cos(a), np.sqrt(1 - z * z) * np.sin(a), z])
        p = centre + n * radius * 0.84 - UP * 0.10
        if p[2] < 0.45 or p[2] > plan["height"] * 0.78:
            continue
        if any(np.linalg.norm((p - c) / r) < 0.80 for c, r in clumps) or any(np.linalg.norm(p - q) < 0.19 for q, _ in spots):
            continue
        spots.append((p, rng.uniform(0.066, 0.080)))
    if len(spots) != plan["fruit"]:
        raise RuntimeError("果實放不下")
    return spots


def fruit(mesh, centre, radius, lod):
    """洋梨形果實，上端收窄成果頸。"""
    sides = [8, 5, 4][lod]
    profile = [[(-0.92, 0.03), (-0.76, 0.62), (-0.32, 1.0), (0.22, 0.93), (0.76, 0.60), (1.12, 0.16)],
               [(-0.92, 0.03), (-0.45, 0.98), (0.42, 0.86), (1.12, 0.16)], [(-0.92, 0.03), (-0.10, 1.08), (1.12, 0.10)]][lod]
    a = np.arange(sides + 1) / sides * 2 * np.pi
    points = [[centre + radius * np.array([r * np.cos(x), r * np.sin(x), z]) for x in a] for z, r in profile]
    uv = [[(k / sides, (z + 0.92) / 2.04) for k in range(sides + 1)] for z, _ in profile]
    mesh.grid(np.array(points), uv, 3)
    if lod == 0:
        top = centre + UP * radius * 1.08
        mesh.tube([top, top + UP * 0.10], [0.006, 0.006], 3, 0, (0, 1), [0, 0.1])


def tree(name, plan, lod, materials, fruiting):
    mesh = base.Mesh()
    clumps, trunk, fork, limbs, middle = mahogany.crown(plan)
    clear, radius = plan["clear"], plan["trunk"]
    around = max(round(2 * np.pi * radius / BARK_M), 1)

    # 主幹短，自低處分成數枝
    z = np.concatenate([[-0.25, 0.0, 0.18], np.linspace(max(0.32, 0.6 * clear), fork, [5, 3, 2][lod])])
    path = trunk(np.maximum(z, 0))
    path[:, 2] = z
    girth = radius * (1 - 0.45 * np.clip(z / fork, 0, 1)) * (1 + 0.35 * np.exp(-np.maximum(z, 0) / 0.18))
    mesh.tube(path, girth, [12, 7, 5][lod], 0, (0, around), z / BARK_M)
    t = np.linspace(0, 1, [4, 3, 2][lod])[:, None]
    mesh.tube(path[-1] * (1 - t) + clumps[0][0] * t, girth[-1] * (1 - 0.8 * t[:, 0]), [8, 5, 3][lod], 0, (0, 1), fork / BARK_M + t[:, 0] * 2)
    if lod < 2:
        for start, tip, _ in limbs:
            t = np.linspace(0, 1, [6, 3][lod])
            span = tip - start
            line = start + span * t[:, None] - UP * (0.08 * np.linalg.norm(span) * np.sin(np.pi * t))[:, None]
            mesh.tube(line, radius * 0.58 * (1 - 0.62 * t), [8, 5][lod], 0, (0, 1), t * np.linalg.norm(span) / BARK_M)
        for centre, _ in clumps[1:]:
            a = np.arctan2(centre[1], centre[0])
            start, tip, _ = min(limbs, key=lambda x: abs((x[2] - a + np.pi) % (2 * np.pi) - np.pi))
            origin = start + (tip - start) * 0.6 - UP * 0.076 * np.linalg.norm(tip - start)
            t = np.linspace(0, 1, [4, 2][lod])
            line = origin + (centre - origin) * t[:, None] + UP * (0.10 * np.linalg.norm(centre - origin) * np.sin(np.pi * t))[:, None]
            mesh.tube(line, radius * 0.24 * (1 - 0.65 * t), [5, 3][lod], 0, (0, 1), t)

    sides, rings = [(8, 5), (7, 4), (6, 3)][lod]
    for centre, size in clumps:  # 內層深色葉面，填補透空
        land.lobe(mesh, centre, size * [0.62, 0.66, 0.72][lod], sides, rings, 2, 0.9)
    mahogany.leaves(mesh, plan, clumps, middle, lod, np.random.default_rng(plan["seed"] * 10 + lod))
    if fruiting:
        for centre, size in fruit_spots(plan, clumps, middle)[:: 2 if lod == 2 else 1]:
            fruit(mesh, centre, size * (1.2 if lod == 2 else 1), lod)
    return mesh.build(name, materials)


OLD = {"height": 4.8, "spread": 5.0, "clear": 0.75, "trunk": 0.15, "clumps": 25, "limbs": 5, "cards": (1650, 640, 225), "size": (0.66, 1.0, 1.5), "seed": 41, "fruit": 42}
MID = {"height": 3.6, "spread": 3.7, "clear": 0.6, "trunk": 0.10, "clumps": 17, "limbs": 4, "cards": (1150, 450, 170), "size": (0.60, 0.88, 1.25), "seed": 42, "fruit": 24}
NEW = {"height": 2.0, "spread": 1.75, "clear": 0.42, "trunk": 0.036, "clumps": 10, "limbs": 4, "cards": (420, 170, 75), "size": (0.46, 0.60, 0.80), "seed": 43, "fruit": 0}
PLANS = [("pomelo_a", "文旦樹，老欉", OLD, False), ("pomelo_a_fruit", "文旦樹，老欉，結果期", OLD, True),
         ("pomelo_b", "文旦樹，成株", MID, False), ("pomelo_b_fruit", "文旦樹，成株，結果期", MID, True), ("pomelo_c", "文旦樹，幼株", NEW, False)]


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    out = Path(args[0]).resolve() / VERSION
    if out.exists():
        raise SystemExit(f"{out} 已存在，版本不可變")
    work = Path(args[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    skin, relief = bark(work)
    materials = [base.material("M_PomeloBark", skin, relief, 0.9), base.material("M_PomeloLeaf", shoots(work), None, 0.85, cutout=True),
                 base.material("M_PomeloInner", land.surface(work, "pomelo_inner", (0.17, 0.30, 0.08), 12), None, 1.0),
                 base.material("M_PomeloFruit", peel(work), None, 0.55)]
    out.mkdir(parents=True)
    assets = []
    for asset, label, plan, fruiting in PLANS:
        lods = []
        for lod in range(3):
            obj = tree(f"{asset}_lod{lod}", plan, lod, materials, fruiting)
            base.used_only(obj)
            path = out / f"{asset}_lod{lod}.glb"
            base.export(obj, path)
            obj.data.calc_loop_triangles()
            lods.append({"path": path.name, "triangles": len(obj.data.loop_triangles), "bytes": path.stat().st_size,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        assets.append({"asset": asset, "label": label, "fruit": fruiting, "lods": lods,
                       "collision": {"shape": "capsule", "radius_m": plan["trunk"], "height_m": plan["clear"]}})
        print("ASSET", asset, [(x["triangles"], x["bytes"] // 1024) for x in lods])
    data = {
        "version": VERSION, "license": "project-internal", "source": "專案自製，程式產生，未使用外部模型或照片",
        "species": {"name": "文旦柚", "scientific": "Citrus maxima"}, "dimensions": "估計值，未經現場量測",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "地面中心", "assets": assets,
    }
    (out / "plants.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
