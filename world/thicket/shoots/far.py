"""遠處用的葉簇：把 shoots.py 的整簇葉子拍成貼圖，貼在兩片直立交叉和一片平放的面上，每簇 6 個三角形。

用法：python far.py <貼圖資料夾> <輸出資料夾>   （bpy 5.0）
最後可加種類名稱，只做那幾種。
貼圖 2×2：上排是 a、b 兩簇的側面，下排是同兩簇的俯視。顏色只含葉色與葉片之間的遮蔽，沒有陽光。
"""

import sys
from pathlib import Path

import bpy
import numpy as np

import shoots

SIZE = 512  # 每格像素
WIDE = {"pandanus": 1.45, "phoenix": 1.85, "scaevola": 0.24}  # 每格半寬（公尺），沒列的是 0.40


def flat(kind, out):
    """葉色乘上遮蔽，直接發光，拍出來不帶光影。"""
    for m in bpy.data.materials:
        if not m.name.startswith("M_"):
            continue
        t, b = m.node_tree, m.node_tree.nodes["Principled BSDF"]
        glow, dark, mix = t.nodes.new("ShaderNodeEmission"), t.nodes.new("ShaderNodeAmbientOcclusion"), t.nodes.new("ShaderNodeMix")
        dark.inputs["Distance"].default_value = 0.12
        mix.data_type, mix.blend_type, mix.inputs[0].default_value = "RGBA", "MULTIPLY", 0.6
        color = b.inputs["Base Color"]
        if color.links:
            t.links.new(color.links[0].from_socket, mix.inputs[6])
        else:
            mix.inputs[6].default_value = color.default_value
        t.links.new(dark.outputs["Color"], mix.inputs[7])
        t.links.new(mix.outputs[2], glow.inputs["Color"])
        end = next(n for n in t.nodes if n.type == "OUTPUT_MATERIAL")
        if b.inputs["Alpha"].links:
            clear, cut = t.nodes.new("ShaderNodeBsdfTransparent"), t.nodes.new("ShaderNodeMixShader")
            t.links.new(b.inputs["Alpha"].links[0].from_socket, cut.inputs[0])
            t.links.new(clear.outputs[0], cut.inputs[1])
            t.links.new(glow.outputs[0], cut.inputs[2])
            t.links.new(cut.outputs[0], end.inputs["Surface"])
        else:
            t.links.new(glow.outputs[0], end.inputs["Surface"])


def shot(obj, place, turn, path):
    scene = bpy.context.scene
    for o in scene.objects:
        o.hide_render = o.type == "MESH" and o != obj
    camera = scene.camera
    camera.location, camera.rotation_euler = place, turn
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(str(path))
    out = np.array(image.pixels[:]).reshape(SIZE, SIZE, 4)
    bpy.data.images.remove(image)
    path.unlink()
    return out


def grown(tile):
    """透明處填上鄰近的葉色，縮小時邊緣才不會變黑。"""
    from numpy import roll
    rgb, seen = tile[..., :3].copy(), tile[..., 3] > 0.5
    mean = rgb[seen].mean(0)
    for _ in range(24):
        total, count = np.zeros_like(rgb), np.zeros(seen.shape)
        for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            total += roll(rgb * seen[..., None], (a, b), (0, 1))
            count += roll(seen, (a, b), (0, 1))
        new = ~seen & (count > 0)
        rgb[new] = total[new] / count[new][:, None]
        seen = seen | new
    rgb[~seen] = mean
    return np.dstack([rgb, tile[..., 3]])


def make(work, folder, kind):
    half = WIDE.get(kind, 0.40)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    made = {o.name: o for o in shoots.make(work, kind)}
    flat(kind, folder)
    scene = bpy.context.scene
    data = bpy.data.cameras.new("c")
    data.type, data.ortho_scale = "ORTHO", 2 * half
    scene.camera = bpy.data.objects.new("c", data)
    scene.collection.objects.link(scene.camera)
    scene.render.engine, scene.cycles.samples, scene.cycles.use_denoising = "CYCLES", 32, False
    scene.cycles.transparent_max_bounces = 64
    scene.render.resolution_x = scene.render.resolution_y = SIZE
    scene.render.film_transparent, scene.view_settings.view_transform = True, "Standard"
    scene.render.image_settings.color_mode = "RGBA"
    sheet, low = np.zeros((2 * SIZE, 2 * SIZE, 4)), {}
    for c, tag in enumerate("ab"):
        obj = made[f"{kind}_shoot_{tag}"]
        z = np.array([v.co.z for v in obj.data.vertices])
        low[tag] = (z.min() + z.max()) / 2 - half
        sheet[SIZE:, c * SIZE : (c + 1) * SIZE] = grown(shot(obj, (0, -6, low[tag] + half), (np.pi / 2, 0, 0), folder / "_side.png"))
        sheet[:SIZE, c * SIZE : (c + 1) * SIZE] = grown(shot(obj, (0, 0, 6), (0, 0, 0), folder / "_top.png"))
    image = bpy.data.images.new(f"{kind}_far", 2 * SIZE, 2 * SIZE, alpha=True)
    image.pixels = sheet.astype("f4").ravel()
    image.filepath_raw, image.file_format = str(folder / f"{kind}_far.png"), "PNG"
    image.save()
    skin = bpy.data.materials.new(f"M_{kind.capitalize()}Far")
    for c, tag in enumerate("ab"):
        part = shoots.Part()
        z0, mid = low[tag], low[tag] + half * 1.15
        for a in (0.4, 0.4 + np.pi / 2):
            x = np.array((np.cos(a), np.sin(a), 0)) * half
            quad = [-x + (0, 0, z0), x + (0, 0, z0), x + (0, 0, z0 + 2 * half), -x + (0, 0, z0 + 2 * half)]
            part.add(quad, [(c / 2, 0.5), (c / 2 + 0.5, 0.5), (c / 2 + 0.5, 1), (c / 2, 1)], [(0, 1, 2, 3)], 0)
        quad = [(-half, -half, mid), (half, -half, mid), (half, half, mid), (-half, half, mid)]
        part.add(quad, [(c / 2, 0), (c / 2 + 0.5, 0), (c / 2 + 0.5, 0.5), (c / 2, 0.5)], [(0, 1, 2, 3)], 0)
        name = f"{kind}_shoot_{tag}_far"
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(part.v, [], part.f)
        mesh.materials.append(skin)
        uv = mesh.uv_layers.new(name="UVMap")
        for loop in mesh.loops:
            uv.data[loop.index].uv = part.uv[loop.vertex_index]
        # 法線由簇心往外、偏上，三片面的明暗才連得起來
        v = np.array(part.v) - (0, 0, z0 + 0.5 * half)
        n = v / np.linalg.norm(v, axis=1)[:, None] + (0, 0, 0.8)
        mesh.normals_split_custom_set_from_vertices((n / np.linalg.norm(n, axis=1)[:, None]).tolist())
        obj = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(obj)
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.ops.export_scene.gltf(filepath=str(folder / f"{name}.glb"), use_selection=True, export_format="GLB", export_yup=True, export_image_format="NONE")
        print(name, 6, "三角形", "不透明比例 %.2f" % (sheet[SIZE:, c * SIZE : (c + 1) * SIZE, 3] > 0.4).mean())


if __name__ == "__main__":
    for kind in sys.argv[3:] or shoots.KINDS:
        make(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), kind)
