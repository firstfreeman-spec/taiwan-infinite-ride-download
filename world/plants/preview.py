"""讀回交付的 GLB 並輸出預覽圖。用法見 README.md。"""

import math
import random
import sys
from pathlib import Path

import bpy
from mathutils import Vector

folder, out, *only = sys.argv[sys.argv.index("--") + 1 :]
folder, out = Path(folder).resolve(), Path(out).resolve()
out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "BLENDER_EEVEE"
scene.eevee.taa_render_samples = 32
scene.render.resolution_x, scene.render.resolution_y = 1400, 900
scene.view_settings.view_transform = "AgX"
world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
background = world.node_tree.nodes.get("Background") or world.node_tree.nodes.new("ShaderNodeBackground")
background.inputs[0].default_value = (0.52, 0.62, 0.76, 1)
background.inputs[1].default_value = 0.8
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy, sun.data.angle = 4.2, 0.01
sun.rotation_euler = (math.radians(48), 0, math.radians(35))
scene.collection.objects.link(sun)
camera = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(camera)
scene.camera = camera
sources = {}


def flat(name, color):
    m = bpy.data.materials.new(name)
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.95
    return m


def put(name, x=0.0, y=0.0, yaw=0.0, scale=1.0):
    if name not in sources:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(folder / f"{name}.glb"))
        obj = next(o for o in set(bpy.data.objects) - before if o.type == "MESH")
        sources[name] = obj.data
        obj.data.use_fake_user = True
        for o in set(bpy.data.objects) - before:
            bpy.data.objects.remove(o)
    obj = bpy.data.objects.new(name, sources[name])
    obj.location, obj.rotation_euler, obj.scale = (x, y, 0), (0, 0, yaw), (scale,) * 3
    scene.collection.objects.link(obj)


def box(x, y, z, size, color):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(x, y, z))
    bpy.context.object.scale = size
    bpy.context.object.data.materials.append(flat("box", color))


def ground():
    bpy.ops.mesh.primitive_plane_add(size=400)
    bpy.context.object.data.materials.append(flat("ground", (0.10, 0.13, 0.045)))


def shot(name, eye, target, lens):
    if only and name not in only:
        return
    camera.location = eye
    camera.rotation_euler = (Vector(target) - Vector(eye)).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = lens
    scene.render.filepath = str(out / f"{name}.png")
    bpy.ops.render.render(write_still=True)


def clear():
    for o in list(scene.objects):
        if o not in (sun, camera):
            bpy.data.objects.remove(o)


ground()
for k, name in enumerate(("areca_a", "areca_b", "areca_c")):
    put(f"{name}_lod0", (k - 1) * 4.5)
box(2.2, -1, 0.85, (0.45, 0.25, 1.7), (0.6, 0.1, 0.05))  # 1.7 m 比例尺
shot("areca", (0, -23, 3.0), (0, 0, 7.0), 36)
shot("areca_crown", (-4.4, -6.4, 10.6), (-4.4, 0, 12.2), 38)
clear()

ground()
for x in range(-3, 4):
    for y in range(6):
        put("tea_row_lod0", x * 1.8, y * 2.0)
for x in range(-3, 4):
    put("tea_bush_lod0", x * 1.8, -1.0, x)
put("tea_bush_lod0", 0.9, -3.0)
box(2.3, -2.6, 0.85, (0.45, 0.25, 1.7), (0.6, 0.1, 0.05))
shot("tea", (-2.6, -6.4, 2.4), (0.2, 1.0, 0.5), 32)
shot("tea_close", (0.95, -0.2, 1.35), (0.1, 1.4, 0.72), 35)
clear()

ground()
for lod in range(3):
    put(f"areca_a_lod{lod}", (lod - 1) * 4.6)
    put(f"tea_row_lod{lod}", (lod - 1) * 4.6 + 1.6, -4, 0.6)
shot("lods", (0, -24, 3.5), (0, 0, 6.6), 36)
clear()

ground()
random.seed(3)
for x in range(-7, 8):
    for y in range(9):
        put("tea_row_lod0" if y < 4 else "tea_row_lod1", x * 1.8, y * 2.0)
for x in range(-7, 8):
    put("tea_bush_lod0", x * 1.8, -1.0, x)
for x in range(-12, 13):
    for y in range(7):
        name = random.choice(("areca_a", "areca_a", "areca_b", "areca_c"))
        put(f"{name}_lod{0 if y < 2 else 1 if y < 4 else 2}", x * 2.2 + random.uniform(-0.4, 0.4), 21 + y * 2.3, random.uniform(0, 6.28), random.uniform(0.9, 1.08))
shot("scene", (-1.5, -7, 2.0), (0.5, 12, 4.2), 27)
print("PREVIEW DONE")
