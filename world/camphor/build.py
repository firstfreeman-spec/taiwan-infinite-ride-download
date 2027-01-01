"""產生樟樹 GLB。用法見 README.md。

樹木骨架、葉叢排列、貼圖與匯出工具取自 world/mahogany、world/landscape 與 world/plants。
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
land, base, textures = mahogany.land, mahogany.base, mahogany.textures

VERSION = "0.1.0"


# ---- 貼圖 ----

def shoots(folder):
    """2×2 枝端葉叢：小型卵形單葉互生，夾少量黃綠新葉與轉紅老葉。一格約代表 0.9 m。"""
    rng = np.random.default_rng(61)
    out = np.zeros((1024, 1024, 4))
    for index in range(4):
        tile = np.zeros((512, 512, 4))
        tile[..., :3] = (0.17, 0.28, 0.08)
        twigs = [((0.5, 0.0), np.pi / 2, 0.86)]
        for k in range(8):
            side = 1 if k % 2 else -1
            at = 0.10 + 0.62 * k / 7
            twigs.append(((0.5, 0.86 * at), np.pi / 2 + side * rng.uniform(0.60, 1.0), rng.uniform(0.36, 0.47) * (1.1 - 0.45 * at)))
        for root, angle, length in twigs:
            textures._stroke(tile, root, angle, length, 0.010, (0.30, 0.34, 0.16), veins=0, power=0.2)
        for number in rng.permutation(len(twigs)):  # 前後交疊
            root, angle, length = twigs[number]
            count = int(round(length * 30))
            shade = rng.uniform(0.84, 1.14)
            for k in range(count):
                at = 0.16 + 0.84 * k / max(count - 1, 1)
                side = 1 if k % 2 else -1
                spot = np.array(root) + length * at * np.array([np.cos(angle), np.sin(angle)])
                lean = angle + side * np.radians(66 - 46 * at) + rng.uniform(-0.3, 0.3)
                tint = np.array((0.23, 0.37, 0.10)) * shade * rng.uniform(0.85, 1.15)
                draw = rng.random()
                if at > 0.8 and draw < 0.35:
                    tint = np.array((0.42, 0.50, 0.15))
                elif draw > 0.9965:
                    tint = np.array((0.44, 0.23, 0.09))
                size = rng.uniform(0.092, 0.122)
                spot = spot + 0.022 * np.array([np.cos(lean), np.sin(lean)])  # 葉柄
                textures._stroke(tile, spot, lean, size, size * 0.50, tint, veins=3, power=0.72)
        edge = np.minimum.reduce(np.meshgrid(*[np.minimum(np.arange(512), 511 - np.arange(512))] * 2))
        edge[:12, 236:276] = 9  # 枝條由下緣進入
        tile[..., 3] *= edge > 3
        row, col = divmod(index, 2)
        out[row * 512 : row * 512 + 512, col * 512 : col * 512 + 512] = tile
    return textures.save(folder, "camphor_shoot", out)


def bark(folder):
    """灰褐色樹皮，縱向深溝交錯成長條稜脊。可無縫拼接。"""
    n = 1024
    v, u = np.meshgrid(np.arange(n) / n, np.arange(n) / n, indexing="ij")
    # 縱向拉長的雜訊：先以低縱向頻率產生，溝紋沿樹幹走
    rng = np.random.default_rng(62)
    fy, fx = np.fft.fftfreq(n, 1 / n)[:, None], np.fft.fftfreq(n, 1 / n)[None]
    band = np.exp(-(((np.hypot(fx, fy * 5) - 30) / 11) ** 2))
    ridge = np.fft.ifft2(np.fft.fft2(rng.standard_normal((n, n))) * band).real
    ridge = ridge / ridge.std()
    fine, broad = textures.noise((n, n), 0.7, 63), textures.noise((n, n), 1.5, 64)
    crack = 1 - textures.smooth(0.0, 0.55, np.abs(ridge) + 0.10 * fine + 0.12 * broad)  # 零交越處成交錯溝紋，深淺不一
    colour = np.array((0.42, 0.37, 0.30)) * (1 + 0.13 * fine + 0.12 * broad)[..., None]
    colour = textures.mix(colour, (0.21, 0.175, 0.14), 0.78 * crack)
    height = 2.2 * (1 - crack) + 0.35 * fine
    return textures.save(folder, "camphor_bark", colour), textures.save(folder, "camphor_bark_n", textures.normal_map(height, 0.6), color=False)


SIZE = (0.95, 1.40, 2.0)
PLANS = [
    ("camphor_a", "樟樹，大株", {"height": 10.0, "spread": 7.3, "clear": 2.6, "trunk": 0.19, "clumps": 24, "limbs": 6, "limb": 1.1,
                              "cards": (1950, 680, 230), "size": SIZE, "seed": 71}),
    ("camphor_b", "樟樹，中株", {"height": 8.0, "spread": 5.6, "clear": 2.2, "trunk": 0.13, "clumps": 19, "limbs": 5, "limb": 1.1,
                              "cards": (1450, 520, 180), "size": (0.90, 1.30, 1.8), "seed": 72}),
    ("camphor_c", "樟樹，幼株", {"height": 5.0, "spread": 3.0, "clear": 1.7, "trunk": 0.07, "clumps": 11, "limbs": 4, "limb": 1.0,
                              "cards": (620, 240, 100), "size": (0.75, 1.0, 1.3), "seed": 73}),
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
    materials = [base.material("M_CamphorBark", skin, relief, 0.92), base.material("M_CamphorLeaf", shoots(work), None, 0.85, cutout=True),
                 base.material("M_CamphorInner", land.surface(work, "camphor_inner", (0.22, 0.35, 0.10), 65), None, 1.0)]
    out.mkdir(parents=True)
    assets = []
    for asset, label, plan in PLANS:
        lods = []
        for lod in range(3):
            obj = mahogany.tree(f"{asset}_lod{lod}", plan, lod, materials)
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
        "species": {"name": "樟樹", "scientific": "Cinnamomum camphora",
                    "basis": "QA-015 報告引用公路局路樹清冊，舞鶴段樟樹多為 7–10 m，未經獨立檢驗"},
        "dimensions": "高度參考路樹清冊，其餘為估計值，未經現場量測",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "地面中心", "assets": assets,
    }
    (out / "plants.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
