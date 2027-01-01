"""預覽：把遠山與舞鶴兩格放在一起，由路線上往四周看。

blender -b --factory-startup --python world/backdrop/preview.py -- <0.1.0 資料夾> <區塊 npz> <輸出資料夾> <畫面名稱...>
npz 含 z（2001×1001，南到北）、line（路線 xyz）與 width，原點與遠山相同。
"""

import math
import sys

import bpy
import numpy as np
from mathutils import Vector

folder, tiles, out, *names = sys.argv[sys.argv.index("--") + 1:]
data = np.load(tiles)
z, line, width = data["z"], data["line"], float(data["width"])
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
for name in ("near", "far"):
    bpy.ops.import_scene.gltf(filepath=f"{folder}/wuhe_{name}.glb")


def haze(material):
    """距離霧，只供預覽。"""
    tree = material.node_tree
    output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
    surface = output.inputs[0].links[0].from_socket
    camera, power, fog, mix = (tree.nodes.new(f"ShaderNode{k}") for k in ("CameraData", "Math", "Emission", "MixShader"))
    power.operation, power.inputs[0].default_value = "POWER", math.exp(-1 / 22000)
    fog.inputs[0].default_value = (0.50, 0.64, 0.80, 1)
    tree.links.new(camera.outputs["View Distance"], power.inputs[1])
    tree.links.new(power.outputs[0], mix.inputs[0])
    tree.links.new(fog.outputs[0], mix.inputs[1])
    tree.links.new(surface, mix.inputs[2])
    tree.links.new(mix.outputs[0], output.inputs[0])


def mesh(name, points, quads, colour):
    m = bpy.data.meshes.new(name)
    m.from_pydata(points.tolist(), [], quads.tolist())
    m.polygons.foreach_set("use_smooth", np.ones(len(quads), bool))
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    shader = material.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*colour, 1)
    shader.inputs["Roughness"].default_value = 1
    m.materials.append(material)
    scene.collection.objects.link(bpy.data.objects.new(name, m))


part = 2  # 預覽用 2 m 網格
g = z[::part, ::part]
h, w = g.shape
x, y = np.meshgrid(np.arange(w) * part, np.arange(h) * part)
k = np.arange(h * w).reshape(h, w)
mesh("ground", np.stack([x, y, g], -1).reshape(-1, 3), np.stack([k[:-1, :-1], k[:-1, 1:], k[1:, 1:], k[1:, :-1]], -1).reshape(-1, 4), (0.13, 0.19, 0.047))
t = np.gradient(line[:, :2], axis=0)
t /= np.linalg.norm(t, axis=1, keepdims=True)
side = np.column_stack([t[:, 1], -t[:, 0]])


def strip(name, a, b, lift, colour):
    rows = [np.column_stack([line[:, :2] + side * u, line[:, 2] + lift]) for u in (a, b)]
    i, n = np.arange(len(line) - 1), len(line)
    mesh(name, np.vstack(rows), np.stack([i, i + n, i + n + 1, i + 1], -1), colour)


strip("road", -width / 2, width / 2, 0.06, (0.06, 0.06, 0.065))
for u in (-width / 2 + 0.25, width / 2 - 0.25):
    strip(f"line{u}", u - 0.075, u + 0.075, 0.08, (0.8, 0.8, 0.8))
for material in bpy.data.materials:
    if material.node_tree:
        haze(material)

sun = bpy.data.lights.new("sun", "SUN")
sun.energy, sun.angle = 3.2, 0.01
lamp = bpy.data.objects.new("sun", sun)
lamp.rotation_euler = (math.radians(50), 0, math.radians(60))
scene.collection.objects.link(lamp)
world = bpy.data.worlds.new("sky")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.50, 0.66, 0.88, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.75
scene.world = world
scene.render.engine = "BLENDER_EEVEE"
scene.view_settings.view_transform = "Standard"
scene.render.resolution_x, scene.render.resolution_y = 1600, 900
lens = bpy.data.cameras.new("camera")
lens.clip_start, lens.clip_end = 0.3, 90000
camera = bpy.data.objects.new("camera", lens)
scene.collection.objects.link(camera)
scene.camera = camera


def rider(index, turn, focal=24):
    """騎士視角，turn 為相對前進方向順時針角度。"""
    way = math.atan2(*(t[index] * (-1 if turn == 180 else 1))) + math.radians(0 if turn == 180 else turn)
    at = Vector((*line[index, :2], line[index, 2] + 1.5))
    return at, at + Vector((math.sin(way), math.cos(way), 0.06)), focal


VIEWS = {
    "north": rider(1000, 0), "south": rider(1000, 180), "west": rider(1300, -80), "east": rider(1000, 80),
    "leave_north": rider(2085, 0), "leave_south": rider(60, 180),
    "aerial": ((4200, -3600, 1900), (300, 1300, 150), 28), "join": ((1500, -500, 330), (500, 300, 190), 28),
}
for name in names:
    at, to, lens.lens = VIEWS[name]
    camera.location = at
    camera.rotation_euler = (Vector(to) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = f"{out}/{name}.png"
    bpy.ops.render.render(write_still=True)
print("DONE", *names)
