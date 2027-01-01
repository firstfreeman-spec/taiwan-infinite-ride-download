"""預覽：把區塊、擺放物件與遠山放在一起。

blender -b --factory-startup --python world/gis/preview_scene.py -- <候選清單 JSON> <地形 npz> <遠山資料夾> <輸出資料夾> <畫面名稱...>
npz 含 z（2001×1001，南到北）與 line（路線 xyz），原點為 tw121_286_2594 西南角。
"""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

release, tiles, backdrop, out, *names = sys.argv[sys.argv.index("--") + 1:]
release = Path(release)
data = np.load(tiles)
z, line = data["z"], data["line"]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
FOG = (0.50, 0.64, 0.80, 1)


def load(path):
    """匯入 GLB，回傳其網格物件並移出場景。"""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path))
    found = [o for o in bpy.data.objects if o not in before]
    parts = [(o.data, o.matrix_world.copy()) for o in found if o.type == "MESH"]
    for o in found:
        bpy.data.objects.remove(o)
    return parts


def put(parts, matrix):
    for mesh, own in parts:
        o = bpy.data.objects.new(mesh.name, mesh)
        o.matrix_world = matrix @ own
        scene.collection.objects.link(o)


def ground():
    step = 2
    g = z[::step, ::step]
    h, w = g.shape
    x, y = np.meshgrid(np.arange(w) * step, np.arange(h) * step)
    k = np.arange(h * w).reshape(h, w)
    mesh = bpy.data.meshes.new("ground")
    mesh.from_pydata(np.stack([x, y, g], -1).reshape(-1, 3).tolist(), [], np.stack([k[:-1, :-1], k[:-1, 1:], k[1:, 1:], k[1:, :-1]], -1).reshape(-1, 4).tolist())
    mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), bool))
    material = bpy.data.materials.new("ground")
    material.use_nodes = True
    shader = material.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (0.115, 0.155, 0.045, 1)
    shader.inputs["Roughness"].default_value = 1
    mesh.materials.append(material)
    scene.collection.objects.link(bpy.data.objects.new("ground", mesh))


def haze(material):
    tree = material.node_tree
    output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.inputs[0].links)
    surface = output.inputs[0].links[0].from_socket
    camera, power, fog, mix = (tree.nodes.new(f"ShaderNode{k}") for k in ("CameraData", "Math", "Emission", "MixShader"))
    power.operation, power.inputs[0].default_value = "POWER", math.exp(-1 / 22000)
    fog.inputs[0].default_value = FOG
    tree.links.new(camera.outputs["View Distance"], power.inputs[1])
    tree.links.new(power.outputs[0], mix.inputs[0])
    tree.links.new(fog.outputs[0], mix.inputs[1])
    tree.links.new(surface, mix.inputs[2])
    tree.links.new(mix.outputs[0], output.inputs[0])


t = np.gradient(line[:, :2], axis=0)
t /= np.linalg.norm(t, axis=1, keepdims=True)


def rider(index, turn=0.0, lift=1.5, focal=24, side=1.75):
    back = turn == 180
    way = math.atan2(*(t[index] * (-1 if back else 1))) + (0 if back else math.radians(turn))
    right = np.array([math.cos(way), -math.sin(way)]) * side
    at = Vector((*(line[index, :2] + right), line[index, 2] + lift))
    return at, at + Vector((math.sin(way), math.cos(way), 0.04)), focal


VIEWS = {
    "tea": rider(440), "junction": rider(1225), "junction_south": rider(1345, 180), "village": rider(1575), "areca": rider(800, 180),
    "border": rider(985), "start": rider(20), "north": rider(1880),
    "air_junction": ((330, 1180, 300), (140, 1340, 215), 28), "air_village": ((520, 1520, 300), (320, 1690, 215), 28),
    "air_tea": ((330, 300, 330), (120, 560, 215), 28), "top": ((250, 1000, 2600), None, 0),
}
eyes = [Vector(VIEWS[n][0]) for n in names]
ground()
library = {}
for item in json.loads(release.read_text("utf-8"))["manifests"]:
    folder = (release.parent / item["path"]).parent
    assets = {x["asset"]: x for x in json.loads((folder / "assets.json").read_text("utf-8"))["assets"]}
    for thing in json.loads((folder / "instances.json").read_text("utf-8")):
        e, n, h = np.subtract(thing["enh"], (286000, 2594000, 0))
        lods = assets[thing["asset"]]["lods"]
        near = min(math.dist((e, n), v[:2]) for v in eyes)
        lod = lods[min(len(lods) - 1, 0 if near < 40 else 1 if near < 110 else 2)]
        if lod not in library:
            library[lod] = load(folder / lod)
        key = library[lod] if thing["asset"] != "road.glb" else load(folder / lod)
        put(key, Matrix.Translation((e, n, h)) @ Matrix.Rotation(-math.radians(thing["yaw_deg"]), 4, "Z") @ Matrix.Scale(thing["scale"], 4))
for name in ("near", "far"):
    put(load(Path(backdrop) / f"wuhe_{name}.glb"), Matrix())
for material in bpy.data.materials:
    if material.node_tree:
        haze(material)

sun = bpy.data.lights.new("sun", "SUN")
sun.energy, sun.angle = 3.4, 0.01
lamp = bpy.data.objects.new("sun", sun)
lamp.rotation_euler = (math.radians(48), 0, math.radians(60))
scene.collection.objects.link(lamp)
world = bpy.data.worlds.new("sky")
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.50, 0.66, 0.88, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.8
scene.world = world
scene.render.engine = "BLENDER_EEVEE"
scene.eevee.taa_render_samples = 24
scene.view_settings.view_transform = "Standard"
lens = bpy.data.cameras.new("camera")
lens.clip_start, lens.clip_end = 0.2, 90000
camera = bpy.data.objects.new("camera", lens)
scene.collection.objects.link(camera)
scene.camera = camera
for name in names:
    at, to, focal = VIEWS[name]
    scene.render.resolution_x, scene.render.resolution_y = (700, 2000) if to is None else (1600, 900)
    camera.location = at
    if to is None:
        lens.type, lens.ortho_scale, camera.rotation_euler = "ORTHO", 2050, (0, 0, 0)
    else:
        lens.type, lens.lens = "PERSP", focal
        camera.rotation_euler = (Vector(to) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = f"{out}/{name}.png"
    bpy.ops.render.render(write_still=True)
print("DONE", *names)
