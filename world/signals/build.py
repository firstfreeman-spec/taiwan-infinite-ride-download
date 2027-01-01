"""產生花 61 路口四支紅綠燈燈桿的 GLB。用法見 README.md。

Blender 內 Z 向上、+Y 為北，匯出後為 Y 向上、−Z 為北。原點在燈桿底部地面中心，單位公尺。
yaw 0 即現場方向。方位角由北順時針計算。
"""

import hashlib
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

VERSION = "0.1.0"
COLORS = ("Red", "Yellow", "Green")
LENS = 0.30  # 燈面直徑
CELL = 0.36  # 每一燈的燈箱寬
DEPTH = 0.20
CLEARANCE = 5.0  # 橫式燈箱底部離路面
VERTICAL_BOTTOM = 2.8  # 直式燈箱底部離地
POLE, BODY, BASE = 0, 1, 2  # 材質順序，之後每組燈各三個燈面材質

# 每支桿的橫臂：(方位角, 燈桿到燈箱中心的水平距離)
# 每組燈：(編號, 型式, 燈面方位角, 給誰看, 朝向依據)
SIGNALS = {
    "signal_a": ("台 9 線東側，迦納納三路南方", (285, 4.7), [
        ("A1", "horizontal", 195, "台 9 線北上", "影像可見"), ("A2", "horizontal", 15, "台 9 線南下", "影像可見"),
        ("A3", "vertical", 230, "西南岔路", "影像研判")]),
    "signal_b": ("台 9 線西側，斑馬線旁", (112, 3.8), [
        ("B1", "horizontal", 22, "台 9 線南下", "影像可見"), ("B2", "vertical", 95, "迦納納三路", "影像研判")]),
    "signal_c": ("台 9 線西側，掃叭頂二路北角，含相鄰路燈桿", (112, 3.3), [
        ("C1", "horizontal", 22, "台 9 線南下", "影像可見"), ("C2", "horizontal", 202, "台 9 線北上", "影像可見"),
        ("C3", "horizontal", 290, "掃叭頂二路", "推定"), ("C4", "vertical", 200, "台 9 線北上", "影像研判")]),
    "signal_d": ("西南岔路口，261 公里牌旁", (305, 4.4), [
        ("D1", "horizontal", 35, "迦納納三路", "影像研判")]),
}
LAMP_POLE = (-0.4, -1.15)  # C 桿旁路燈桿的相對位置，掛 C3 與 C4
LAMP_ARM = (200, 2.6)


def save_image(folder, name, rgb):
    h, w = rgb.shape[:2]
    image = bpy.data.images.new(name, w, h)
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :3] = np.clip(rgb, 0, 1)
    image.pixels.foreach_set(rgba.ravel())
    image.file_format = "JPEG"
    path = folder / f"{name}.jpg"
    image.filepath_raw = str(path)
    image.save(quality=92)
    bpy.data.images.remove(image)
    return bpy.data.images.load(str(path))


def lens_atlas(folder):
    """四格 256 px：紅、黃、綠、空。未點亮的 LED 燈面，UE5 可用同一張圖當自發光遮罩。"""
    n = 256
    y, x = np.mgrid[0:n, 0:n] / (n - 1) * 2 - 1
    radius = np.hypot(x, y)
    pitch = 0.105
    row = np.round(y / (pitch * 0.866))
    offset = (row % 2) * pitch / 2
    dx, dy = x - (np.round((x - offset) / pitch) * pitch + offset), y - row * pitch * 0.866
    dots = np.clip(1.5 - np.hypot(dx, dy) / 0.026, 0, 1) * (radius < 0.93)
    cells = []
    for color in ((0.62, 0.05, 0.04), (0.66, 0.40, 0.04), (0.04, 0.50, 0.30)):
        base = np.array(color)
        cell = base * 0.28 * (1.08 - 0.25 * radius[..., None])
        cells.append(cell * (1 - dots[..., None]) + base * dots[..., None])
    cells.append(np.full((n, n, 3), 0.03))
    return save_image(folder, "signal_lens", np.concatenate(cells, axis=1))


def steel(folder):
    """鍍鋅鋼：細微花紋與直向髒痕，可拼接。"""
    n = 256
    rng = np.random.default_rng(7)
    fy, fx = np.fft.fftfreq(n)[:, None], np.fft.fftfreq(n)[None]

    def noise(sx, sy, power):
        f = np.hypot(fx * sx, fy * sy)
        f[0, 0] = 1
        s = np.fft.fft2(rng.standard_normal((n, n))) / f**power
        s[0, 0] = 0
        out = np.fft.ifft2(s).real
        return out / out.std()

    shade = 1 + 0.035 * noise(1, 1, 0.9) + 0.04 * noise(1, 7, 1.2)
    return save_image(folder, "signal_steel", np.array((0.53, 0.55, 0.55)) * shade[..., None])


def material(name, color, roughness, metallic=0.0):
    m = bpy.data.materials.new(name)
    shader = m.node_tree.nodes["Principled BSDF"]
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    if isinstance(color, tuple):
        shader.inputs["Base Color"].default_value = (*color, 1)
    else:
        node = m.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = color
        m.node_tree.links.new(node.outputs["Color"], shader.inputs["Base Color"])
    return m


class Builder:
    def __init__(self):
        self.bm = bmesh.new()
        self.uv = self.bm.loops.layers.uv.new("UVMap")
        self.frame = Matrix()

    def turn(self, degrees, origin=(0, 0, 0)):
        """之後的幾何先繞 Z 軸旋轉再平移。"""
        self.frame = Matrix.Translation(origin) @ Matrix.Rotation(math.radians(degrees), 4, "Z")

    def face(self, points, slot, uvs=None):
        f = self.bm.faces.new([self.bm.verts.new(self.frame @ Vector(p)) for p in points])
        f.material_index = slot
        for loop, uv in zip(f.loops, uvs or [(0.5, 0.5)] * len(points)):
            loop[self.uv].uv = uv

    def rings(self, rings, slot, uvs=None):
        """相鄰兩圈連成面，每圈首尾已重複。"""
        for i in range(len(rings) - 1):
            for k in range(len(rings[0]) - 1):
                corner = ((i, k), (i, k + 1), (i + 1, k + 1), (i + 1, k))
                self.face([rings[a][b] for a, b in corner], slot, [uvs[a][b] for a, b in corner] if uvs else None)

    def box(self, centre, size, slot):
        c, h = Vector(centre), Vector(size) / 2
        for axis in range(3):
            for sign in (1, -1):
                u, v = (axis + 1) % 3, (axis + 2) % 3
                points = []
                for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))[::sign]:
                    p = Vector()
                    p[axis], p[u], p[v] = sign * h[axis], a * h[u], b * h[v]
                    points.append(c + p)
                self.face(points, slot)

    def tube(self, path, radii, sides, slot, cap=False):
        path = [Vector(p) for p in path]
        rings, uvs, travelled = [], [], 0.0
        for i, (p, r) in enumerate(zip(path, radii)):
            t = (path[min(i + 1, len(path) - 1)] - path[max(i - 1, 0)]).normalized()
            x = Vector((0, 1, 0))  # 路徑都在 XZ 平面
            x = (x - t * x.dot(t)).normalized()
            y = t.cross(x)
            travelled += (p - path[i - 1]).length if i else 0
            a = [k / sides * math.tau for k in range(sides + 1)]
            rings.append([p + r * (math.cos(k) * x + math.sin(k) * y) for k in a])
            uvs.append([(k / sides, travelled / 0.8) for k in range(sides + 1)])
        self.rings(rings, slot, uvs)
        if cap:
            self.face(rings[-1][:-1], slot)

    def lamp(self, centre, color, first_slot, lod):
        """一個燈：圓形燈面加筒式罩簷。centre 為燈箱正面中心，燈面朝 −Y。"""
        c = Vector(centre)
        sides = (24, 12, 8)[lod]
        a = [k / sides * math.tau for k in range(sides)]
        front = c + Vector((0, -0.012, 0))

        def uv(r, k):
            return ((color + 0.5 + 0.49 * r * math.cos(k)) / 4, 0.5 + 0.49 * r * math.sin(k))

        def at(r, k, y=0.0):
            return front + Vector((r * math.cos(k), y, r * math.sin(k)))

        slot = first_slot + color
        half = LENS / 2
        if lod:
            self.face([at(half, k) for k in a], slot, [uv(1, k) for k in a])
        else:  # 略為外凸
            inner = [at(half * 0.6, k, -0.012) for k in a]
            self.face(inner, slot, [uv(0.6, k) for k in a])
            loop = a + [a[0] + math.tau]
            self.rings([[at(half, k) for k in loop], [at(half * 0.6, k, -0.012) for k in loop]], slot,
                       [[uv(1, k) for k in loop], [uv(0.6, k) for k in loop]])
        if lod == 2:
            return
        # 罩簷：上方較長、下方開口
        count = (20, 8)[lod]
        arc = [math.radians(-50 + 280 * k / count) for k in range(count + 1)]
        outer, thick = half + 0.018, 0.004
        reach = [0.27 * (0.42 + 0.58 * (math.sin(k) + 0.77) / 1.77) for k in arc]
        back = [at(outer, k, 0.012) for k in arc]
        tip = [at(outer, k, -d) for k, d in zip(arc, reach)]
        self.rings([back, tip], BODY)
        back_in = [at(outer - thick, k, 0.012) for k in arc]
        tip_in = [at(outer - thick, k, -d) for k, d in zip(arc, reach)]
        self.rings([tip_in, back_in], BODY)
        if lod == 0:
            self.rings([tip, tip_in], BODY)

    def head(self, centre, vertical, first_slot, lod):
        """三燈燈箱。centre 為燈箱體中心。橫式由駕駛左至右為紅黃綠，直式由上至下。"""
        c = Vector(centre)
        long, short = CELL * 3, CELL + 0.02
        if lod == 2:
            self.box(c, (short, DEPTH, long) if vertical else (long, DEPTH, short), BODY)
        for k in range(3):
            step = Vector((0, 0, (1 - k) * CELL)) if vertical else Vector(((k - 1) * CELL, 0, 0))
            if lod < 2:
                gap = 0.006 if lod == 0 else 0
                size = (short, DEPTH, CELL - gap) if vertical else (CELL - gap, DEPTH, short)
                self.box(c + step, size, BODY)
            self.lamp(c + step + Vector((0, -DEPTH / 2, 0)), k, first_slot, lod)

    def finish(self, name, materials):
        mesh = bpy.data.meshes.new(name)
        bmesh.ops.remove_doubles(self.bm, verts=self.bm.verts, dist=1e-5)
        self.bm.to_mesh(mesh)
        self.bm.free()
        for m in materials:
            mesh.materials.append(m)
        mesh.shade_smooth()
        mesh.set_sharp_from_angle(angle=math.radians(38))
        if mesh.validate(verbose=False):
            raise RuntimeError(f"{name} 網格不合法")
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj


def arm(b, base, azimuth, length, lod, curved):
    """燈桿與橫臂。局部座標的橫臂朝 −X。"""
    b.turn(-90 - azimuth, base)
    z = CLEARANCE + (CELL + 0.02) / 2
    tip = -(length - CELL * 1.5)
    if curved:
        bend, steps = 0.8, (8, 4, 1)[lod]
        top = z - bend
        path = [(0, 0, 0.0), (0, 0, top)]
        path += [(-bend * (1 - math.cos(t)), 0, top + bend * math.sin(t))
                 for t in (math.pi / 2 * k / steps for k in range(1, steps + 1))]
        path.append((tip, 0, z))
        radii = [0.095, 0.074] + [0.074 - 0.014 * k / steps for k in range(1, steps + 1)] + [0.036]
    else:
        path, radii = [(0, 0, z), (tip, 0, z)], [0.04, 0.036]
    b.tube(path, radii, (20, 10, 4)[lod], POLE, cap=True)
    if lod == 0:
        b.tube([(tip + 0.10, 0, z), (tip - 0.01, 0, z)], [0.055, 0.055], 16, POLE)


def foot(b, base, lod):
    b.turn(0, base)
    b.box((0, 0, -0.15), (0.60, 0.60, 0.30), BASE)  # 基座頂面與地面齊平
    if lod < 2:
        b.box((0, 0, 0.0125), (0.40, 0.40, 0.025), POLE)
    if lod == 0:
        b.box((0.075, 0, 0.75), (0.03, 0.11, 0.26), POLE)  # 檢修門
        for x in (-1, 1):
            for y in (-1, 1):
                b.box((0.15 * x, 0.15 * y, 0.04), (0.03, 0.03, 0.04), POLE)


def lamp_pole(b, base, lod):
    """C 桿旁的路燈桿，只做支撐燈箱所需的簡單外形。燈頭伸向台 9 線。"""
    b.turn(-90 - 112, base)
    steps = (8, 4, 1)[lod]
    path = [(0, 0, 0.0), (0, 0, 7.2)]
    path += [(-1.0 * (1 - math.cos(t)), 0, 7.2 + 0.8 * math.sin(t))
             for t in (math.pi / 2 * k / steps for k in range(1, steps + 1))]
    path.append((-2.4, 0, 8.1))
    b.tube(path, [0.09, 0.06] + [0.05] * steps + [0.035], (16, 8, 4)[lod], POLE, cap=True)
    b.box((-2.65, 0, 8.1), (0.6, 0.22, 0.12), POLE)
    foot(b, base, lod)


def signal(name, lod, materials):
    b = Builder()
    _, (azimuth, length), heads = SIGNALS[name]
    arm(b, (0, 0, 0), azimuth, length, lod, True)
    foot(b, (0, 0, 0), lod)
    side = (0.0, 0.0, 0.0)  # 直式燈所在的桿
    if name == "signal_c":
        side = (*LAMP_POLE, 0.0)
        lamp_pole(b, side, lod)
        arm(b, side, *LAMP_ARM, lod, False)
    on_arm = [h for h in heads if h[1] == "horizontal" and h[0] != "C3"]
    for k, (code, kind, facing, *_) in enumerate(heads):
        first = 3 + 3 * k
        if kind == "vertical":
            b.turn(180 - facing, side)
            centre = VERTICAL_BOTTOM + CELL * 1.5
            b.head((0, -0.26, centre), True, first, lod)
            if lod < 2:
                for z in (centre - 0.45, centre + 0.45):
                    b.box((0, -0.12, z), (0.05, 0.12, 0.05), POLE)
            continue
        base, (az, reach) = (side, LAMP_ARM) if code == "C3" else ((0, 0, 0), (azimuth, length))
        a = math.radians(az)
        b.turn(180 - facing, (base[0] + reach * math.sin(a), base[1] + reach * math.cos(a), 0))
        # 背對背時兩個燈箱各往自己的正面移半個箱深
        shift = -(DEPTH / 2 + 0.01) if code != "C3" and len(on_arm) == 2 else 0.0
        b.head((0, shift, CLEARANCE + (CELL + 0.02) / 2), False, first, lod)
    return b.finish(f"{name}_lod{lod}", materials)


def lens_names(code):
    return [f"M_Signal_{code}_{color}" for color in COLORS]


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    out, work = Path(args[0]).resolve() / VERSION, Path(args[1]).resolve()
    if out.exists():
        raise SystemExit(f"{out} 已存在，版本不可變")
    work.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    lens = lens_atlas(work)
    shared = [
        material("M_SignalPole", steel(work), 0.55, 0.6), material("M_SignalBody", (0.012, 0.045, 0.030), 0.55),
        material("M_SignalBase", (0.36, 0.35, 0.33), 0.95),
    ]
    out.mkdir(parents=True)
    assets = []
    for name, (label, _, heads) in SIGNALS.items():
        materials = shared + [material(n, lens, 0.25) for h in heads for n in lens_names(h[0])]
        lods = []
        for lod in range(3):
            obj = signal(name, lod, materials)
            bpy.ops.object.select_all(action="DESELECT")
            obj.select_set(True)
            bpy.context.view_layer.objects.active = obj
            path = out / f"{obj.name}.glb"
            bpy.ops.export_scene.gltf(
                filepath=str(path), export_format="GLB", use_selection=True, export_yup=True, export_apply=False,
                export_animations=False, export_extras=False, export_image_format="AUTO",
            )
            obj.data.calc_loop_triangles()
            lods.append({"path": path.name, "triangles": len(obj.data.loop_triangles), "bytes": path.stat().st_size,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        collision = [{"shape": "capsule", "east_m": 0.0, "north_m": 0.0, "radius_m": 0.1, "height_m": 5.0}]
        if name == "signal_c":
            collision.append({**collision[0], "east_m": LAMP_POLE[0], "north_m": LAMP_POLE[1]})
        assets.append({
            "asset": name, "label": label, "lods": lods, "collision": collision,
            "heads": [{"id": code, "type": kind, "azimuth_deg": facing, "seen_by": seen, "basis": basis,
                       "lens_materials": lens_names(code)} for code, kind, facing, seen, basis in heads],
        })
        print("ASSET", name, [(x["triangles"], x["bytes"] // 1024) for x in lods])
    data = {
        "version": VERSION, "license": "project-internal", "source": "專案自製，程式產生，未使用外部模型或照片",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "燈桿底部地面中心",
        "yaw_zero": "現場方向，方位角由北順時針", "assets": assets,
    }
    (out / "signals.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
