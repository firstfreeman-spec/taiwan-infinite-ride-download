"""讀回交付的 GLB 並輸出預覽圖。用法見 README.md。"""

import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

folder, out = (Path(a).resolve() for a in sys.argv[sys.argv.index("--") + 1 :][:2])
out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE"
scene.eevee.taa_render_samples = 32
scene.render.resolution_x, scene.render.resolution_y = 1600, 900
scene.view_settings.view_transform = "AgX"
world = bpy.data.worlds.new("w")
scene.world = world
sky = world.node_tree.nodes.get("Background") or world.node_tree.nodes.new("ShaderNodeBackground")
output = world.node_tree.nodes.get("World Output") or world.node_tree.nodes.new("ShaderNodeOutputWorld")
world.node_tree.links.new(sky.outputs[0], output.inputs[0])
sky.inputs[0].default_value = (0.5, 0.64, 0.82, 1)
sky.inputs[1].default_value = 0.9
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 4
sun.rotation_euler = (math.radians(50), 0, math.radians(150))
scene.collection.objects.link(sun)
camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(camera)
scene.camera = camera


def plane(name, size, z, colour):
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0, z))
    bpy.context.object.scale = (*size, 1)
    m = bpy.data.materials.new(name)
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*colour, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.95
    bpy.context.object.data.materials.append(m)
    return bpy.context.object


plane("soil", (600, 600), 0, (0.12, 0.16, 0.07))
road = plane("road", (600, 7), 0.02, (0.06, 0.06, 0.065))
road.location.y = 14
library = {}


def place(name, x, y, yaw=0.0):
    if name not in library:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(folder / f"{name}.glb"))
        found = next(o for o in set(bpy.data.objects) - before if o.type == "MESH")
        library[name] = found.data
        bpy.data.objects.remove(found)
    o = bpy.data.objects.new("item", library[name])
    o.location, o.rotation_euler.z = (x, y, 0), -math.radians(yaw)
    scene.collection.objects.link(o)


def shot(name, eye, target, lens):
    camera.location = eye
    camera.rotation_euler = (Vector(target) - Vector(eye)).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = lens
    scene.render.filepath = str(out / f"{name}.png")
    bpy.ops.render.render(write_still=True)


def clear():
    for o in [o for o in scene.objects if o.name.startswith("item")]:
        bpy.data.objects.remove(o)


names = ("townhouse_a", "townhouse_b", "metal_a", "metal_b")
road.hide_render = True
for name, x in zip(names, (14, 4, -8.5, -20)):
    place(f"{name}_lod0", x, 0)
shot("front", (1, 33, 4.5), (-2.5, 0, 4.2), 30)
shot("back", (-10, -34, 9), (-1, 0, 4), 32)
shot("detail_a", (19.5, 14.5, 1.7), (13.6, 4, 5.0), 26)
shot("detail_b", (-0.5, 15.5, 1.7), (4, 3, 4.6), 26)
clear()
for k in range(12):
    place(f"{names[k // 3]}_lod{k % 3}", (44, 37, 30, 21, 11.5, 2, -10, -22, -34, -44, -53, -62)[k] + 8, 0)
shot("lods", (0, 78, 9), (0, 0, 4), 30)
clear()
road.hide_render = False
row = [("townhouse_a", 38), ("townhouse_a", 33.5), ("townhouse_b", 25), ("metal_b", 14), ("townhouse_a", 4), ("townhouse_a", -0.5), ("townhouse_a", -5), ("metal_a", -19), ("townhouse_b", -34)]
for name, x in row:
    place(f"{name}_lod0", x, 1.5)
for name, x in (("metal_a", 20), ("townhouse_b", 4), ("townhouse_a", -12), ("metal_b", -24)):
    place(f"{name}_lod0", x, 29, 180)
shot("ride", (42, 12.3, 1.5), (0, 13.2, 2.8), 26)
print("PREVIEW DONE")
