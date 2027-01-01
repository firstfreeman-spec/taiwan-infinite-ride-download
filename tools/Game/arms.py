"""騎士的雙手與外套袖子，輸出 bike_arms.glb 放進轉好的素材資料夾。

手取自主角的身體 hero.fbx，由 hero.py 用引擎附的 MetaHuman 人體製作（Epic 的授權素材，模型不放進儲存庫），
在 Blender 擺成握把姿勢；袖子的皺摺由 Blender 的布料模擬產生。

    python tools/Game/arms.py --engine <UE_5.9> --blender <blender.exe> --hero <hero.fbx> --work <暫存資料夾> <轉好的素材>

同一支程式依執行環境分三段：一般 Python 負責安排，Unreal 匯出人體，Blender 製作。
"""

import json
import math
import os
import subprocess
import sys
from pathlib import Path

HAND = "/MetaHumanCharacter/Body/IdentityTemplate/SKM_Body"
DETAIL = "/MetaHumanCharacter/Textures/Shared/1K/T_Chr0000_Body_Underwear_N"
SIZE = 1  # hero.fbx 已經是真實大小
PLUMP = 0.0016  # 手再往外長厚多少公尺，手指才不會太細
GRIP = 0.0178  # 握把半徑與軸線兩端，與 bike.py 的 handle 相同。素材資料夾有 bike.json 時改用裡面的
GRIPS = (0.275, -0.246, 0.650), (0.42, -0.256, 0.600)
EYE = 0, -0.070, 0.1326  # 攝影機位置，與 bike.py 的 EYE 相同
ALONG, AHEAD, THUMB = 0.044, 0.006, 0.006  # 中指根沿握把離內端多遠、指根比握把軸線前面多少、拇指尖沿握把的位置
PRESS = 0.0024  # 皮膚壓在握把上陷下多少公尺
TRIES = 700
RISE, INWARD, ELBOW = 11, 24, 50  # 手背往前抬高幾度、手掌朝內斜幾度、前臂從外側斜進來幾度。照實拍影片，手腕是平的
SKIN = 0.33, 0.165, 0.100  # 曬過的膚色（線性），照實拍影片
SLEEVE = 0.024, 0.024, 0.026


def run(engine: Path, blender: Path, hero: Path, work: Path, ready: Path):
    (work / "project" / "Content").mkdir(parents=True, exist_ok=True)
    plugins = [{"Name": name, "Enabled": True} for name in ("MetaHumanCharacter", "PythonScriptPlugin")]
    project = work / "project" / "Hands.uproject"
    project.write_text(json.dumps({"FileVersion": 3, "EngineAssociation": "5.9", "Plugins": plugins}))
    env = os.environ | {"TIR_ARMS": str(work.resolve())}
    if (ready / "bike.json").exists():
        (work / "bike.json").write_bytes((ready / "bike.json").read_bytes())
    (work / "hero.fbx").write_bytes(hero.read_bytes())
    here = Path(__file__).resolve().as_posix()
    editor = engine / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
    subprocess.run([editor, project.resolve(), "-run=pythonscript", f"-script={here}", "-unattended", "-nosplash", "-nullrhi"], env=env, stdout=subprocess.DEVNULL)
    for name in ("body.fbx", "detail.png"):
        if not (work / name).exists():
            sys.exit(f"引擎沒有匯出 {name}")
    subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", here], env=env, check=True, stdout=subprocess.DEVNULL)
    data = (work / "bike_arms.glb").read_bytes()
    head = json.loads(data[20 : 20 + int.from_bytes(data[12:16], "little")])
    if any(head["accessors"][p["indices"]]["componentType"] != 5123 for p in head["meshes"][0]["primitives"]):
        sys.exit("單一材質超過 65535 點，匯入程式讀不了")
    (ready / "bike_arms.glb").write_bytes(data)
    print("完成", ready / "bike_arms.glb")


def pull(work: Path):
    """在 Unreal 內執行：匯出人體與皮膚細紋。"""
    import unreal

    options = unreal.FbxExportOption()
    options.level_of_detail = options.collision = False
    for path, file, exporter in ((HAND, "body.fbx", unreal.SkeletalMeshExporterFBX), (DETAIL, "detail.png", unreal.TextureExporterPNG)):
        task = unreal.AssetExportTask()
        task.object, task.filename, task.exporter = unreal.load_asset(path), str(work / file), exporter()
        task.automated, task.prompt, task.replace_identical = True, False, True
        if file.endswith("fbx"):
            task.options = options
        unreal.Exporter.run_asset_export_task(task)


def make(work: Path):
    """在 Blender 內執行：擺姿勢、烤皮膚貼圖、模擬袖子並輸出。"""
    import bmesh
    import bpy
    import numpy as np
    from mathutils import Matrix, Quaternion, Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(work / "hero.fbx"))
    scene = bpy.context.scene
    rig = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    body = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    rig.animation_data_clear()
    for deform in body.modifiers:
        if deform.type == "ARMATURE":
            deform.use_deform_preserve_volume = True  # 彎九十度時關節才不會塌掉
    loose = np.array([rig.matrix_world.inverted() @ body.matrix_world @ v.co for v in body.data.vertices])
    owner = np.array([body.vertex_groups[max(v.groups, key=lambda g: g.weight).group].name if v.groups else "" for v in body.data.vertices])
    flesh = {}  # 骨頭名稱：附在上面的皮膚，以骨頭自己的座標表示
    for side in ("_r", "_l"):
        for part in ("hand", "palm", *(f"{f}_0{j}" for f in ("thumb", "index", "middle", "ring", "pinky") for j in (1, 2, 3))):
            mine = np.array([n.endswith(side) and (n.startswith(part + "_") if part[-1].isdigit() else ("metacarpal" in n or "_palm" in n or n == "hand" + side) and part == "palm") for n in owner])
            bone = rig.data.bones["hand" + side if part in ("hand", "palm") else part + side]
            back = np.array(bone.matrix_local.inverted())
            flesh[part + side] = loose[mine] @ back[:3, :3].T + back[:3, 3]
    rig.matrix_world = Matrix.Scale(SIZE, 4) @ rig.matrix_world
    world = rig.matrix_world.copy()
    update = bpy.context.view_layer.update

    def place(p):
        """bike.py 的右、上、前轉成人體面向的 Blender 座標。"""
        return Vector((-p[0], -p[2], p[1]))

    def head(name):
        return world @ rig.pose.bones[name].head

    def spin(name, turn):
        """以骨頭起點為中心，在世界座標轉動。"""
        update()
        bone = rig.pose.bones[name]
        at = world @ bone.head
        bone.matrix = world.inverted() @ (Matrix.Translation(at) @ turn.to_matrix().to_4x4() @ Matrix.Translation(-at)) @ world @ bone.matrix
        update()

    def aim(name, child, to):
        spin(name, (head(child) - head(name)).rotation_difference(to - head(name)))

    def axes(a, b):
        a = a.normalized()
        b = (b - a * b.dot(a)).normalized()
        return Matrix((a, b, a.cross(b))).transposed()

    ahead, up = place((0, 0, 1)), place((0, 1, 0))
    (inner_x, *inner_at), (outer_x, *outer_at) = GRIPS
    for side, s in (("_r", 1), ("_l", -1)):
        inner = place((s * inner_x, *inner_at))
        out = (place((s * outer_x, *outer_at)) - inner).normalized()

        def square(v):
            return (v - out * v.dot(out)).normalized()

        def skin_of(part):
            """目前姿勢下，一段手指的皮膚在世界座標的位置。"""
            at = np.array(world @ rig.pose.bones["hand" + side if part == "palm" else part + side].matrix)
            return flesh[part + side] @ at[:3, :3].T + at[:3, 3]

        axis, root = np.array(out), np.array(inner)

        def clear(p):
            """各點離握把表面多遠，負的是陷進去。"""
            d = p - root
            along = d @ axis
            far = np.linalg.norm(d - np.outer(along, axis), axis=1) - GRIP
            return far

        def toward(rise, inward):
            rise, inward = math.radians(rise), math.radians(inward)
            return ((square(ahead) * math.cos(inward) - out * math.sin(inward)) * math.cos(rise) + square(up) * math.sin(rise)).normalized()

        reach = toward(RISE, INWARD)
        across, along = head("index_01" + side) - head("pinky_01" + side), head("middle_01" + side) - head("hand" + side)
        turn = axes(reach, -out) @ axes(along, across).transposed()
        palm = across.cross(along)
        hollow = head("middle_01_bulge" + side) - (head("middle_01" + side) + head("middle_02" + side)) / 2
        palm = (turn @ palm * (1 if palm.dot(hollow) > 0 else -1)).normalized()
        knuckle = turn @ ((head("middle_01" + side) + head("ring_01" + side)) / 2 - head("hand" + side))
        wrist = inner + out * ALONG - palm * (GRIP + 0.020) + reach * AHEAD - knuckle
        # 前臂與手背同一個斜度，手腕才會平；由手腕倒推手肘，再推肩膀
        upper = (head("lowerarm" + side) - head("upperarm" + side)).length
        lower = (head("hand" + side) - head("lowerarm" + side)).length
        elbow = wrist - toward(RISE, ELBOW) * lower
        shoulder = elbow + (place((s * 0.24, EYE[1] - 0.05, EYE[2] - 0.30)) - elbow).normalized() * upper
        arm = rig.pose.bones["upperarm" + side]
        arm.matrix = world.inverted() @ Matrix.Translation(shoulder - head("upperarm" + side)) @ world @ arm.matrix
        update()
        aim("upperarm" + side, "lowerarm" + side, elbow)
        aim("lowerarm" + side, "hand" + side, wrist)
        across, along = head("index_01" + side) - head("pinky_01" + side), head("middle_01" + side) - head("hand" + side)
        spin("hand" + side, (axes(reach, -out) @ axes(along, across).transposed()).to_quaternion())
        # 手掌剛好貼住握把，連同整隻手臂一起平移
        for _ in range(4):
            shift = PRESS + float(clear(skin_of("palm")).min())
            arm.matrix = world.inverted() @ Matrix.Translation(palm * shift) @ world @ arm.matrix
            update()
        # 每個指節彎到皮膚剛好貼住握把
        for finger in ("index", "middle", "ring", "pinky"):
            for joint, least, most in ((1, 25, 88), (2, 35, 108), (3, 15, 72)):
                name = f"{finger}_0{joint}{side}"
                rest = rig.pose.bones[name].matrix.copy()
                best = least
                for degree in range(least, most + 1, 2):
                    rig.pose.bones[name].matrix = rest
                    spin(name, Quaternion(-out * s, math.radians(degree)))
                    near = np.sort(clear(skin_of(f"{finger}_0{joint}")))[2]
                    if near < -PRESS:
                        break
                    best = degree
                rig.pose.bones[name].matrix = rest
                spin(name, Quaternion(-out * s, math.radians(best)))
                spin(f"{finger}_0{joint}_half{side}", Quaternion(-out * s, -math.radians(best) / 2))
                print("指節", name, best)
        # 拇指從手掌下緣繞過握把下方，三節都彎，指尖靠在食指與中指旁
        names = [f"thumb_0{j}{side}" for j in (1, 2, 3)]
        start = [rig.pose.bones[n].matrix.copy() for n in names]
        low = square(-up)
        fingers = [(head(f"{f}_0{j}{side}"), head(f"{f}_0{j + 1}{side}") if j < 3 else head(f"{f}_03_bulge{side}")) for f in ("index", "middle") for j in (2, 3)]

        def thumb(turns):
            swing, lift, roll, second, third = turns
            for n, m in zip(names, start):
                rig.pose.bones[n].matrix = m
                update()
            line = (head(names[1]) - head(names[0])).normalized()
            spin(names[0], Quaternion(out, math.radians(swing)) @ Quaternion(line.cross(out).normalized(), math.radians(lift)) @ Quaternion(line, math.radians(roll)))
            for n, child, degree in ((names[1], names[2], second), (names[2], "thumb_03_bulge" + side, third)):
                line = (head(child) - head(n)).normalized()
                inward = head("thumb_02_bulge" + side) - (head(names[1]) + head(names[2])) / 2  # 指腹那一側
                spin(n, Quaternion(line.cross((inward - line * inward.dot(line)).normalized()).normalized(), math.radians(degree)))

        def cost(turns):
            thumb(turns)
            tip = head("thumb_03_bulge" + side)
            hit = 0.0
            for part, want in (("thumb_01", 0.0), ("thumb_02", 0.0), ("thumb_03", 0.0)):
                near = float(np.sort(clear(skin_of(part)))[2])
                hit += 60 * max(-PRESS - near, 0) + (4 if part != "thumb_01" else 0) * max(near, 0)
            bones = [(head(names[1]), head(names[2])), (head(names[2]), tip)]
            for a, b in bones:  # 不和其他手指疊在一起
                for c, d in fingers:
                    gap_ = min((a.lerp(b, x) - c.lerp(d, y)).length for x in (0, 0.5, 1) for y in (0, 0.5, 1))
                    hit += 25 * max(0.019 - gap_, 0)
            place_ = tip - inner
            spot = (place_ - out * place_.dot(out)).normalized()
            goal = (low * 0.75 + square(ahead) * 0.65).normalized()
            hit += 0.10 * (1 - spot.dot(goal)) + 1.2 * abs(place_.dot(out) - THUMB)
            hit += 0.00004 * ((turns[3] - 28) ** 2 + (turns[4] - 45) ** 2) + 0.000004 * (turns[0] ** 2 + turns[1] ** 2 + 2 * turns[2] ** 2)
            return hit

        limit = (-90, 90), (-60, 60), (-50, 50), (5, 60), (15, 75)
        rng, now = np.random.default_rng(7), np.array([0.0, 0, 0, 30, 42])
        if side == "_l":
            now = found * [-1, 1, -1, 1, 1]  # 左手是右手的鏡像
        least = cost(now)
        for k in range(TRIES if side == "_r" else 0):
            wide = 30 * (1 - k / TRIES) ** 1.5 + 1
            new = np.clip(now + rng.normal(0, wide, 5) * (rng.random(5) < 0.6), *np.array(limit).T)
            if k == 0 or (new != now).any():
                got = cost(new)
                if got < least:
                    now, least = new, got
        thumb(now)
        found = now
        print("拇指", side, now.round(1), round(least, 4))

    def only(o):
        bpy.ops.object.select_all(action="DESELECT")
        o.select_set(True)
        bpy.context.view_layer.objects.active = o

    def frozen(o, name):
        mesh = bpy.data.meshes.new_from_object(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))
        mesh.transform(o.matrix_world)
        new = bpy.data.objects.new(name, mesh)
        scene.collection.objects.link(new)
        return new

    full, hands = frozen(body, "full"), frozen(body, "hands")
    at = {side: {n: head(n + side) for n in ("upperarm", "lowerarm", "hand", "middle_01")} for side in ("_r", "_l")}
    joints = [head(f"{f}_0{j}{side}") for side in at for f, n in (("index", 1), ("middle", 1), ("ring", 1), ("pinky", 1), ("thumb", 2)) for j in range(n, 4)]

    cords = {side: [(head("hand" + side).lerp(head(f"{f}_01{side}"), 0.15), head(f"{f}_01{side}")) for f in ("index", "middle", "ring", "pinky")] for side in at}
    dorsal = {}  # 手背朝外的方向
    for side, s in (("_r", 1), ("_l", -1)):
        out = (head("index_01" + side) - head("pinky_01" + side)).cross(at[side]["middle_01"] - at[side]["hand"]).normalized()
        dorsal[side] = out if out.dot(up) > 0 else -out

    # 只留手與一小段手腕，其餘在袖子裡看不到
    def seen(p):
        return any((p - a["middle_01"]).length < 0.30 and (p - a["hand"]).dot((a["hand"] - a["lowerarm"]).normalized()) > -0.05 for a in at.values())

    shape = bmesh.new()
    shape.from_mesh(hands.data)
    bmesh.ops.delete(shape, geom=[v for v in shape.verts if not seen(v.co)], context="VERTS")
    bmesh.ops.subdivide_edges(shape, edges=shape.edges[:], cuts=1, use_grid_fill=True, smooth=0.6)
    shape.normal_update()
    # 整隻手長厚一點，手背加上通到各指的筋與突出的指節
    grown = []
    for v in shape.verts:
        side = min(at, key=lambda k: (v.co - at[k]["middle_01"]).length)
        rise = PLUMP
        for a, b in cords[side]:
            t = min(max((v.co - a).dot(b - a) / (b - a).length_squared, 0), 1)
            back = max(v.normal.dot(dorsal[side]), 0)
            off = v.co - a.lerp(b, t)
            off = (off - dorsal[side] * off.dot(dorsal[side])).length
            rise += back * 0.0016 * math.exp(-((off / 0.0032) ** 2)) * math.sin(math.pi * min(t * 0.75 + 0.2, 1))
            rise += back * 0.0022 * math.exp(-(((v.co - b - dorsal[side] * (v.co - b).dot(dorsal[side])).length / 0.0075) ** 2))
        grown.append(v.co + v.normal * rise)
    bars = [(place((s * inner_x, *inner_at)), (place((s * outer_x, *outer_at)) - place((s * inner_x, *inner_at))).normalized()) for s in (1, -1)]
    deep = 0.0
    for v, co in zip(shape.verts, grown):
        for a, along in bars:
            off = (co - a) - along * (co - a).dot(along)
            if off.length < GRIP + 0.0006:
                deep = max(deep, GRIP - off.length)
                co = co + off.normalized() * (GRIP + 0.0006 - off.length)
        v.co = co
    print("推回握把表面前最深", round(deep, 4))
    tone = shape.loops.layers.float_color.new("tone")  # 線性值
    for f in shape.faces:
        f.smooth = True
        for corner in f.loops:
            red = math.exp(-((min((corner.vert.co - j).length for j in joints) / 0.011) ** 2))  # 關節偏紅
            corner[tone] = *(np.array(SKIN) * (1 - 0.16 * red) + np.array([0.040, -0.006, -0.004]) * red), 1
    shape.to_mesh(hands.data)
    shape.free()
    skin = hands.data
    first = skin.uv_layers[0].name
    skin.uv_layers.active = skin.uv_layers.new(name="skin")
    only(hands)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.25, island_margin=0.006)
    bpy.ops.object.mode_set(mode="OBJECT")

    # 膚色與細紋烤成貼圖
    look = bpy.data.materials.new("M_Rider_Skin")
    look.use_nodes = True
    tree = look.node_tree
    tree.nodes.clear()

    def node(kind, *links, **values):
        """links 為（輸入, 來源節點, 來源輸出）。"""
        new = tree.nodes.new("ShaderNode" + kind)
        for key, value in values.items():
            setattr(new, key, value)
        for slot, source, output in links:
            tree.links.new(source.outputs[output], new.inputs[slot])
        return new

    def given(new, **values):
        for key, value in values.items():
            new.inputs[key.replace("_", " ")].default_value = value
        return new

    final = node("OutputMaterial")
    where = node("NewGeometry")
    patch = given(node("TexNoise", ("Vector", where, "Position")), Scale=70, Detail=6)
    level = given(node("MapRange", ("Value", patch, 0)), From_Min=0.3, From_Max=0.7, To_Min=0.80, To_Max=1.14)
    paint = node("VectorMath", (0, node("VertexColor", layer_name="tone"), 0), ("Scale", level, 0), operation="SCALE")
    glow = node("Emission", (0, paint, 0))
    detail = bpy.data.images.load(str(work / "detail.png"))
    detail.colorspace_settings.name = "Non-Color"
    split = node("SeparateColor", (0, node("TexImage", (0, node("UVMap", uv_map=first), 0), image=detail), 0))
    flip = node("Math", (1, split, 1), operation="SUBTRACT")  # 引擎的綠色朝下
    flip.inputs[0].default_value = 1
    crease = given(node("NormalMap", ("Color", node("CombineColor", (0, split, 0), (1, flip, 0), (2, split, 2)), 0), uv_map=first), Strength=3.2)
    pores = given(node("TexVoronoi", ("Vector", where, "Position")), Scale=900)
    bump = given(node("Bump", ("Height", pores, 0), ("Normal", crease, 0)), Strength=0.6, Distance=0.0005)
    solid = node("BsdfPrincipled", ("Normal", bump, 0))
    skin.materials.clear()
    skin.materials.append(look)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 4
    scene.render.bake.margin = 12

    def bake(kind, shader):
        picture = bpy.data.images.new("rider_" + kind.lower(), 1024, 1024)
        picture.colorspace_settings.name = "sRGB" if kind == "EMIT" else "Non-Color"
        tree.nodes.active = node("TexImage", image=picture)
        tree.links.new(shader.outputs[0], final.inputs[0])
        bpy.ops.object.bake(type=kind)
        picture.pack()
        return picture

    colour, normal = bake("EMIT", glow), bake("NORMAL", solid)
    skin.uv_layers.remove(skin.uv_layers[first])
    skin.color_attributes.remove(skin.color_attributes["tone"])
    tree.nodes.clear()
    solid = node("BsdfPrincipled", ("Base Color", node("TexImage", image=colour), 0), ("Normal", node("NormalMap", ("Color", node("TexImage", image=normal), 0)), 0))
    given(solid, Roughness=0.62)
    node("OutputMaterial", (0, solid, 0))

    # 袖子是比手臂長一點的布筒，模擬時自己擠出皺摺
    only(full)
    full.modifiers.new("solid", "COLLISION")
    full.collision.thickness_outer = 0.004
    full.collision.cloth_friction = 8
    cloth = bpy.data.materials.new("M_Rider_Sleeve")
    cloth.use_nodes = True
    given(next(n for n in cloth.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), Base_Color=(*SLEEVE, 1), Roughness=0.85)
    sleeves = []
    rows, around = 120, 72
    for side, a in at.items():
        start, elbow = a["upperarm"].lerp(a["lowerarm"], 0.35), a["lowerarm"]
        cuff = a["hand"] - (a["middle_01"] - a["hand"]).normalized() * 0.012
        whole = (elbow - start).length + (cuff - elbow).length
        turn = (elbow - start).length / whole
        t = np.linspace(0, 1, rows)
        path = np.array([start.lerp(elbow, k / turn) if k < turn else elbow.lerp(cuff, (k - turn) / (1 - turn)) for k in t])
        for _ in range(60):
            path[1:-1] = (path[:-2] + 2 * path[1:-1] + path[2:]) / 4
        along = np.gradient(path, axis=0)
        along /= np.linalg.norm(along, axis=1)[:, None]
        one = np.cross(along[0], [0, 0, 1.0])
        angle = np.linspace(0, 2 * np.pi, around, endpoint=False)
        wide = np.interp(t, [0, 0.35, 0.6, 0.85, 0.94, 1], [0.074, 0.066, 0.060, 0.049, 0.043, 0.041])
        points = []
        for i in range(rows):
            one = one - along[i] * one.dot(along[i])
            one /= np.linalg.norm(one)
            points.append(path[i] + wide[i] * (np.outer(np.cos(angle), one) + np.outer(np.sin(angle), np.cross(along[i], one))))
        faces = [(i * around + j, i * around + (j + 1) % around, (i + 1) * around + (j + 1) % around, (i + 1) * around + j) for i in range(rows - 1) for j in range(around)]
        mesh = bpy.data.meshes.new("sleeve" + side)
        mesh.from_pydata(np.concatenate(points).tolist(), [], faces)
        mesh.materials.append(cloth)
        sleeve = bpy.data.objects.new("sleeve" + side, mesh)
        scene.collection.objects.link(sleeve)
        sleeve.vertex_groups.new(name="pin").add([*range(around * 2), *range((rows - 5) * around, rows * around)], 1, "REPLACE")
        sim = sleeve.modifiers.new("cloth", "CLOTH")
        for key, value in {"quality": 8, "mass": 0.25, "vertex_group_mass": "pin", "shrink_min": -0.13, "shrink_max": -0.13, "tension_stiffness": 25, "compression_stiffness": 25, "bending_stiffness": 0.6, "air_damping": 2}.items():
            setattr(sim.settings, key, value)
        sim.collision_settings.distance_min = 0.003
        sim.collision_settings.use_self_collision = True
        sim.collision_settings.self_distance_min = 0.002
        sim.point_cache.frame_end = 45
        sleeves.append(sleeve)
    for frame in range(1, 46):
        scene.frame_set(frame)
    done = [frozen(sleeve, "done") for sleeve in sleeves]
    for o in done:
        only(o)
        smooth = o.modifiers.new("smooth", "SMOOTH")
        smooth.iterations = 3
        thick = o.modifiers.new("thick", "SOLIDIFY")
        thick.thickness, thick.offset = 0.003, -1
        for name in ("smooth", "thick"):
            bpy.ops.object.modifier_apply(modifier=name)
        bpy.ops.object.shade_smooth()
        spread = o.data.uv_layers.new(name="skin")
        for corner in o.data.loops:  # 同一點的座標要相同，否則匯出時每個角都拆成一點，超過 65535
            spread.data[corner.index].uv = o.data.vertices[corner.vertex_index].co.xy * 8
    only(hands)
    for o in done:
        o.select_set(True)
    bpy.ops.object.join()
    hands.data.transform(Matrix.Rotation(math.pi, 4, "Z"))  # 轉成 +X 右、+Y 上、−Z 前
    only(hands)
    bpy.ops.export_scene.gltf(filepath=str(work / "bike_arms.glb"), export_format="GLB", use_selection=True, export_animations=False, export_skins=False)


if __name__ == "__main__":
    if "TIR_ARMS" in os.environ:
        found = Path(os.environ["TIR_ARMS"]) / "bike.json"
        if found.exists():
            found = json.loads(found.read_text())
            GRIP, GRIPS = found["grip_radius"], found["grip"]
        (pull if "unreal" in sys.modules or "Unreal" in sys.executable else make)(Path(os.environ["TIR_ARMS"]))
    else:
        import argparse

        parser = argparse.ArgumentParser()
        for name in ("--engine", "--blender", "--hero", "--work"):
            parser.add_argument(name, type=Path, required=True)
        parser.add_argument("ready", type=Path)
        x = parser.parse_args()
        run(x.engine, x.blender, x.hero, x.work, x.ready)
