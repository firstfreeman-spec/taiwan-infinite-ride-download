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
scene.render.engine = "CYCLES"  # 沒有顯示卡也能算圖
scene.cycles.samples = 24
scene.cycles.use_denoising = False
scene.cycles.max_bounces = 3
scene.cycles.transparent_max_bounces = 24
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


kinds = ("macaranga", "mulberry", "leucaena")
road.hide_render = True
for k, kind in enumerate(kinds):
    place(f"{kind}_a_lod0", (-10.5, -0.5, 8)[k], 0)
    place(f"{kind}_b_lod0", (-5.2, 4.3, 11.7)[k], 0)
shot("trees", (0, -25, 1.7), (0, 0, 3.9), 32)
for k, kind in enumerate(kinds):
    shot(f"leaves_{kind}", ((-10.5, -0.5, 8)[k], -8, 2.6), ((-10.5, -0.5, 8)[k], 0, 3.9), 50)
clear()
for k in range(9):
    place(f"{kinds[k // 3]}_a_lod{k % 3}", -32 + 8 * k, 0)
shot("lods", (0, -58, 3.0), (0, 0, 4), 32)
clear()
road.hide_render = False
for k in range(44):  # 路旁雜木林：三種混生，幼株靠路
    side = 1 if k % 2 else -1
    kind = kinds[(k * 7 + k // 3) % 3]
    near = k % 4 < 2
    place(f"{kind}_{'b' if near else 'a'}_lod{0 if k < 16 else 1 if k < 30 else 2}", side * (5.4 if near else 9.2) + 0.5 * math.sin(k * 3), 3 + 1.9 * k, k * 2.1, 0.88 + 0.08 * (k * 3 % 4))
shot("ride", (-1.7, -6, 1.5), (-0.6, 34, 3.0), 26)
print("PREVIEW DONE")
