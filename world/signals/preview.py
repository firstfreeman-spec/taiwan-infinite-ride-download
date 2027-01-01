"""讀回交付的 GLB 並輸出預覽圖。用法見 README.md。道路只是示意。"""

import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

folder, out = (Path(a).resolve() for a in sys.argv[sys.argv.index("--") + 1 :][:2])
out.mkdir(parents=True, exist_ok=True)
manifest = json.loads((folder / "signals.json").read_text(encoding="utf-8"))
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE"
scene.eevee.taa_render_samples = 32
scene.render.resolution_x, scene.render.resolution_y = 1400, 900
scene.view_settings.view_transform = "AgX"
world = bpy.data.worlds.new("w")
scene.world = world
sky = world.node_tree.nodes.get("Background") or world.node_tree.nodes.new("ShaderNodeBackground")
output = world.node_tree.nodes.get("World Output") or world.node_tree.nodes.new("ShaderNodeOutputWorld")
world.node_tree.links.new(sky.outputs[0], output.inputs[0])
sky.inputs[0].default_value = (0.52, 0.62, 0.76, 1)
sky.inputs[1].default_value = 0.9
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 3.5
sun.rotation_euler = (math.radians(50), 0, math.radians(-35))
scene.collection.objects.link(sun)
camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(camera)
scene.camera = camera
GLOW = {"Red": (1, 0.03, 0.02, 1), "Green": (0.02, 1, 0.45, 1)}
# 路口內的相對位置，公尺，僅供預覽
SPOTS = {"signal_a": (9.5, -14), "signal_b": (-4.2, 4.9), "signal_c": (4.4, 30.6), "signal_d": (-17.2, -41.2)}


def flat(color):
    m = bpy.data.materials.new("flat")
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.95
    return m


def put(name, lod, x, y):
    """台 9 線方向亮綠燈，支線方向亮紅燈。"""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(folder / f"{name}_lod{lod}.glb"))
    obj = next(o for o in set(bpy.data.objects) - before if o.type == "MESH")
    obj.location = (x, y, 0)
    heads = next(a for a in manifest["assets"] if a["asset"] == name)["heads"]
    for head in heads:
        lit = "Green" if head["seen_by"].startswith("台 9 線") else "Red"
        for m in obj.data.materials:
            if m.name.startswith(f"M_Signal_{head['id']}_{lit}"):
                shader = m.node_tree.nodes["Principled BSDF"]
                shader.inputs["Emission Color"].default_value = GLOW[lit]
                shader.inputs["Emission Strength"].default_value = 1.2


def strip(points, width, z, color):
    """沿折線鋪一條平面。"""
    pts = [Vector((*p, z)) for p in points]
    verts, faces = [], []
    for i, p in enumerate(pts):
        d = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        n = Vector((-d.y, d.x, 0)) * width / 2
        verts += [p + n, p - n]
        if i:
            faces.append((2 * i - 2, 2 * i - 1, 2 * i + 1, 2 * i))
    mesh = bpy.data.meshes.new("strip")
    mesh.from_pydata(verts, [], faces)
    mesh.materials.append(flat(color))
    scene.collection.objects.link(bpy.data.objects.new("strip", mesh))


def shot(name, eye, target, lens):
    camera.location = eye
    camera.rotation_euler = (Vector(target) - Vector(eye)).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = lens
    scene.render.filepath = str(out / f"{name}.png")
    bpy.ops.render.render(write_still=True)


def clear():
    for o in list(scene.objects):
        if o not in (sun, camera):
            bpy.data.objects.remove(o)


GRASS, ROAD = (0.13, 0.17, 0.06), (0.09, 0.09, 0.095)
strip([(0, -300), (0, 300)], 600, -0.02, GRASS)
main = [(-9, -140), (-2, -45), (2.5, -7), (8, 10), (13, 30), (22, 55), (60, 150)]
strip(main, 13, 0.0, ROAD)
strip([(2, 26), (-42, 42), (-130, 74)], 7, -0.004, ROAD)
strip([(9, 0), (50, 1), (150, 5)], 7, -0.006, ROAD)
strip([(-4, -14), (-31, -52), (-60, -110)], 8, -0.008, ROAD)
strip(main, 0.3, 0.01, (0.7, 0.5, 0.05))
for name, spot in SPOTS.items():
    put(name, 0, *spot)
shot("northbound", (3.0, -42, 1.5), (5.5, 0, 4.0), 32)
shot("southbound", (13.5, 58, 1.5), (3, 0, 3.0), 32)
shot("side_east", (34, 1.5, 1.5), (-6, -4, 3.5), 26)
shot("side_southwest", (-27, -49, 1.5), (4, -8, 3.2), 32)
shot("top", (0, -5, 95), (0, -4.9, 0), 38)
clear()

strip([(0, -300), (0, 300)], 600, -0.02, GRASS)
for k, name in enumerate(SPOTS):
    put(name, 0, k * 9 - 13.5, 0)
shot("poles", (0, -24, 2.2), (0, 0, 3.6), 24)
clear()
strip([(0, -300), (0, 300)], 600, -0.02, GRASS)
for lod in range(3):
    put("signal_c", lod, lod * 8 - 9, 0)
shot("lods", (0, -20, 2.0), (0, 0, 3.8), 28)
print("PREVIEW DONE")
