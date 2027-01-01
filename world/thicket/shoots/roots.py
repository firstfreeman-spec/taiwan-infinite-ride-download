"""林投的支柱根：引擎的植物工具只能往上長，所以另外做模型掛在樹幹上。

用法：python roots.py <輸出資料夾>   （bpy 5.0）
原點在樹幹接地處，根伸進地下 0.25 m，材質 M_PandanusBark 沿用 0.1.0 的樹皮貼圖，不內嵌。
"""

import sys
from pathlib import Path

import bpy
import numpy as np

import shoots

FORMS = {"clump": (61, 16, (0.25, 0.55), (0.30, 0.85), (0.0, 0.0)), "open": (62, 16, (0.35, 0.80), (0.30, 0.80), (0.30, 0.05))}  # 亂數、根數、起點高、外張、樹幹在 0.75 m 高的偏移


def draw(form, light):
    seed, count, high, wide, lean = FORMS[form]
    rng, out = np.random.default_rng(seed), shoots.Part()
    for k in range(count):
        a, h, r = k * 2.4 + rng.uniform(-0.25, 0.25), rng.uniform(*high), rng.uniform(*wide)
        way, trunk = np.array((np.cos(a), np.sin(a), 0)), np.array((*lean, 0)) * h / 0.75
        thick = rng.uniform(0.017, 0.027)
        line = [trunk + way * 0.05 + (0, 0, h), trunk * 0.7 + way * r * 0.5 + (0, 0, h * 0.80), trunk * 0.3 + way * r * 0.85 + (0, 0, h * 0.35), way * r + (0, 0, 0), way * r * 1.05 + (0, 0, -0.25)]
        if light:
            line = line[:1] + line[1:4:2] + line[4:]
        out.tube(line, [thick * 0.8] + [thick] * (len(line) - 1), 4 if light else 7, 0)
    return out


def main():
    folder = Path(sys.argv[1]).resolve()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    skin = bpy.data.materials.new("M_PandanusBark")
    for form in FORMS:
        for light in (False, True):
            p, name = draw(form, light), f"pandanus_roots_{form}" + "_light" * light
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata(p.v, [], p.f)
            mesh.materials.append(skin)
            mesh.polygons.foreach_set("use_smooth", [True] * len(p.f))
            uv = mesh.uv_layers.new(name="UVMap")
            for loop in mesh.loops:
                uv.data[loop.index].uv = np.array(p.uv[loop.vertex_index]) * (5, 1.6)
            obj = bpy.data.objects.new(name, mesh)
            bpy.context.collection.objects.link(obj)
            bpy.ops.object.select_all(action="DESELECT")
            obj.select_set(True)
            bpy.ops.export_scene.gltf(filepath=str(folder / f"{name}.glb"), use_selection=True, export_format="GLB", export_yup=True, export_image_format="NONE")
            mesh.calc_loop_triangles()
            v = np.array(p.v)
            print(name, len(mesh.loop_triangles), "三角形", v.min(0).round(2), v.max(0).round(2))


if __name__ == "__main__":
    main()
