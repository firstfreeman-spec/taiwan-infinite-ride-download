"""產生小琉球環島公路旁常見的次生林樹木 GLB：血桐、構樹、銀合歡。用法見 README.md。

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
BARK_M = 1.0  # 樹皮貼圖一格代表的長度
N = 512  # 枝葉貼圖一格的像素


# ---- 貼圖 ----

def blade(tile, tip, angle, size, tint, outline, veins, hub=0.0):
    """畫一片寬葉。tip 為葉柄接點，angle 為葉尖方向，outline(a) 為離葉尖方向 a 時的邊緣半徑，hub 為接點離葉基的距離。"""
    reach = size * 1.15
    x0, x1 = (int(np.clip((tip[0] + s * reach) * N, 0, N)) for s in (-1, 1))
    y0, y1 = (int(np.clip((tip[1] + s * reach) * N, 0, N)) for s in (-1, 1))
    if x0 >= x1 or y0 >= y1:
        return
    px, py = np.meshgrid((np.arange(x0, x1) + 0.5) / N - tip[0], (np.arange(y0, y1) + 0.5) / N - tip[1])
    along, side = px * np.cos(angle) + py * np.sin(angle), -px * np.sin(angle) + py * np.cos(angle)
    r, a = np.hypot(along, side) / size, np.arctan2(side, along)
    edge = outline(a)
    cover = np.clip((edge - r) * size * N + 0.5, 0, 1)
    rib = np.zeros_like(r)
    for turn, length in veins:  # 掌狀主脈
        off = np.abs((a - turn + np.pi) % (2 * np.pi) - np.pi)
        rib = np.maximum(rib, np.exp(-((np.sin(np.minimum(off, np.pi / 2)) * r / 0.016) ** 2)) * (r < length * edge))
    ripple = 0.025 * np.cos(2 * np.pi * (r * 7 - 1.2 * np.abs(a)))
    shade = 1 + ripple + 0.09 * np.sign(side) * textures.smooth(0, 0.08, np.abs(side) / size) - 0.10 * np.clip(r / np.maximum(edge, 0.1), 0, 1) ** 3
    colour = np.asarray(tint) * shade[..., None]
    colour = textures.mix(colour, np.minimum(np.asarray(tint) * 1.35 + 0.05, 1), 0.55 * rib)
    if hub:
        colour = textures.mix(colour, (0.50, 0.52, 0.30), np.exp(-((r / 0.05) ** 2)))
    part = tile[y0:y1, x0:x1]
    # 葉緣下方留一圈暗影，葉片交疊時才分得開
    halo = np.clip((edge + 0.09 - r) / 0.09, 0, 1) * (part[..., 3] > 0) * 0.35
    part[..., :3] *= 1 - halo[..., None]
    part[..., :3] = part[..., :3] * (1 - cover[..., None]) + colour * cover[..., None]
    part[..., 3] = np.maximum(part[..., 3], cover)


def shield(a):
    """血桐：葉柄接在葉面內側，近圓，葉尖短尖。"""
    b = np.abs(a)
    return 0.60 + 0.12 * np.cos(b) + 0.26 * np.exp(-((b / 0.24) ** 2)) - 0.05 * np.cos(2 * b)


def heart(a):
    """構樹未裂葉：闊卵形、心形基部、粗鋸齒。"""
    b = np.abs(a)
    r = np.interp(b, [0, 0.12, 0.35, 0.8, 1.4, 2.1, 2.6, 2.95, np.pi], [1.0, 0.86, 0.74, 0.62, 0.52, 0.42, 0.36, 0.20, 0.05])
    return r * (1 + 0.035 * np.sign(np.sin(b * 34)) * (b < 2.6))


def lobed(a):
    """構樹幼枝葉：三至五裂。"""
    b = np.abs(a)
    r = np.interp(b, [0, 0.14, 0.30, 0.48, 0.72, 0.92, 1.12, 1.45, 1.75, 2.0, 2.5, 2.9, np.pi],
                  [1.0, 0.80, 0.58, 0.30, 0.62, 0.84, 0.58, 0.28, 0.48, 0.50, 0.34, 0.18, 0.05])
    return r * (1 + 0.035 * np.sign(np.sin(b * 34)) * (b < 2.5))


def tiles(folder, name, tint, draw, seed):
    """2×2 枝端葉叢，枝條由各格下緣中央進入。"""
    rng = np.random.default_rng(seed)
    out = np.zeros((2 * N, 2 * N, 4))
    for index in range(4):
        tile = np.zeros((N, N, 4))
        tile[..., :3] = np.array(tint) * 0.75
        draw(tile, rng, np.array(tint))
        edge = np.minimum.reduce(np.meshgrid(*[np.minimum(np.arange(N), N - 1 - np.arange(N))] * 2))
        edge[:12, N // 2 - 20 : N // 2 + 20] = 9
        tile[..., 3] *= edge > 3
        row, col = divmod(index, 2)
        out[row * N : (row + 1) * N, col * N : (col + 1) * N] = tile
    return textures.save(folder, name, out)


def broad(shapes, size, count, stalk, twig):
    """枝端放射的寬葉，shapes 為 (外形, 主脈, 接點明顯, 機率)。"""
    def draw(tile, rng, tint):
        textures._stroke(tile, (0.5, 0.0), np.pi / 2, 0.62, 0.024, twig, veins=0, power=0.2)
        for k in range(count):  # 由下往上、由外往內疊
            at = k / (count - 1)
            turn = (1 if k % 2 else -1) * (1.95 - 1.6 * at) + rng.uniform(-0.25, 0.25)
            root = np.array([0.5, 0.16 + 0.38 * at])
            way = np.array([np.sin(turn), np.cos(turn)])
            reach = stalk * rng.uniform(0.15, 1.25) * (1.15 - 0.55 * at)  # 葉柄長短不一，枝條兩側才不會各排成一串
            textures._stroke(tile, root, np.arctan2(way[1], way[0]), reach, 0.010, tint * 1.5, veins=0, power=0.2)
            spot = root + way * reach
            droop = np.arctan2(way[1] - 0.55, way[0])  # 葉尖下垂
            outline, veins, hub = shapes[rng.choice(len(shapes), p=[x[3] for x in shapes])][:3]
            wide = size * rng.uniform(0.78, 1.12)
            blade(tile, spot, droop + rng.uniform(-0.5, 0.5), wide, tint * rng.uniform(0.76, 1.24), outline, veins, hub)
    return draw


def feather(tile, rng, tint):
    """銀合歡：二回羽狀複葉，羽片 6–8 對，小葉細長成梳狀，間有褐色扁莢。"""
    textures._stroke(tile, (0.5, 0.0), np.pi / 2, 0.80, 0.016, (0.36, 0.33, 0.22), veins=0, power=0.2)
    for k in range(rng.integers(3, 8)):  # 莢果
        spot = np.array([0.5 + rng.uniform(-0.04, 0.04), rng.uniform(0.22, 0.42)])
        textures._stroke(tile, spot, -np.pi / 2 + rng.uniform(-0.75, 0.75), rng.uniform(0.15, 0.20), 0.026, np.array((0.33, 0.20, 0.10)) * rng.uniform(0.8, 1.3), veins=6, power=0.4)
    count = 9
    for k in rng.permutation(count):
        at = k / (count - 1)
        turn = (1 if k % 2 else -1) * (1.75 - 1.5 * at) + rng.uniform(-0.15, 0.15)
        root, length = np.array([0.5, 0.14 + 0.56 * at]), rng.uniform(0.30, 0.38)
        colour, pairs = tint * rng.uniform(0.78, 1.22), rng.integers(6, 9)
        line, lean, steps = [root], [], 14
        for j in range(steps):
            lean.append(np.pi / 2 - turn - np.sign(turn) * 0.7 * (j / steps) ** 1.5)
            line.append(line[-1] + length / steps * np.array([np.cos(lean[-1]), np.sin(lean[-1])]))
        for j in range(steps):
            textures._stroke(tile, line[j], lean[j], length / steps * 1.3, 0.006, colour * 1.35, veins=0, power=0.2)
        for j in range(pairs):
            i = min(int((0.2 + 0.78 * j / (pairs - 1)) * steps), steps - 1)
            size = 0.135 * (0.75 + 0.35 * np.sin(np.pi * (j + 0.8) / pairs))
            for side in (1, -1):
                a = lean[i] + side * np.radians(66 - 26 * j / pairs) + rng.uniform(-0.08, 0.08)
                d = np.array([np.cos(a), np.sin(a)])
                textures._stroke(tile, line[i], a, size, 0.004, colour * 1.3, veins=0, power=0.2)
                for m in range(11):  # 小葉合併成較少較寬的片，遠看才不會破碎
                    foot = line[i] + d * size * (0.08 + 0.09 * m)
                    for hand in (1, -1):
                        textures._stroke(tile, foot, a + hand * 1.05, 0.026, 0.0125, colour * rng.uniform(0.9, 1.1), veins=0, power=0.8)


def bark(folder, name, colour, spots, furrow, seed):
    """樹皮：spots 為淺色斑的比例，furrow 為縱裂的深淺。可無縫拼接。"""
    n = 512
    fine, wide = textures.noise((n, n), 0.7, seed), textures.noise((n, n), 1.5, seed + 1)
    line = 0.5 * textures.noise((1, n), 0.8, seed + 2) + 0.5 * textures.noise((n, n), 1.2, seed + 3)
    crack = furrow * textures.smooth(0.25, 0.6, -line)
    pale = spots * textures.smooth(0.15, 0.6, textures.noise((n, n), 1.35, seed + 4))
    out = np.array(colour) * (1 + 0.10 * fine + 0.12 * wide + 0.08 * line)[..., None]
    out = textures.mix(textures.mix(out, (0.62, 0.62, 0.56), pale), (0.20, 0.13, 0.09), crack)
    return textures.save(folder, name, out), textures.save(folder, f"{name}_n", textures.normal_map(0.4 * fine + line - 2 * crack, 0.6), color=False)


# ---- 樹 ----

def tree(name, plan, lod, materials):
    mesh = base.Mesh()
    clumps, trunk, fork, limbs, middle = mahogany.crown(plan)
    clear, radius = plan["clear"], plan["trunk"]
    around = max(round(2 * np.pi * radius / (BARK_M / 2)), 1)
    z = np.concatenate([[-0.25, 0.0, 0.25], np.linspace(max(0.5, 0.6 * clear), fork, [5, 3, 2][lod])])
    path = trunk(np.maximum(z, 0))
    path[:, 2] = z
    girth = radius * (1 - 0.45 * np.clip(z / fork, 0, 1)) * (1 + 0.35 * np.exp(-np.maximum(z, 0) / 0.22))
    mesh.tube(path, girth, [11, 7, 5][lod], 0, (0, around), z / BARK_M)
    t = np.linspace(0, 1, [4, 3, 2][lod])[:, None]
    mesh.tube(path[-1] * (1 - t) + clumps[0][0] * t, girth[-1] * (1 - 0.8 * t[:, 0]), [7, 5, 3][lod], 0, (0, 1), fork / BARK_M + t[:, 0] * 2)
    if lod < 2:
        for start, tip, _ in limbs:
            t = np.linspace(0, 1, [6, 3][lod])
            span = tip - start
            line = start + span * t[:, None] - UP * (0.08 * np.linalg.norm(span) * np.sin(np.pi * t))[:, None]
            mesh.tube(line, radius * 0.58 * (1 - 0.62 * t), [7, 4][lod], 0, (0, 1), t * np.linalg.norm(span) / BARK_M)
        for centre, _ in clumps[1:]:
            a = np.arctan2(centre[1], centre[0])
            start, tip, _ = min(limbs, key=lambda x: abs((x[2] - a + np.pi) % (2 * np.pi) - np.pi))
            origin = start + (tip - start) * 0.6 - UP * 0.076 * np.linalg.norm(tip - start)
            t = np.linspace(0, 1, [4, 2][lod])
            line = origin + (centre - origin) * t[:, None] + UP * (0.10 * np.linalg.norm(centre - origin) * np.sin(np.pi * t))[:, None]
            mesh.tube(line, radius * 0.24 * (1 - 0.65 * t), [5, 3][lod], 0, (0, 1), t)
    sides, rings = [(8, 5), (7, 4), (6, 3)][lod]
    for centre, size in clumps:  # 內層深色葉面，填補透空
        land.lobe(mesh, centre, size * plan["inner"][lod], sides, rings, 2, 1.1)
    mahogany.leaves(mesh, plan, clumps, middle, lod, np.random.default_rng(plan["seed"] * 10 + lod))
    return mesh.build(name, materials)


FULL, AIRY = (0.46, 0.48, 0.50), (0.16, 0.22, 0.34)
PLANS = [
    ("macaranga_a", "血桐，成株，樹冠低而開展", "macaranga",
     {"height": 6.2, "spread": 7.4, "clear": 1.2, "trunk": 0.13, "clumps": 19, "limbs": 5, "cards": (1150, 420, 160), "size": (1.05, 1.5, 2.1), "seed": 61, "inner": FULL}),
    ("macaranga_b", "血桐，幼株，近地就有葉", "macaranga",
     {"height": 3.2, "spread": 3.6, "clear": 0.5, "trunk": 0.055, "clumps": 11, "limbs": 4, "cards": (420, 170, 75), "size": (0.90, 1.2, 1.6), "seed": 62, "inner": FULL}),
    ("mulberry_a", "構樹，成株", "mulberry",
     {"height": 8.0, "spread": 6.4, "clear": 1.4, "trunk": 0.14, "clumps": 19, "limbs": 5, "cards": (1500, 520, 180), "size": (0.90, 1.35, 1.95), "seed": 63, "inner": FULL}),
    ("mulberry_b", "構樹，幼株，叢生路旁", "mulberry",
     {"height": 3.4, "spread": 2.8, "clear": 0.5, "trunk": 0.045, "clumps": 10, "limbs": 4, "cards": (460, 180, 80), "size": (0.72, 1.0, 1.35), "seed": 64, "inner": FULL}),
    ("leucaena_a", "銀合歡，成株，樹冠窄而疏", "leucaena",
     {"height": 7.4, "spread": 4.4, "clear": 1.7, "trunk": 0.075, "clumps": 15, "limbs": 5, "cards": (560, 250, 110), "size": (0.95, 1.35, 1.9), "seed": 65, "inner": AIRY}),
    ("leucaena_b", "銀合歡，幼株", "leucaena",
     {"height": 4.0, "spread": 2.4, "clear": 0.9, "trunk": 0.035, "clumps": 10, "limbs": 4, "cards": (230, 110, 55), "size": (0.75, 1.0, 1.35), "seed": 66, "inner": AIRY}),
]
SPECIES = {"macaranga": ("血桐", "Macaranga tanarius"), "mulberry": ("構樹", "Broussonetia papyrifera"), "leucaena": ("銀合歡", "Leucaena leucocephala")}


def skins(work):
    green, dull, grey = (0.21, 0.35, 0.10), (0.20, 0.32, 0.10), (0.23, 0.35, 0.13)
    palm = [(turn, 0.92) for turn in (0, 0.62, -0.62, 1.3, -1.3, 2.05, -2.05, 2.75, -2.75)]
    three = [(turn, 0.9) for turn in (0, 0.92, -0.92, 1.9, -1.9)]
    coats = {
        "macaranga": (green, broad([(shield, palm, 0.35, 1.0)], 0.205, 15, 0.27, (0.42, 0.44, 0.30)), ((0.47, 0.44, 0.38), 0.45, 0.10)),
        "mulberry": (dull, broad([(heart, three, 0, 0.75), (lobed, three, 0, 0.25)], 0.215, 19, 0.17, (0.36, 0.32, 0.24)), ((0.42, 0.39, 0.34), 0.35, 0.25)),
        "leucaena": (grey, feather, ((0.36, 0.31, 0.26), 0.20, 0.55)),
    }
    out = {}
    for k, (name, (tint, draw, (colour, spots, furrow))) in enumerate(coats.items()):
        title = name.capitalize()
        skin, relief = bark(work, f"{name}_bark", colour, spots, furrow, 70 + 10 * k)
        out[name] = [base.material(f"M_{title}Bark", skin, relief, 0.92),
                     base.material(f"M_{title}Leaf", tiles(work, f"{name}_shoot", tint, draw, 7 + k), None, 0.85, cutout=True),
                     base.material(f"M_{title}Inner", land.surface(work, f"{name}_inner", tuple(0.92 * x for x in tint), 14 + k), None, 1.0)]
    return out


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    out = Path(args[0]).resolve() / VERSION
    if out.exists():
        raise SystemExit(f"{out} 已存在，版本不可變")
    work = Path(args[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    materials = skins(work)
    out.mkdir(parents=True)
    assets = []
    for asset, label, kind, plan in PLANS:
        lods = []
        for lod in range(3):
            obj = tree(f"{asset}_lod{lod}", plan, lod, materials[kind])
            base.used_only(obj)
            path = out / f"{asset}_lod{lod}.glb"
            base.export(obj, path)
            obj.data.calc_loop_triangles()
            lods.append({"path": path.name, "triangles": len(obj.data.loop_triangles), "bytes": path.stat().st_size,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        name, latin = SPECIES[kind]
        assets.append({"asset": asset, "label": label, "species": {"name": name, "scientific": latin}, "lods": lods,
                       "collision": {"shape": "capsule", "radius_m": plan["trunk"], "height_m": plan["clear"]}})
        print("ASSET", asset, [(x["triangles"], x["bytes"] // 1024) for x in lods])
    data = {
        "version": VERSION, "license": "project-internal", "source": "專案自製，程式產生，未使用外部模型或照片", "dimensions": "估計值，未經現場量測",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "地面中心", "assets": assets,
    }
    (out / "plants.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
