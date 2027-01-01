"""產生大葉桃花心木 GLB。用法見 README.md。

樹種為暫定，未經確認。網格、貼圖與匯出工具取自 world/plants 與 world/landscape。
"""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import bpy
import numpy as np

spec = importlib.util.spec_from_file_location("landscape_build", Path(__file__).resolve().parents[1] / "landscape" / "build.py")
land = importlib.util.module_from_spec(spec)
spec.loader.exec_module(land)
base, textures, UP, unit = land.base, land.textures, land.UP, land.unit

VERSION = "0.1.0"
BARK_M = 1.6  # 樹皮貼圖一格代表的長度


# ---- 貼圖 ----

def shoots(folder):
    """2×2 枝端葉叢：每格約八片偶數羽狀複葉，自枝端放射後下垂。一格約代表 0.9 m。"""
    rng = np.random.default_rng(3)
    out = np.zeros((1024, 1024, 4))
    for index in range(4):
        tile = np.zeros((512, 512, 4))
        tile[..., :3] = (0.12, 0.22, 0.07)
        textures._stroke(tile, (0.5, 0.0), np.pi / 2, 0.52, 0.022, (0.33, 0.27, 0.19), veins=0, power=0.2)
        turns = np.linspace(-1.75, 1.75, 9) + rng.uniform(-0.1, 0.1, 9)
        for k in rng.permutation(9):  # 前後交疊
            turn = turns[k]  # 0 為朝上，正值向右
            tint = np.array((0.16, 0.30, 0.085)) * rng.uniform(0.78, 1.22)
            if rng.random() < 0.18:
                tint = np.array((0.29, 0.40, 0.13))
            spot = np.array([0.5, 0.42 + 0.06 * rng.random()])
            length, pairs, steps = rng.uniform(0.36, 0.42), rng.integers(4, 7), 12
            line, angles = [spot], []
            for j in range(steps):
                lean = turn + np.sign(turn) * 0.9 * (j / steps) ** 1.4 * min(abs(turn) + 0.35, 1.2)
                angles.append(np.pi / 2 - lean)
                line.append(line[-1] + length / steps * np.array([np.cos(angles[-1]), np.sin(angles[-1])]))
            for j in range(steps):
                textures._stroke(tile, line[j], angles[j], length / steps * 1.25, 0.007, (0.36, 0.40, 0.18), veins=0, power=0.2)
            for j in range(pairs):
                at = 0.25 + 0.72 * j / (pairs - 1)
                i = min(int(at * steps), steps - 1)
                size = rng.uniform(0.125, 0.155) * (0.85 + 0.3 * np.sin(np.pi * at))
                for side in (1, -1):
                    lean = angles[i] + side * np.radians(62 - 30 * at) + rng.uniform(-0.1, 0.1)
                    textures._stroke(tile, line[i + 1], lean, size, size * 0.36, tint * rng.uniform(0.9, 1.12), veins=9, power=0.7)
        edge = np.minimum.reduce(np.meshgrid(*[np.minimum(np.arange(512), 511 - np.arange(512))] * 2))
        edge[:12, 236:276] = 9  # 枝條由下緣進入
        tile[..., 3] *= edge > 3
        row, col = divmod(index, 2)
        out[row * 512 : row * 512 + 512, col * 512 : col * 512 + 512] = tile
    return textures.save(folder, "mahogany_shoot", out)


def bark(folder):
    """褐色樹皮，縱向深裂並成片剝落，可無縫拼接。"""
    n = 1024
    rng = np.random.default_rng(7)
    v, u = np.meshgrid(np.arange(n) / n, np.arange(n) / n, indexing="ij")
    warp = textures.noise((n, n), 1.5, 8)
    gx, gy = np.meshgrid(np.arange(17), np.arange(8))  # 方格加擾動，裂片大小才平均
    spots = np.stack([(gx + 0.5 * (gy % 2) + rng.uniform(0.1, 0.9, gx.shape)) / 17 % 1, (gy + rng.uniform(0.05, 0.95, gy.shape)) / 8], axis=-1).reshape(-1, 2)
    stretch = np.array([1.0, 0.34])  # 裂片縱向較長
    first = np.full((n, n), 9.0)
    second = np.full((n, n), 9.0)
    owner = np.zeros((n, n), int)
    for k, (x, y) in enumerate(spots):
        dx = np.abs(u + 0.022 * warp - x)
        dy = np.abs(v + 0.03 * warp - y)
        dx, dy = np.abs((dx + 0.5) % 1 - 0.5), np.abs((dy + 0.5) % 1 - 0.5)
        d = np.hypot(dx / stretch[0], dy * stretch[1])
        closer = d < first
        second = np.where(closer, first, np.minimum(second, d))
        owner[closer] = k
        first = np.where(closer, d, first)
    crack = 1 - textures.smooth(0.0, 0.016, second - first)
    tone = rng.uniform(0.86, 1.14, len(spots))[owner]
    fresh = (rng.random(len(spots)) < 0.16)[owner]  # 剛剝落處偏紅褐
    fine, broad = textures.noise((n, n), 0.7, 9), textures.noise((n, n), 1.4, 10)
    colour = textures.mix((0.37, 0.31, 0.26), (0.45, 0.31, 0.23), fresh.astype(float))
    colour = colour * (tone * (1 + 0.12 * fine + 0.10 * broad))[..., None]
    colour = textures.mix(colour, (0.15, 0.12, 0.10), 0.85 * crack)
    height = tone * 2 + 0.35 * fine - 2.2 * crack
    return textures.save(folder, "mahogany_bark", colour), textures.save(folder, "mahogany_bark_n", textures.normal_map(height, 0.7), color=False)


# ---- 樹 ----

def crown(plan):
    """各 LOD 共用的骨架：樹幹、主枝與葉團中心。"""
    rng = np.random.default_rng(plan["seed"])
    height, clear, half = plan["height"], plan["clear"], plan["spread"] / 2
    deep = height - clear
    middle = np.array([0, 0, clear + 0.44 * deep])
    count = plan["clumps"]
    dome = height - 0.14 * plan["spread"] - middle[2]
    clumps = []
    for k in range(count):
        z = 0.92 - 1.42 * (k + 0.5) / count + rng.uniform(-0.05, 0.05)
        a = k * np.radians(137.5) + rng.uniform(-0.25, 0.25)
        r = np.sqrt(max(1 - z * z, 0)) * rng.uniform(0.66, 0.82) * (0.25 if k == 0 else 1)  # 頂端一團居中，樹冠才成圓頂
        size = plan["spread"] * rng.uniform(0.185, 0.235)
        top = height - 0.62 * size  # 圓頂不超過總高
        centre = middle + np.array([r * half * np.cos(a), r * half * np.sin(a), z * (dome if z > 0 else 0.53 * deep)])
        centre[2] = min(centre[2], top)
        clumps.append((centre, np.array([size, size, size * 0.72])))
    bow = rng.uniform(-1, 1, 2) * 0.012 * height
    fork = clear + 0.42 * deep

    def trunk(z):
        t = np.clip(np.asarray(z) / fork, 0, 1)
        return np.stack([bow[0] * np.sin(np.pi * t), bow[1] * np.sin(np.pi * t), np.asarray(z, float)], axis=-1)

    limbs = []
    for k in range(plan["limbs"]):
        a = 2 * np.pi * k / plan["limbs"] + rng.uniform(-0.3, 0.3)
        start = clear * 0.96 + (fork - clear) * (0.02 + 0.93 * ((k * 2) % plan["limbs"]) / plan["limbs"])
        rise = rng.uniform(0.9, 1.35)  # 主枝斜上
        reach = half * rng.uniform(0.46, 0.58)
        tip = trunk(start) + np.array([reach * np.cos(a), reach * np.sin(a), reach * rise])
        tip[2] = min(tip[2], height - 1.6 * clumps[0][1][2])
        limbs.append((trunk(start), tip, a))
    return clumps, trunk, fork, limbs, middle


def leaves(mesh, plan, clumps, middle, lod, rng):
    size, folded = plan["size"][lod], lod == 0
    share = np.array([r[0] ** 2 for _, r in clumps])
    share = share / share.sum()
    ceiling = plan["height"]
    for _ in range(plan["cards"][lod]):
        centre, radius = clumps[rng.choice(len(clumps), p=share)]
        n = unit(rng.standard_normal(3) + UP * 0.15)
        p = centre + n * radius * rng.uniform(0.45, [0.95, 0.80, 0.62][lod])  # 遠景卡片較大，往內收以維持輪廓
        soft = unit(0.5 * n + 0.6 * unit(p - middle) + 0.3 * UP)
        grow = unit(0.75 * n + 0.65 * UP + 0.35 * rng.standard_normal(3))  # 枝端朝外朝上，葉片在圖上下垂
        face = unit(soft + 0.55 * rng.standard_normal(3))
        face = unit(face - grow * (face @ grow))
        if face @ soft < 0:
            face = -face
        if face @ soft < 0.3:
            face = unit(face + 0.5 * soft)
            grow = unit(grow - face * (grow @ face))
        across = np.cross(grow, face)
        half = size * rng.uniform(0.8, 1.15) / 2
        low, high = p - grow * half, p + grow * half
        col, row = rng.integers(2), rng.integers(2)
        steps = (-1, 0, 1) if folded else (-1, 1)
        rows = np.array([[c + across * half * x - face * half * 0.22 * abs(x) for x in steps] for c in (low, high)])
        rows[..., 2] -= max(rows[..., 2].max() - ceiling, 0)
        uv = [[((col + 0.5 + 0.495 * x) / 2, (row + y) / 2) for x in steps] for y in (0.005, 0.995)]
        mesh.grid(rows, uv, 1, np.tile(soft, (len(steps) * 2, 1)))


def tree(name, plan, lod, materials):
    mesh = base.Mesh()
    clumps, trunk, fork, limbs, middle = crown(plan)
    radius = plan["trunk"]
    around = max(round(2 * np.pi * radius / (BARK_M / 2)), 1)

    # 主幹：根部略擴張，分枝後漸細
    top = clumps[0][0]
    z = np.concatenate([[-0.25, 0.0, 0.25, 0.7], np.linspace(1.6, fork, [8, 4, 2][lod])]) if lod < 2 else np.array([-0.25, 0.5, fork])
    path = trunk(np.maximum(z, 0))
    path[:, 2] = z
    girth = radius * (1 - 0.38 * np.clip(z / fork, 0, 1)) * (1 + 0.42 * np.exp(-np.maximum(z, 0) / 0.35))
    mesh.tube(path, girth, [14, 8, 5][lod], 0, (0, around), z / BARK_M)
    t = np.linspace(0, 1, [5, 3, 2][lod])[:, None]
    mesh.tube(path[-1] * (1 - t) + top * t, girth[-1] * (1 - 0.8 * t[:, 0]), [9, 6, 4][lod], 0, (0, max(around - 1, 1)), fork / BARK_M + t[:, 0] * 2)

    if lod < 2:
        for start, tip, _ in limbs:
            t = np.linspace(0, 1, [6, 3][lod])
            span = tip - start
            line = start + span * t[:, None] - UP * (0.10 * np.linalg.norm(span) * np.sin(np.pi * t))[:, None]
            mesh.tube(line, radius * 0.46 * (1 - 0.6 * t) * plan["limb"], [8, 5][lod], 0, (0, 1), t * np.linalg.norm(span) / BARK_M)
        for centre, _ in clumps[1:]:
            a = np.arctan2(centre[1], centre[0])
            start, tip, _ = min(limbs, key=lambda x: abs((x[2] - a + np.pi) % (2 * np.pi) - np.pi))
            origin = start + (tip - start) * (0.62 if centre[2] < tip[2] else 1.0) - UP * 0.10 * np.linalg.norm(tip - start) * (0.93 if centre[2] < tip[2] else 0)
            t = np.linspace(0, 1, [4, 2][lod])
            line = origin + (centre - origin) * t[:, None] + UP * (0.10 * np.linalg.norm(centre - origin) * np.sin(np.pi * t))[:, None]
            mesh.tube(line, radius * 0.19 * (1 - 0.65 * t), [5, 3][lod], 0, (0, 1), t)

    # 內層深色葉面，填補葉叢間的透空
    sides, rings = [(8, 5), (7, 4), (6, 3)][lod]
    for centre, size in clumps:
        land.lobe(mesh, centre, size * [0.42, 0.46, 0.55][lod], sides, rings, 2, 1.3)
    leaves(mesh, plan, clumps, middle, lod, np.random.default_rng(plan["seed"] * 10 + lod))
    return mesh.build(name, materials)


SIZE = (0.95, 1.40, 2.0)
PLANS = [
    ("mahogany_a", "大葉桃花心木（樹種未確認），成株", {"height": 13.0, "spread": 9.0, "clear": 3.8, "trunk": 0.21, "clumps": 19, "limbs": 6, "limb": 1.0,
                                        "cards": (1900, 640, 210), "size": SIZE, "seed": 21}),
    ("mahogany_b", "大葉桃花心木（樹種未確認），中株，樹冠較窄", {"height": 10.5, "spread": 6.6, "clear": 3.3, "trunk": 0.16, "clumps": 15, "limbs": 5, "limb": 1.0,
                                             "cards": (1400, 480, 165), "size": SIZE, "seed": 22}),
    ("mahogany_c", "大葉桃花心木（樹種未確認），幼株", {"height": 6.5, "spread": 3.6, "clear": 2.2, "trunk": 0.075, "clumps": 9, "limbs": 4, "limb": 0.9,
                                        "cards": (600, 230, 95), "size": (0.80, 1.05, 1.4), "seed": 23}),
]


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    out = Path(args[0]).resolve() / VERSION
    if out.exists():
        raise SystemExit(f"{out} 已存在，版本不可變")
    work = Path(args[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    skin, relief = bark(work)
    materials = [base.material("M_MahoganyBark", skin, relief, 0.92),
                 base.material("M_MahoganyLeaf", shoots(work), None, 0.85, cutout=True),
                 base.material("M_MahoganyInner", land.surface(work, "mahogany_inner", (0.19, 0.33, 0.10), 11), None, 1.0)]
    out.mkdir(parents=True)
    assets = []
    for asset, label, plan in PLANS:
        lods = []
        for lod in range(3):
            obj = tree(f"{asset}_lod{lod}", plan, lod, materials)
            base.used_only(obj)
            path = out / f"{asset}_lod{lod}.glb"
            base.export(obj, path)
            obj.data.calc_loop_triangles()
            lods.append({"path": path.name, "triangles": len(obj.data.loop_triangles), "bytes": path.stat().st_size,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        assets.append({"asset": asset, "label": label, "lods": lods,
                       "collision": {"shape": "capsule", "radius_m": plan["trunk"], "height_m": plan["clear"]}})
        print("ASSET", asset, [(x["triangles"], x["bytes"] // 1024) for x in lods])
    data = {
        "version": VERSION, "license": "project-internal", "source": "專案自製，程式產生，未使用外部模型或照片",
        "species": {"name": "大葉桃花心木", "scientific": "Swietenia macrophylla", "confirmed": False,
                    "basis": "舞鶴段路樹的影像研判與鄰近路段資料，沒有官方樹種清冊"},
        "dimensions": "估計值，未經現場量測",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "地面中心", "assets": assets,
    }
    (out / "plants.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
