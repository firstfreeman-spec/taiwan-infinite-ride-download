"""對向的汽車：把 Epic City Sample Vehicles 匯出的車款換成遊戲用的材質，減面後放進轉好的素材資料夾。

    python tools/Game/cars.py --blender <blender.exe> --work <暫存資料夾> <匯出的 glb 資料夾> <轉好的素材>

匯出資料夾裡每款車有 <編號>_body.glb、<編號>_glass.glb、<編號>_Front_R.glb 與 info.json（各檔的材質名稱與大小）。
模型只能用在 Unreal 做的作品，不放進儲存庫。輸出 car_<編號>、car_<編號>_wheel 各三級與 traffic_car_<編號>.json。
M_Paint_Car 的顏色由遊戲在執行時更換。車窗不透明，所以車內不輸出。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

CARS = ("01", "02", "05", "07")  # 廂型車、休旅車、運動休旅車、轎車
LOOKS = {  # 顏色（線性）與粗糙度
    "Paint_Car": ((0.6, 0.6, 0.6), 0.22), "Bike_Window": ((0.012, 0.014, 0.016), 0.06), "Bike_Lamp": ((0.20, 0.21, 0.22), 0.08),
    "Bike_Red": ((0.28, 0.008, 0.008), 0.15), "Bike_Amber": ((0.50, 0.17, 0.02), 0.15), "Bike_Chrome": ((0.42, 0.42, 0.43), 0.2), "Bike_Rim": ((0.27, 0.27, 0.28), 0.35),
    "Bike_Tyre": ((0.016, 0.016, 0.017), 0.85), "Bike_Trim": ((0.022, 0.022, 0.024), 0.5), "Bike_Under": ((0.010, 0.010, 0.010), 0.9), "Bike_Plate": ((0.75, 0.75, 0.75), 0.5),
}
SLOTS = {  # 原本的材質名稱換成哪一種外觀。空的不輸出
    "carPaint": "Paint_Car", "window": "Bike_Window", "windshield": "Bike_Window", "glass": "Bike_Lamp", "light": "Bike_Lamp", "mirror": "Bike_Chrome",
    "glass_red": "Bike_Red", "glass_red_inner": "Bike_Red", "glass_amber": "Bike_Amber", "glass_amber_inner": "Bike_Amber", "glass_inner": "", "interior": "", "engine": "",
    "metal_chrome": "Bike_Chrome", "metal_steel": "Bike_Trim", "caliper": "Bike_Trim", "rim": "Bike_Rim", "tire": "Bike_Tyre",
    "plastic_gloss": "Bike_Trim", "plastic_matte": "Bike_Trim", "rubber_smooth": "Bike_Trim", "undercar": "Bike_Under", "licensePlate": "Bike_Plate",
}
FACES = {"": (40000, 10000, 2600), "_wheel": (2400, 800, 240)}
SHARE = 0.06  # 每款出現的比重，機車是 1


def kind(car, info):
    """遊戲讀的車款資料，前、右、上（公分）。原點在前後輪的正中間。"""
    size = info[f"{car}_body.glb"]
    hubs = {x: [(a + b) / 2 for a, b in zip(info[f"{car}_{x}.glb"]["low"], info[f"{car}_{x}.glb"]["high"])] for x in ("Front_L", "Front_R", "Rear_L", "Rear_R")}
    front, rear = ((hubs[x + "_L"][0] + hubs[x + "_R"][0]) / 2 for x in ("Front", "Rear"))
    middle = (front + rear) / 2
    wheel = info[f"{car}_Front_R.glb"]
    radius = (wheel["high"][2] - wheel["low"][2]) / 2
    return {
        "mesh": f"car_{car}", "length_cm": round(size["high"][0] - size["low"][0]), "base_cm": round(front - rear, 1), "lean": False, "share": SHARE, "pace": [0.80, 0.98], "side_cm": [-15, 15],
        "wheels": [
            {"mesh": f"car_{car}_wheel", "at_cm": [round(at[0] - middle, 2), round(at[1], 2), round(radius, 2)], "radius_cm": round(radius, 2), "steer": name.startswith("Front"), "flip": name.endswith("L")}
            for name, at in hubs.items()
        ],
    }, middle


def run(blender: Path, work: Path, source: Path, ready: Path):
    work.mkdir(parents=True, exist_ok=True)
    info = json.loads((source / "info.json").read_text())
    unknown = {s.removeprefix("veh_") for x in info.values() for s in x["slots"].values()} - set(SLOTS)
    if unknown:
        sys.exit(f"沒有對應外觀的材質：{unknown}")
    env = os.environ | {"TIR_CARS": str(work.resolve()), "TIR_SOURCE": str(source.resolve())}
    subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", Path(__file__).resolve()], env=env, check=True, stdout=subprocess.DEVNULL)
    for car in CARS:
        (ready / f"traffic_car_{car}.json").write_text(json.dumps(kind(car, info)[0], ensure_ascii=False), encoding="utf-8")
        for part, sizes in FACES.items():
            for lod in range(len(sizes)):
                name = f"car_{car}{part}_lod{lod}.glb"
                glb = (work / name).read_bytes()
                head = json.loads(glb[20 : 20 + int.from_bytes(glb[12:16], "little")])
                parts = head["meshes"][0]["primitives"]
                if any(head["accessors"][p["indices"]]["componentType"] != 5123 for p in parts):
                    sys.exit(f"{name} 單一材質超過 65535 點，匯入程式讀不了")
                (ready / name).write_bytes(glb)
                print(name, sum(head["accessors"][p["indices"]]["count"] // 3 for p in parts), "面", len(parts), "種材質", len(glb) // 1024, "KB")


def make(work: Path, source: Path):
    """在 Blender 內執行：換材質、減面並輸出。"""
    import bpy
    from mathutils import Matrix

    info = json.loads((source / "info.json").read_text())
    for car in CARS:
        middle = kind(car, info)[1]
        hub = [(a + b) / 200 for a, b in zip(info[f"{car}_Front_R.glb"]["low"], info[f"{car}_Front_R.glb"]["high"])]
        ground = info[f"{car}_Front_R.glb"]["low"][2] / 100
        for part, files, centre in (("", ("body", "glass"), (middle / 100, 0, ground)), ("_wheel", ("Front_R",), hub)):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            looks, pieces = {}, []
            for name, ((r, g, b), rough) in LOOKS.items():
                m = looks[name] = bpy.data.materials.new("M_" + name)
                m.use_nodes = True
                node = next(x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
                node.inputs["Base Color"].default_value = r, g, b, 1
                node.inputs["Roughness"].default_value = rough
            for file in files:
                slots = {k: v.removeprefix("veh_") for k, v in info[f"{car}_{file}.glb"]["slots"].items()}
                here = set(slots.values())
                old = set(bpy.data.objects)
                bpy.ops.import_scene.gltf(filepath=str(source / f"{car}_{file}.glb"))
                for o in [x for x in bpy.data.objects if x not in old]:
                    if o.type != "MESH":
                        continue
                    o.data.transform(o.matrix_world)
                    o.parent, o.matrix_world = None, Matrix()
                    for i, m in enumerate(o.data.materials):
                        slot = slots[m.name.split(".")[0]]
                        doubled = slot.endswith("_inner") and slot.removesuffix("_inner") in here  # 外層燈罩已經有了
                        o.data.materials[i] = None if doubled or not SLOTS[slot] else looks[SLOTS[slot]]
                    if not part:  # 後半部的透明燈罩裡面是紅燈
                        o.data.materials.append(looks["Bike_Red"])
                        for p in o.data.polygons:
                            if o.data.materials[p.material_index] == looks["Bike_Lamp"] and p.center.x < centre[0]:
                                p.material_index = len(o.data.materials) - 1
                    bpy.ops.object.select_all(action="DESELECT")
                    o.select_set(True)
                    bpy.context.view_layer.objects.active = o
                    if len(o.data.materials) > 1:
                        before = set(bpy.data.objects)
                        bpy.ops.object.mode_set(mode="EDIT")
                        bpy.ops.mesh.separate(type="MATERIAL")
                        bpy.ops.object.mode_set(mode="OBJECT")
                        pieces += [x for x in bpy.data.objects if x not in before]
                    pieces.append(o)
            pieces = [o for o in pieces if len(o.data.polygons) and o.data.materials[o.data.polygons[0].material_index]]
            # 引擎的前、右、上在這裡是 +X、−Y、+Z，轉成 +X 右、+Y 前、+Z 上
            turn = Matrix(((0, -1, 0, 0), (1, 0, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1))) @ Matrix.Translation((-centre[0], centre[1], -centre[2]))
            for o in pieces:
                o.data.transform(turn)
            total = sum(len(o.data.polygons) for o in pieces)
            for lod, want in enumerate(FACES[part]):
                bpy.ops.object.select_all(action="DESELECT")
                made = []
                for o in pieces:
                    new = o.copy()
                    new.data = o.data.copy()
                    bpy.context.scene.collection.objects.link(new)
                    new.select_set(True)
                    bpy.context.view_layer.objects.active = new
                    if want < total:
                        new.modifiers.new("less", "DECIMATE").ratio = max(want / total, min(1, 16 / len(o.data.polygons)))
                        bpy.ops.object.modifier_apply(modifier="less")
                    made.append(new)
                if len(made) > 1:
                    bpy.ops.object.join()
                o = bpy.context.view_layer.objects.active
                bpy.ops.object.material_slot_remove_unused()
                bpy.ops.export_scene.gltf(filepath=str(work / f"car_{car}{part}_lod{lod}.glb"), export_format="GLB", use_selection=True, export_animations=False, export_apply=True, export_texcoords=False)
                bpy.data.objects.remove(o)


if __name__ == "__main__":
    if "TIR_CARS" in os.environ:
        make(Path(os.environ["TIR_CARS"]), Path(os.environ["TIR_SOURCE"]))
    else:
        import argparse

        parser = argparse.ArgumentParser()
        for name in ("--blender", "--work"):
            parser.add_argument(name, type=Path, required=True)
        parser.add_argument("source", type=Path)
        parser.add_argument("ready", type=Path)
        x = parser.parse_args()
        run(x.blender, x.work, x.source, x.ready)
