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


road.hide_render = True
for k, name in enumerate(("pomelo_a", "pomelo_a_fruit", "pomelo_b_fruit", "pomelo_c")):
    place(f"{name}_lod0", (-9.5, -2.2, 4.2, 8.4)[k], 0)
shot("trees", (-1.5, -19, 1.7), (-1.5, 0, 2.2), 28)
shot("fruit", (-3.2, -6.4, 1.7), (-2.2, 0, 1.9), 48)
shot("trunk", (4.2, -4.2, 0.7), (4.2, 0, 1.0), 35)
clear()
for k in range(9):
    place(f"{('pomelo_a_fruit', 'pomelo_b_fruit', 'pomelo_c')[k // 3]}_lod{k % 3}", (-20, -13, -6, 0, 5, 10, 14, 17, 20)[k], 0)
shot("lods", (0, -36, 2.0), (0, 0, 2.2), 26)
clear()
road.hide_render = False
for row in range(4):
    for k in range(13):
        name = ("pomelo_a_fruit", "pomelo_b_fruit", "pomelo_a_fruit")[(k * 5 + row) % 3]
        lod = 0 if k < 3 and row < 2 else 1 if k < 7 else 2
        place(f"{name}_lod{lod}", 8.5 + 7 * row, 3 + 7 * k, k * 2.1 + row, 0.92 + 0.05 * ((k * 3 + row) % 4))
shot("ride", (1.7, -7, 1.5), (4.2, 30, 2.0), 26)
print("PREVIEW DONE")