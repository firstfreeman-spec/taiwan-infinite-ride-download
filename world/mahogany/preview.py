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
sun.rotation_euler = (math.radians(48), 0, math.radians(-40))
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


plane("soil", (600, 600), 0, (0.10, 0.15, 0.05))
road = plane("road", (7, 600), 0.02, (0.06, 0.06, 0.065))
library = {}


def place(name, x, y, yaw=0.0, scale=1.0):
    if name not in library:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(folder / f"{name}.glb"))
        found = next(o for o in set(bpy.data.objects) - before if o.type == "MESH")
        library[name] = found.data
        bpy.data.objects.remove(found)
    o = bpy.data.objects.new("item", library[name])
    o.location, o.rotation_euler.z, o.scale = (x, y, 0), yaw, (scale,) * 3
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


trees = ("mahogany_a", "mahogany_b", "mahogany_c")
road.hide_render = True
for k, name in enumerate(trees):
    place(f"{name}_lod0", (-9.5, 1.5, 9.0)[k], 0)
shot("trees", (0, -31, 1.7), (0, 0, 6.0), 32)
shot("bark", (-9.5, -4.2, 1.6), (-9.5, 0, 2.2), 35)
shot("leaves", (-9.5, -11.5, 6.5), (-9.5, 0, 8.4), 60)
clear()
for k in range(9):
    place(f"{trees[k // 3]}_lod{k % 3}", (-34, -25, -16, -7, 0.5, 8, 15, 19.5, 24)[k] + 3, 0)
shot("lods", (0, -58, 3.0), (0, 0, 5.5), 32)
clear()
road.hide_render = False
for k in range(14):
    for side in (1, -1):
        name = trees[(k * 5 + (side > 0) * 2) % 7 % 2]
        lod = 0 if k < 4 else 1 if k < 9 else 2
        place(f"{name}_lod{lod}", side * 5.6, 4 + 9 * k + side, k * 2.1 + side, 0.92 + 0.05 * ((k * 3 + side) % 4))
shot("ride", (-1.7, -6, 1.5), (-0.6, 34, 3.4), 26)
print("PREVIEW DONE")
