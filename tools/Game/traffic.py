"""對向機車：把負責人提供的整車模型上色，配上引擎人體做成的騎士，放進轉好的素材資料夾。

    python tools/Game/traffic.py --blender <blender.exe> --body <body.fbx> --hero <hero.fbx> --work <暫存資料夾> <lod.fbx> <轉好的素材>

body.fbx 由 arms.py 從引擎匯出（<暫存資料夾>/body.fbx），hero.fbx 是主角，由 hero.py 製作。這些模型都不放進儲存庫。
輸出 scooter（車身）、scooter_front 與 scooter_rear（車輪，原點在輪軸）、rider（騎士），各三級。
另外輸出 rider_fall.fbx：主角加上骨架與坐姿，車禍時由引擎的布娃娃物理接手（見 TirCrash.cpp）。
M_Paint_* 與 M_Cloth_* 的顏色由遊戲在執行時更換。座標為右、上、前（公尺），輪胎著地處高度為 0。
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

# 零件上的一點，用來找出整塊零件。沒有列出的都是黑色
SEEDS = {
    "Paint_Body": [(0.002, 0.817, 0.631), (-0.002, 0.558, 0.673), (0.112, 0.562, -0.370), (-0.035, 0.990, 0.428), (-0.002, 1.151, 0.415), (0.376, 1.265, 0.320), (-0.358, 1.300, 0.316)],
    "Glow_Head": [(-0.012, 1.068, 0.476)],
    "Glow_Tail": [(-0.004, 0.754, -0.823)],
    "Bike_Lens": [(-0.156, 0.721, 0.642)],
    "Bike_Trim": [(-0.055, 0.802, -0.761)],
}
WHEELS = {"scooter_front": (0.2125, 0.730), "scooter_rear": (0.2125, -0.604)}  # 輪軸的高度與前後位置
TYRE, RIM = 0.216, 0.150
KIND = {  # 遊戲讀的車款資料，前、右、上（公分）
    "mesh": "scooter", "rider": "rider", "length_cm": 190, "base_cm": 133.4, "lean": True, "share": 1.0, "pace": [0.85, 1.12], "side_cm": [-20, 55],
    "wheels": [{"mesh": name, "at_cm": [round(ahead * 100, 2), 0, round(up * 100, 2)], "radius_cm": 21} for name, (up, ahead) in WHEELS.items()],
}
LOOKS = {  # 顏色（線性）與粗糙度
    "Bike_Black": ((0.018, 0.018, 0.020), 0.55), "Bike_Rubber": ((0.016, 0.016, 0.017), 0.85), "Bike_Steel": ((0.30, 0.30, 0.31), 0.38), "Bike_Engine": ((0.075, 0.075, 0.080), 0.50),
    "Bike_Trim": ((0.20, 0.20, 0.21), 0.35), "Bike_Lens": ((0.55, 0.28, 0.08), 0.15), "Paint_Body": ((0.75, 0.75, 0.75), 0.22), "Bike_Plate": ((0.75, 0.75, 0.75), 0.5),
    "Glow_Head": ((1.0, 0.93, 0.80), 0.1), "Glow_Tail": ((0.75, 0.02, 0.01), 0.1),
    "Cloth_Jacket": ((0.10, 0.13, 0.20), 0.9), "Cloth_Trousers": ((0.035, 0.040, 0.055), 0.9), "Rider_Shoes": ((0.03, 0.03, 0.03), 0.7), "Rider_Hands": ((0.42, 0.235, 0.15), 0.55),
    "Paint_Helmet": ((0.7, 0.7, 0.7), 0.2), "Rider_Visor": ((0.012, 0.013, 0.016), 0.08),
}
FACES = {"scooter": (60000, 15000, 3500), "scooter_front": (6000, 1800, 500), "scooter_rear": (6000, 1800, 500), "rider": (20000, 6000, 1600)}
SIZE = 1.08  # 引擎的人體約 158 公分高
HERO = 172 / 158  # 主角比引擎的人體高多少。hero.fbx 已經是真實大小
HIP = 0.0, 0.905, -0.10  # 坐在椅墊前段
HERO_HIP = 0.0, 0.905, -0.13  # 主角的肚子要離龍頭遠一點，坐後面一些
LEAN = 13  # 上身前傾幾度
GRIP = 0.325, 1.040, 0.275
ANKLE = 0.125, 0.455, 0.20
# 摔倒用的骨架，只留會彎的關節。手指、扭轉與修正用的骨頭併入最近的上一節
FALL = {"pelvis": None, "spine_02": "pelvis", "spine_04": "spine_02", "neck_01": "spine_04", "head": "neck_01"} | {
    a + side: b if b in ("pelvis", "spine_04") else b + side
    for side in ("_l", "_r")
    for a, b in (("upperarm", "spine_04"), ("lowerarm", "upperarm"), ("hand", "lowerarm"), ("thigh", "pelvis"), ("calf", "thigh"), ("foot", "calf"))
}
FALL_FACES = 24000  # 慢動作近看，用比來車細的模型


def label(v, f):
    """每個面的外觀名稱。"""
    from scipy.spatial import cKDTree

    import scooter

    part, area, n = scooter.split(v, f, bend=12, least=4e-4)
    c = v[f].mean(axis=1)
    x, y, z = np.abs(c[:, 0]), c[:, 1], c[:, 2]
    look = np.full(len(f), "Bike_Black", dtype="<U16")
    count, mass = part.max() + 1, np.maximum(np.bincount(part, area), 1e-12)
    middle = np.stack([np.bincount(part, area * c[:, k], minlength=count) / mass for k in range(3)], axis=1)[part]
    look[(middle[:, 1] < 0.50) & (middle[:, 2] < 0.02) & (middle[:, 2] > -0.80) & (y < 0.60)] = "Bike_Engine"
    for name, seeds in SEEDS.items():
        for seed in seeds:
            look[part == part[np.argmin(np.linalg.norm(c - seed, axis=1))]] = name
    # 模型左右對稱，但分塊不一定。有一邊認出來，另一邊照抄
    near, other = cKDTree(c).query(c * [-1, 1, 1], workers=4)
    for name, far, same in (("Bike_Lens", 0.02, 0.3), ("Paint_Body", 0.008, 0.9)):
        look[(look == "Bike_Black") & (look[other] == name) & (near < far) & ((n * n[other] * [-1, 1, 1]).sum(axis=1) > same)] = name
    look[(y > 1.0) & (x > 0.235) & (y < 1.09) & (z < 0.31)] = "Bike_Rubber"
    look[(x > 0.31) & (y > 1.2) & (n[:, 2] < -0.85)] = "Bike_Steel"  # 後照鏡的鏡面
    plate = (x < 0.113) & (y > 0.30) & (y < 0.54) & (z < -0.80) & (n[:, 2] < -0.75)
    look[plate] = "Bike_Plate"
    own = np.full(len(f), "scooter", dtype="<U16")
    for name, (up, ahead) in WHEELS.items():
        r = np.hypot(y - up, z - ahead)
        wheel = (r < TYRE) & (x < 0.056)
        own[wheel] = name
        look[wheel] = np.where(r[wheel] > RIM, "Bike_Rubber", "Bike_Steel")
    return look, own


def run(blender: Path, work: Path, body: Path, hero: Path, model: Path, ready: Path):
    work.mkdir(parents=True, exist_ok=True)
    env = os.environ | {"TIR_TRAFFIC": str(work.resolve()), "TIR_MODEL": str(model.resolve()), "TIR_BODY": str(body.resolve())}
    call = [blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", Path(__file__).resolve()]
    if not (work / "whole.npz").exists():
        subprocess.run(call, env=env | {"TIR_STEP": "read"}, check=True, stdout=subprocess.DEVNULL)
    data = np.load(work / "whole.npz")
    look, own = label(data["v"], data["f"])
    np.savez(work / "look.npz", look=look, own=own)
    subprocess.run(call, env=env | {"TIR_STEP": "make"}, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(call, env=env | {"TIR_STEP": "fall", "TIR_BODY": str(hero.resolve())}, check=True, stdout=subprocess.DEVNULL)
    (ready / "rider_fall.fbx").write_bytes((work / "rider_fall.fbx").read_bytes())
    (ready / "traffic_scooter.json").write_text(json.dumps(KIND, ensure_ascii=False), encoding="utf-8")
    for name, sizes in FACES.items():
        for lod in range(len(sizes)):
            glb = (work / f"{name}_lod{lod}.glb").read_bytes()
            head = json.loads(glb[20 : 20 + int.from_bytes(glb[12:16], "little")])
            if any(head["accessors"][p["indices"]]["componentType"] != 5123 for p in head["meshes"][0]["primitives"]):
                sys.exit(f"{name} 單一材質超過 65535 點，匯入程式讀不了")
            (ready / f"{name}_lod{lod}.glb").write_bytes(glb)
            print(name, lod, sum(head["accessors"][p["indices"]]["count"] // 3 for p in head["meshes"][0]["primitives"]), "面", len(glb) // 1024, "KB")


def read(work: Path, model: str):
    """在 Blender 內執行：取出 50 萬面的那一級。"""
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=model)
    o = next(x for x in bpy.data.objects if x.type == "MESH" and x.name.endswith("LOD2"))
    mesh = o.data
    mesh.transform(o.matrix_world)
    mesh.calc_loop_triangles()
    v, f = np.empty(len(mesh.vertices) * 3, "f4"), np.empty(len(mesh.loop_triangles) * 3, "i4")
    mesh.vertices.foreach_get("co", v)
    mesh.loop_triangles.foreach_get("vertices", f)
    v, back = np.unique(np.round(v.reshape(-1, 3), 6), axis=0, return_inverse=True)
    f = back.reshape(-1)[f].reshape(-1, 3)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    np.savez(work / "whole.npz", v=np.stack([-v[:, 0], v[:, 2], -v[:, 1]], axis=1).astype(float), f=f[:, ::-1])  # 左右手座標不同，翻面


def make(work: Path, body: str, fall=False):
    """在 Blender 內執行：減面、擺騎士姿勢並輸出。fall 為製作摔倒用、有骨架的主角。"""
    import bpy
    from mathutils import Matrix, Quaternion, Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    materials = {}

    def material(name):
        if name not in materials:
            (r, g, b), rough = LOOKS[name]
            m = materials[name] = bpy.data.materials.new("M_" + name)
            m.use_nodes = True
            node = next(x for x in m.node_tree.nodes if x.type == "BSDF_PRINCIPLED")
            node.inputs["Base Color"].default_value = r, g, b, 1
            node.inputs["Roughness"].default_value = rough
            m.diffuse_color = r, g, b, 1
        return materials[name]

    def place(p):
        """右、上、前轉成人體面向的 Blender 座標。"""
        return Vector((-p[0], -p[2], p[1]))

    def piece(v, f, name):
        used, f = np.unique(f, return_inverse=True)
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(v[used].tolist(), [], f.reshape(-1, 3).tolist())
        mesh.materials.append(material(name))
        o = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(o)
        return o

    def only(*items):
        bpy.ops.object.select_all(action="DESELECT")
        for o in items:
            o.select_set(True)
        bpy.context.view_layer.objects.active = items[0]

    def export(name, pieces, centre=(0, 0, 0)):
        """各材質分開減面，交界才不會跑掉。"""
        total = sum(len(o.data.polygons) for o in pieces)
        for lod, want in enumerate(FACES[name]):
            made = []
            for o in pieces:
                new = o.copy()
                new.data = o.data.copy()
                scene.collection.objects.link(new)
                only(new)
                ratio = min(1, want / total)
                if ratio < 1:
                    new.modifiers.new("less", "DECIMATE").ratio = max(ratio, min(1, 24 / len(o.data.polygons)))
                    bpy.ops.object.modifier_apply(modifier="less")
                bpy.ops.object.shade_smooth_by_angle(angle=math.radians(38))
                made.append(new)
            only(*made)
            if len(made) > 1:
                bpy.ops.object.join()
            o = bpy.context.view_layer.objects.active
            o.data.transform(Matrix.Rotation(math.pi, 4, "Z") @ Matrix.Translation(-place(centre)))  # 轉成 +X 右、+Y 上、−Z 前
            bpy.ops.export_scene.gltf(filepath=str(work / f"{name}_lod{lod}.glb"), export_format="GLB", use_selection=True, export_animations=False, export_skins=False, export_apply=True)
            bpy.data.objects.remove(o)

    whole, tags = np.load(work / "whole.npz"), np.load(work / "look.npz")
    v = np.stack([-whole["v"][:, 0], -whole["v"][:, 2], whole["v"][:, 1]], axis=1)
    f, look, own = whole["f"][:, ::-1], tags["look"], tags["own"]
    for name in () if fall else ("scooter", *WHEELS):
        pieces = [piece(v, f[(own == name) & (look == k)], str(k)) for k in np.unique(look[own == name])]
        export(name, pieces, (0, *WHEELS[name]) if name in WHEELS else (0, 0, 0))
        for o in pieces:
            bpy.data.objects.remove(o)

    # 騎士
    bpy.ops.import_scene.fbx(filepath=body)
    rig = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    skin = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    rig.animation_data_clear()
    rest = np.array([skin.matrix_world @ p.co for p in skin.data.vertices])  # 擺姿勢前的位置，用來分衣褲
    bone = {b.name: np.array(rig.matrix_world @ b.head_local) for b in rig.data.bones}
    if fall:  # 分衣褲的高度是照引擎原本的人體量的
        rest, bone = rest / HERO, {name: at / HERO for name, at in bone.items()}
    rig.matrix_world = Matrix.Scale(1 if fall else SIZE, 4) @ rig.matrix_world
    world = rig.matrix_world.copy()
    update = bpy.context.view_layer.update

    def head(name):
        return world @ rig.pose.bones[name].head

    def spin(name, turn, shift=None):
        update()
        b = rig.pose.bones[name]
        at = world @ b.head
        b.matrix = world.inverted() @ (Matrix.Translation(at + (shift or Vector())) @ turn.to_matrix().to_4x4() @ Matrix.Translation(-at)) @ world @ b.matrix
        update()

    def aim(name, child, to):
        spin(name, (head(child) - head(name)).rotation_difference(to - head(name)))

    def bend(a, b, c, to, side):
        """兩段骨頭彎向 side，讓末端到達 to。"""
        start, first, second = head(a), (head(b) - head(a)).length, (head(c) - head(b)).length
        line = to - start
        far = min(line.length, (first + second) * 0.995)
        along = line.normalized()
        out = (side - along * side.dot(along)).normalized()
        k = (first**2 + far**2 - second**2) / (2 * far)
        aim(a, b, start + along * k + out * math.sqrt(max(first**2 - k**2, 0)))
        aim(b, c, start + along * far)

    right = place((1, 0, 0))
    update()
    spin("pelvis", Quaternion(right, math.radians(-6)), place(HERO_HIP if fall else HIP) - (head("thigh_l") + head("thigh_r")) / 2)
    ahead = place((0, 0, 1))
    trial = head("neck_01").copy()
    spin("spine_02", Quaternion(right, math.radians(LEAN)))
    if (head("neck_01") - trial).dot(ahead) < 0:  # 轉錯邊就反過來
        spin("spine_02", Quaternion(right, math.radians(-2 * LEAN)))
    for side, s in (("_r", 1), ("_l", -1)):
        bend("thigh" + side, "calf" + side, "foot" + side, place((s * ANKLE[0], *ANKLE[1:])), place((s * 0.35, 1, 0.6)))
        aim("foot" + side, "ball" + side, head("foot" + side) + place((s * 0.03, -0.07, 0.13)))
        out = place((s, 0, 0))
        wrist = place((s * GRIP[0], GRIP[1] + 0.045, GRIP[2] - 0.070))
        bend("upperarm" + side, "lowerarm" + side, "hand" + side, wrist, place((s * 0.75, -1, -0.2)))
        across, along = head("index_01" + side) - head("pinky_01" + side), head("middle_01" + side) - head("hand" + side)

        def axes(a, b):
            a = a.normalized()
            b = (b - a * b.dot(a)).normalized()
            return Matrix((a, b, a.cross(b))).transposed()

        spin("hand" + side, (axes(place((-s * 0.12, -0.02, 1)), -out) @ axes(along, across).transposed()).to_quaternion())
        for finger in ("index", "middle", "ring", "pinky"):
            for joint, turn in ((1, 48), (2, 70), (3, 45)):
                spin(f"{finger}_0{joint}{side}", Quaternion(-out * s, math.radians(turn)))
        aim("thumb_01" + side, "thumb_02" + side, head("thumb_01" + side) + place((-s * 0.5, -0.6, 0.6)))
        aim("thumb_02" + side, "thumb_03" + side, head("thumb_02" + side) + place((s * 0.3, -0.7, 0.6)))
    if fall:
        # 記下坐姿，再站回原本的姿勢做衣服，關節才彎得動。手指保持彎曲
        sit = {name: world @ rig.pose.bones[name].matrix for name in FALL}
        for b in rig.pose.bones:
            if b.name.split("_")[0] not in ("index", "middle", "ring", "pinky", "thumb"):
                b.matrix_basis = Matrix()
        update()
    top, chest = head("neck_02").copy(), head("head").copy()

    posed = bpy.data.meshes.new_from_object(skin.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    posed.transform(skin.matrix_world)
    posed.calc_loop_triangles()
    p = np.array([q.co for q in posed.vertices])
    f = np.array([t.vertices for t in posed.loop_triangles])
    # 依擺姿勢前的位置分成外套、長褲、鞋與手。兩件重疊一段，彎腰時不會露縫
    x, z = np.abs(rest[:, 0]), rest[:, 2]
    arm = np.array([bone["lowerarm_l"], bone["hand_l"]])
    reach = ((np.stack([x, rest[:, 1], z], axis=1) - arm[0]) @ (arm[1] - arm[0])) / ((arm[1] - arm[0]) ** 2).sum()
    limb = (x > 0.17) & (reach > -1.5) & (z < 1.30) & (x > 0.17 + np.clip(1.05 - z, 0, 1) * 0.4)
    if fall:  # 肚子和手臂靠得近，改看皮膚跟著哪根骨頭動
        arms = {g.index for g in skin.vertex_groups if (b := rig.data.bones.get(g.name)) and any(q.name.startswith("upperarm_") for q in (b, *b.parent_recursive))}
        limb = np.array([sum(w.weight for w in q.groups if w.group in arms) > 0.5 for q in skin.data.vertices])
    hand = limb & (reach > 0.93)
    waist = {"Cloth_Jacket": ~hand & ((z > 0.885) | limb), "Cloth_Trousers": ~limb & (z < 0.95) & (z > 0.075), "Rider_Shoes": ~limb & (z < (0.17 if fall else 0.115)), "Rider_Hands": limb & (reach > (0.75 if fall else 0.86))}
    loose = {"Cloth_Jacket": 0.020, "Cloth_Trousers": 0.013, "Rider_Shoes": 0.013, "Rider_Hands": 0}
    pieces = []

    def weigh(o, used):
        """照人體原本的權重綁到留下來的骨頭。"""
        groups = {name: o.vertex_groups.new(name=name) for name in FALL}
        owner = {}
        for g in skin.vertex_groups:
            b = rig.data.bones.get(g.name)
            while b and b.name not in FALL:
                b = b.parent
            owner[g.index] = b.name if b else "pelvis"
        for k, at in enumerate(used):
            for w in skin.data.vertices[int(at)].groups:
                if w.weight > 0.001:
                    groups[owner[w.group]].add([k], w.weight, "ADD")

    for name, has in waist.items():
        o = piece(p, f[has[f].all(axis=1)], name)
        if fall:
            weigh(o, np.unique(f[has[f].all(axis=1)]))
        if loose[name]:
            only(o)
            # 慢動作近看，主角的衣服要寬鬆一點，鞋子看不出腳趾
            for kind, values in (("SMOOTH", {"factor": 0.5, "iterations": (14 if name.startswith("Cloth") else 26) * ((2 if name.startswith("Cloth") else 5) if fall else 1)}), ("DISPLACE", {"strength": loose[name] * (1.2 if fall else 1), "mid_level": 0})):
                m = o.modifiers.new(kind, kind)
                for key, value in values.items():
                    setattr(m, key, value)
                bpy.ops.object.modifier_apply(modifier=kind)
            if name.startswith("Cloth"):
                # 布料的皺褶
                texture = bpy.data.textures.new(name, "CLOUDS")
                texture.noise_scale, texture.noise_depth = 0.055, 1
                m = o.modifiers.new("folds", "DISPLACE")
                m.texture, m.texture_coords, m.strength, m.mid_level = texture, "GLOBAL", 0.020, 0.5
                bpy.ops.object.modifier_apply(modifier="folds")
        pieces.append(o)

    # 全罩式安全帽：以頭的中心捏一顆蛋形，前方是深色鏡片
    up = (chest - top).normalized().lerp(place((0, 1, 0)), 0.7).normalized()
    centre = chest + up * 0.060 + ahead * 0.012
    fore = (ahead - up * ahead.dot(up)).normalized()
    rows, around = 36, 64
    points, faces, look = [], [], []
    for i in range(rows + 1):
        a = math.pi * i / rows * 0.86  # 底部留洞給脖子
        for j in range(around):
            b = 2 * math.pi * j / around
            side, forth, high = math.sin(a) * math.sin(b), math.sin(a) * math.cos(b), math.cos(a)
            chin = max(0.0, forth) * max(0.0, -high)
            q = right * (side * 0.128 * (1 - 0.12 * max(0.0, -high))) + fore * (forth * (0.148 + 0.10 * chin)) + up * (high * 0.150)
            glass = -0.26 < high < 0.40 and abs(b if b < math.pi else b - 2 * math.pi) < 1.28
            points.append(centre + q * (0.975 if glass else 1))
            if i and j < around:
                k, n = (i - 1) * around, (j + 1) % around
                faces += [(k + j, k + around + j, k + around + n), (k + j, k + around + n, k + n)]
                mid_h, mid_b = math.cos(math.pi * (i - 0.5) / rows * 0.86), 2 * math.pi * (j + 0.5) / around
                look += [-0.26 < mid_h < 0.40 and abs(mid_b if mid_b < math.pi else mid_b - 2 * math.pi) < 1.28] * 2
    points, faces, look = np.array(points), np.array(faces), np.array(look)
    a, b, c = (points[faces[:, k]] for k in range(3))
    if ((np.cross(b - a, c - a) * ((a + b + c) / 3 - np.array(centre))).sum(axis=1) > 0).mean() < 0.5:
        faces = faces[:, ::-1]
    # 立領：由外套的領口往上收到安全帽裡
    coat = pieces[0].data
    used = np.zeros(len(coat.edges), int)
    for poly in coat.polygons:
        for key in poly.loop_indices:
            used[coat.loops[key].edge_index] += 1
    edge = np.array([list(coat.edges[k].vertices) for k in np.flatnonzero(used == 1)])
    rim = np.array([coat.vertices[k].co for k in np.unique(edge)])
    axis, at = np.array(up), np.array(top)
    rim = rim[(rim - at) @ axis > -0.17]
    d = rim - at
    turn = np.arctan2(d @ np.array(fore), d @ np.array(right))
    order = np.argsort(turn)
    steps = np.linspace(-math.pi, math.pi, 48, endpoint=False)
    ring = np.stack([np.interp(steps, turn[order], rim[order][:, k], period=2 * math.pi) for k in range(3)], axis=1)
    circle = np.array(centre) - axis * 0.10 + np.outer(np.cos(steps), np.array(right)) * 0.066 + np.outer(np.sin(steps), np.array(fore)) * 0.072
    rings = [ring - axis * 0.012]
    for t in (0.0, 0.3, 0.6, 0.85, 1.0):
        rings.append(ring * (1 - t) + circle * t - axis * 0.045 * math.sin(math.pi * t))
    n = len(steps)
    tube = [x for i in range(len(rings) - 1) for j in range(n) for x in ((i * n + j, i * n + (j + 1) % n, (i + 1) * n + (j + 1) % n), (i * n + j, (i + 1) * n + (j + 1) % n, (i + 1) * n + j))]
    pieces.append(piece(np.concatenate(rings), np.array(tube), "Cloth_Jacket"))
    pieces += [piece(points, faces[~look], "Paint_Helmet"), piece(points, faces[look], "Rider_Visor")]
    if fall:
        for o in pieces[-2:]:
            o.vertex_groups.new(name="head").add(range(len(o.data.vertices)), 1, "ADD")
        # 領子下緣跟著身體，上緣跟著脖子
        chest_part, neck_part = (pieces[-3].vertex_groups.new(name=name) for name in ("spine_04", "neck_01"))
        for k in range(len(pieces[-3].data.vertices)):
            t = (k // n) / (len(rings) - 1)
            chest_part.add([k], 1 - t, "ADD")
            neck_part.add([k], t, "ADD")
        return skeleton(work, pieces, {name: world @ rig.data.bones[name].matrix_local for name in FALL}, sit, only)
    export("rider", pieces)
    bpy.ops.wm.save_as_mainfile(filepath=str(work / "rider.blend"))


def skeleton(work: Path, pieces, stand, sit, only):
    """在 Blender 內執行：把衣服與安全帽綁上精簡的骨架，坐姿存成一段靜止的動作。單位改為公分，引擎才不必縮放。"""
    import bpy
    from mathutils import Matrix

    scene = bpy.context.scene
    scene.unit_settings.scale_length = 0.01
    total = sum(len(o.data.polygons) for o in pieces)
    for o in pieces:
        only(o)
        if total > FALL_FACES:
            o.modifiers.new("less", "DECIMATE").ratio = max(FALL_FACES / total, min(1, 200 / len(o.data.polygons)))
            bpy.ops.object.modifier_apply(modifier="less")
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(38))
        o.data.transform(Matrix.Scale(100, 4))
    only(*pieces)
    bpy.ops.object.join()
    mesh = bpy.context.view_layer.objects.active
    mesh.name = "rider_fall"

    def clean(m):
        """只留位置與方向，去掉縮放。"""
        at, turn, _ = m.decompose()
        return Matrix.Translation(at * 100) @ turn.to_matrix().to_4x4()

    rig = bpy.data.objects.new("rig", bpy.data.armatures.new("rig"))
    scene.collection.objects.link(rig)
    only(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    for name, parent in FALL.items():
        b = rig.data.edit_bones.new(name)
        b.head, b.tail = (0, 0, 0), (0, 10, 0)
        b.matrix = clean(stand[name])
        b.parent = rig.data.edit_bones[parent] if parent else None
    bpy.ops.object.mode_set(mode="OBJECT")
    mesh.parent = rig
    mesh.modifiers.new("rig", "ARMATURE").object = rig
    scene.frame_start, scene.frame_end = 1, 2
    for frame in (1, 2):
        scene.frame_set(frame)
        for name in FALL:  # 上一節先擺好，下一節才會在對的位置
            b = rig.pose.bones[name]
            b.rotation_mode = "QUATERNION"
            b.matrix = clean(sit[name])
            bpy.context.view_layer.update()
            b.keyframe_insert("location", frame=frame)
            b.keyframe_insert("rotation_quaternion", frame=frame)
    bpy.ops.wm.save_as_mainfile(filepath=str(work / "rider_fall.blend"))
    only(rig, mesh)
    bpy.ops.export_scene.fbx(filepath=str(work / "rider_fall.fbx"), use_selection=True, object_types={"ARMATURE", "MESH"}, add_leaf_bones=False, bake_anim=True, bake_anim_use_all_actions=False, bake_anim_use_nla_strips=False, bake_anim_simplify_factor=0, mesh_smooth_type="FACE", use_armature_deform_only=False)


if __name__ == "__main__":
    if "TIR_TRAFFIC" in os.environ:
        at = Path(os.environ["TIR_TRAFFIC"])
        read(at, os.environ["TIR_MODEL"]) if os.environ["TIR_STEP"] == "read" else make(at, os.environ["TIR_BODY"], os.environ["TIR_STEP"] == "fall")
    else:
        import argparse

        parser = argparse.ArgumentParser()
        for name in ("--blender", "--body", "--hero", "--work"):
            parser.add_argument(name, type=Path, required=True)
        parser.add_argument("model", type=Path)
        parser.add_argument("ready", type=Path)
        x = parser.parse_args()
        run(x.blender, x.work, x.body, x.hero, x.model, x.ready)
