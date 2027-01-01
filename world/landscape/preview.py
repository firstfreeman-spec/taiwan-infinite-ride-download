"""讀回交付的 GLB 並輸出預覽圖。用法見 README.md。"""

import json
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
scene.render.resolution_x, scene.render.resolution_y = 1600, 800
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
bpy.ops.mesh.primitive_plane_add(size=400)
soil = bpy.data.materials.new("soil")
soil.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.10, 0.15, 0.05, 1)
bpy.context.object.data.materials.append(soil)
keep = {sun, camera, bpy.context.object}


def row(names, gap, eye, target, lens, title):
    """每種素材由左至右放 LOD0、LOD1、LOD2。"""
    for k, name in enumerate(names):
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(folder / name))
        for o in set(bpy.data.objects) - before:
            o.location.x = (k - (len(names) - 1) / 2) * gap
    camera.location = eye
    camera.rotation_euler = (Vector(target) - Vector(eye)).to_track_quat("-Z", "Y").to_euler()
    camera.data.lens = lens
    scene.render.filepath = str(out / f"{title}.png")
    bpy.ops.render.render(write_still=True)
    for o in list(scene.objects):
        if o not in keep:
            bpy.data.objects.remove(o)


paths = [[x["path"] for x in a["lods"]] for a in json.loads((folder / "plants.json").read_text(encoding="utf-8"))["assets"]]
row(paths[0] + paths[1], 1.6, (0, -7.5, 1.6), (0, 0, 0.6), 30, "grass")
row(paths[2] + paths[3], 3.4, (0, -16, 2.0), (0, 0, 1.2), 30, "shrubs")
row(paths[4] + paths[5], 9.5, (0, -46, 3.0), (0, 0, 5.8), 30, "trees")
print("PREVIEW DONE")
