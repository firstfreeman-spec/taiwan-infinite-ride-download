"""產生檳榔樹與茶樹 GLB。用法見 README.md。

Blender 內 Z 向上、+Y 為北，匯出後為 Y 向上、−Z 為北。原點在地面中心，單位公尺。
"""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import textures  # noqa: E402

VERSION = "0.1.0"
LICENSE = "project-internal"
UP = np.array([0.0, 0.0, 1.0])


def unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


class Mesh:
    def __init__(self):
        self.v, self.f, self.uv, self.mat, self.n = [], [], [], [], []

    def grid(self, points, uvs, material, normals=None):
        """points 為 R×C×3，依序連成四邊形。"""
        rows, cols = points.shape[:2]
        start = sum(len(x) for x in self.v)
        self.v.append(points.reshape(-1, 3))
        uvs = np.asarray(uvs).reshape(-1, 2)
        flat = np.full((rows * cols, 3), np.nan) if normals is None else np.asarray(normals).reshape(-1, 3)
        self.n.append(flat)
        for r in range(rows - 1):
            for c in range(cols - 1):
                q = [r * cols + c, r * cols + c + 1, (r + 1) * cols + c + 1, (r + 1) * cols + c]
                self.f.append([start + i for i in q])
                self.uv.extend(uvs[q])
                self.mat.append(material)

    def tube(self, path, radii, sides, material, u, v):
        """沿路徑的管狀面。u=(左, 右)，v 為每圈的值。"""
        path, radii = np.asarray(path, float), np.asarray(radii, float)
        t = np.gradient(path, axis=0)
        t /= np.linalg.norm(t, axis=1, keepdims=True)
        ref = np.array([1.0, 0, 0]) if abs(t[0, 0]) < 0.8 else np.array([0, 1.0, 0])
        a = np.arange(sides + 1) / sides * 2 * np.pi
        points, uvs = [], []
        for p, d, r, w in zip(path, t, radii, v):
            x = unit(ref - d * (ref @ d))
            y = np.cross(d, x)
            points.append(p + r * (np.cos(a)[:, None] * x + np.sin(a)[:, None] * y))
            uvs.append(np.column_stack([np.linspace(*u, sides + 1), np.full(sides + 1, w)]))
        self.grid(np.array(points), np.array(uvs), material)

    def ball(self, centre, radius, stretch=1.25):
        """果實：6 邊 3 層的低面數橢球。"""
        a = np.arange(7) / 6 * 2 * np.pi
        rows = [(-1.0, 0.02), (-0.45, 0.88), (0.45, 0.88), (1.0, 0.02)]
        p = [[centre + radius * np.array([r * np.cos(x), r * np.sin(x), z * stretch]) for x in a] for z, r in rows]
        uv = [[(0.64 + 0.16 * k / 6, 0.05 + 0.9 * i / 3) for k in range(7)] for i in range(4)]
        self.grid(np.array(p), uv, 1)

    def build(self, name, materials):
        mesh = bpy.data.meshes.new(name)
        verts = np.concatenate(self.v)
        mesh.from_pydata(verts.tolist(), [], self.f)
        for m in materials:
            mesh.materials.append(m)
        mesh.polygons.foreach_set("material_index", self.mat)
        mesh.polygons.foreach_set("use_smooth", [True] * len(self.f))
        mesh.uv_layers.new(name="UVMap").data.foreach_set("uv", np.array(self.uv, np.float32).ravel())
        mesh.update()
        custom = np.concatenate(self.n)
        own = np.array([v.normal[:] for v in mesh.vertices])
        mesh.normals_split_custom_set_from_vertices(np.where(np.isnan(custom), own, custom).tolist())
        problems = mesh.validate(verbose=False)
        if problems:
            raise RuntimeError(f"{name} 網格不合法")
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        return obj


def material(name, color, normal=None, roughness=0.6, cutout=False):
    m = bpy.data.materials.new(name)
    m.use_backface_culling = False
    tree = m.node_tree
    shader = tree.nodes["Principled BSDF"]
    shader.inputs["Roughness"].default_value = roughness
    if isinstance(color, tuple):
        shader.inputs["Base Color"].default_value = (*color, 1)
        return m
    image = tree.nodes.new("ShaderNodeTexImage")
    image.image = color
    tree.links.new(image.outputs["Color"], shader.inputs["Base Color"])
    if cutout:
        clip = tree.nodes.new("ShaderNodeMath")
        clip.operation = "GREATER_THAN"
        clip.inputs[1].default_value = 0.5
        tree.links.new(image.outputs["Alpha"], clip.inputs[0])
        tree.links.new(clip.outputs[0], shader.inputs["Alpha"])
    if normal:
        tex, node = tree.nodes.new("ShaderNodeTexImage"), tree.nodes.new("ShaderNodeNormalMap")
        tex.image = normal
        tree.links.new(tex.outputs["Color"], node.inputs["Color"])
        tree.links.new(node.outputs["Normal"], shader.inputs["Normal"])
    return m


# ---- 檳榔 ----

def frond(mesh, base, azimuth, lift, bend, length, rng, lod):
    """一片羽狀葉。lift 為基部仰角，bend 為末端累計下彎角。"""
    steps = 13 if lod == 0 else 7 if lod == 1 else 5
    s = np.linspace(0, 1, steps)
    angle = lift - bend * s**1.25
    out = np.array([np.cos(azimuth), np.sin(azimuth), 0])
    side = np.array([-np.sin(azimuth), np.cos(azimuth), 0])
    tangent = np.cos(angle)[:, None] * out + np.sin(angle)[:, None] * UP
    step = length / (steps - 1)
    path = base + np.vstack([np.zeros(3), np.cumsum((tangent[1:] + tangent[:-1]) / 2 * step, axis=0)])
    top = np.cross(tangent, side)

    if lod == 2:
        half = 0.42 * length / 1.9
        rows = []
        for p, up in zip(path, top):
            rows.append([p + side * half * 0.92 + up * half * 0.12, p, p - side * half * 0.92 + up * half * 0.12])
        uv = [[(x, 0.98), (x, 0.5), (x, 0.02)] for x in s]
        mesh.grid(np.array(rows), uv, 2)
        return

    mesh.tube(path, 0.017 * (1 - 0.86 * s), 5 if lod == 0 else 3, 1, (0.51, 0.615), s)
    count = 27 if lod == 0 else 13
    segments = 4 if lod == 0 else 2
    for k in range(count):
        at = 0.10 + 0.90 * k / (count - 1)
        p = np.array([np.interp(at, s, path[:, i]) for i in range(3)])
        t = unit([np.interp(at, s, tangent[:, i]) for i in range(3)])
        up = np.cross(t, side)
        size = length * 0.33 * (0.55 + 0.45 * np.sin(np.pi * min(at * 1.12, 1) ** 0.85))
        lean = np.radians(68 - 44 * at)
        wide = (0.048 if lod == 0 else 0.088) * (0.8 + 0.4 * at) * length / 1.9
        for sign in (1, -1):
            a = lean + rng.uniform(-0.07, 0.07)
            rise = np.radians(24 - 12 * at) + rng.uniform(-0.12, 0.12)
            d = unit(np.cos(a) * t + np.sin(a) * (sign * side * np.cos(rise) + up * np.sin(rise)))
            across = unit(np.cross(d, up))
            face = np.cross(across, d)
            x = np.linspace(0, 1, segments + 1)
            reach = size * rng.uniform(0.92, 1.06)
            line = p + d * (x * reach)[:, None] - UP * (0.24 * reach * x**2.2)[:, None]
            w = wide / 2 * np.interp(x, [0, 0.2, 0.55, 0.85, 1], [0.35, 1, 0.95, 0.55, 0.06])
            fold = 0.30 * w[:, None] * face
            if lod == 0:
                rows = np.stack([line - across * w[:, None] - fold, line, line + across * w[:, None] - fold], axis=1)
                uv = [[(0.008, y), (0.125, y), (0.242, y)] for y in x]
            else:
                rows = np.stack([line - across * w[:, None], line + across * w[:, None]], axis=1)
                uv = [[(0.008, y), (0.242, y)] for y in x]
            mesh.grid(rows, uv, 1)


def fruit_bunch(mesh, base, azimuth, rng, lod):
    """葉鞘下方的果串。"""
    out = np.array([np.cos(azimuth), np.sin(azimuth), 0])
    side = np.array([-out[1], out[0], 0])
    for k in range(9 if lod == 0 else 4):
        spread = rng.uniform(-0.75, 0.75)
        x = np.linspace(0, 1, 5 if lod == 0 else 3)
        reach = rng.uniform(0.26, 0.42)
        d = unit(out + side * spread)
        path = base + d * (reach * np.sin(x * 1.5))[:, None] + UP * (0.05 * x - reach * 1.05 * x**2)[:, None]
        mesh.tube(path, 0.007 * (1 - 0.5 * x), 3, 1, (0.83, 0.98), x)
        for j in range(5 if lod == 0 else 2):
            y = rng.uniform(0.45, 1.0)
            p = np.array([np.interp(y, x, path[:, i]) for i in range(3)])
            mesh.ball(p + rng.uniform(-0.022, 0.022, 3), 0.021 if lod == 0 else 0.036)


def areca(name, height, lean, fronds, seed, lod, materials):
    """height 為葉鞘底部高度。所有 LOD 用同一亂數種子，輪廓一致。"""
    rng = np.random.default_rng(seed)
    mesh = Mesh()
    count = [int(height / 0.4), int(height / 1.2), 4][lod] + 1
    s = np.linspace(0, 1, count)
    turn = rng.uniform(0, 2 * np.pi)
    bow = np.array([np.cos(turn), np.sin(turn), 0])

    def axis(x):
        return bow * (lean * x**2)[:, None] + UP * (x * height)[:, None]

    radius = 0.068 + 0.045 * np.exp(-s * height / 0.35) + 0.008 * np.sin(np.pi * s)
    path = axis(s)
    path[0, 2] = -0.15  # 埋入地面，斜坡上不露縫
    sides = [12, 7, 4][lod]
    mesh.tube(path, radius, sides, 0, (0, 1), 1 - (1 - s) * height / textures.TRUNK_M)

    x = np.linspace(0, 1, [7, 4, 2][lod])
    foot, shaft = axis(np.array([1.0]))[0], 0.85
    direction = unit(bow * 2 * lean + UP * height)
    sheath = foot + direction * (x * shaft)[:, None]
    profile = np.interp(x, [0, 0.12, 0.5, 1], [0.070, 0.088, 0.072, 0.040])
    mesh.tube(sheath, profile, sides, 1, (0.26, 0.49), 0.02 + 0.96 * x)

    crown = sheath[-1]
    for k in range(fronds):
        age = k / (fronds - 1)  # 0 為最嫩的中央葉
        azimuth = k * np.radians(137.5) + rng.uniform(-0.18, 0.18)
        lift = np.radians(84 - 62 * age**0.9 + rng.uniform(-5, 5))
        bend = np.radians(26 + 62 * age**0.7 + rng.uniform(-8, 8))
        length = rng.uniform(1.75, 2.05) * (0.8 + 0.2 * min(age * 4, 1)) * min(1, 0.72 + height / 28)
        start = crown - direction * 0.16 * age
        frond(mesh, start, azimuth, lift, bend, length, np.random.default_rng(seed * 100 + k), lod)
    if height > 7 and lod < 2:
        for k, a in enumerate((0.6, 3.5)):
            r = np.random.default_rng(seed * 1000 + k)
            fruit_bunch(mesh, foot - UP * 0.03 + 0.06 * np.array([np.cos(a), np.sin(a), 0]), a, r, lod)
    return mesh.build(name, materials)


# ---- 茶 ----

ROW_LENGTH = 2.0
PROFILE = np.array([(0.40, 0.14), (0.57, 0.30), (0.63, 0.50), (0.60, 0.66), (0.48, 0.77), (0.26, 0.835), (0.0, 0.85)])


def _profile(q):
    """q 由 0（一側底部）經 0.5（頂）到 1（另一側底部），回傳 x、z 與外法線。"""
    side = np.concatenate([PROFILE, PROFILE[-2::-1] * [-1, 1]])
    s = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(side, axis=0).T))])
    s /= s[-1]
    at = lambda y: np.column_stack([np.interp(y, s, side[:, 0]), np.interp(y, s, side[:, 1])])
    p = at(q)
    d = at(np.clip(q + 0.04, 0, 1)) - at(np.clip(q - 0.04, 0, 1))
    n = np.column_stack([d[:, 1], -d[:, 0]])
    return p, n / np.linalg.norm(n, axis=1, keepdims=True)


def _surface(kind, along, q):
    """回傳茶叢表面的點與法線。row 的 along 為 0–1 沿 Y；bush 的 along 為 0–1 繞一圈。"""
    along, q = np.broadcast_arrays(np.asarray(along, float), np.asarray(q, float))
    if kind == "row":
        p, n = _profile(q.ravel())
        # 起伏以 2 m 為週期，前後兩段相接時吻合
        wave = 0.018 * np.sin(2 * np.pi * (along.ravel() + 0.13)) + 0.012 * np.sin(4 * np.pi * along.ravel() + 6 * q.ravel())
        points = np.column_stack([p[:, 0], (along.ravel() - 0.5) * ROW_LENGTH, p[:, 1]])
        normals = np.column_stack([n[:, 0], np.zeros(len(n)), n[:, 1]])
    else:
        p, n = _profile(q.ravel() / 2)
        a = along.ravel() * 2 * np.pi
        wave = 0.03 * np.sin(3 * a + 1) * np.sin(np.pi * q.ravel()) + 0.02 * np.sin(5 * a)* (1 - q.ravel())
        points = np.column_stack([p[:, 0] * np.cos(a), p[:, 0] * np.sin(a), p[:, 1]])
        normals = np.column_stack([n[:, 0] * np.cos(a), n[:, 0] * np.sin(a), n[:, 1]])
    return points + normals * wave[:, None], normals


def tea(name, kind, seed, lod, materials):
    rng = np.random.default_rng(seed)
    mesh = Mesh()
    rows, cols = [(9, 15), (5, 11), (3, 9)][lod] if kind == "row" else [(15, 8), (11, 6), (9, 5)][lod]
    along, q = np.meshgrid(np.linspace(0, 1, rows), np.linspace(0, 1, cols), indexing="ij")
    points, normals = _surface(kind, along, q)
    inset = [0.075, 0.045, 0.0][lod]
    points = points - normals * inset
    girth = 2.2 if kind == "row" else 1.1
    around = ROW_LENGTH if kind == "row" else 3.0
    uv = np.column_stack([np.round(around / 0.5) * along.ravel(), girth / 0.5 * q.ravel()])
    # q 反向排列，讓面朝外
    mesh.grid(points.reshape(rows, cols, 3)[:, ::-1], uv.reshape(rows, cols, 2)[:, ::-1], 0, normals.reshape(rows, cols, 3)[:, ::-1])

    cards = {"row": (1050, 330, 0), "bush": (430, 140, 0)}[kind][lod]
    size = [0.20, 0.32, 0][lod]
    for _ in range(cards):
        y = rng.random()
        z = rng.random() if kind == "row" else 1 - rng.random() ** 0.62
        if kind == "bush":
            z = np.clip(1 - np.sqrt(rng.random()) if rng.random() < 0.5 else z, 0, 0.995)
        p, n = _surface(kind, y, z)
        p, n = p[0], n[0]
        a = unit(np.cross(n, rng.standard_normal(3)))
        stem = unit(a + n * rng.uniform(0.05, 0.85) + UP * 0.25)
        across = unit(np.cross(stem, n + 0.28 * rng.standard_normal(3)))
        face = np.cross(across, stem)
        if face @ n < 0:
            across, face = -across, -face
        scale = size * rng.uniform(0.75, 1.15)
        young = n[2] > 0.6 and rng.random() < 0.55
        col, row = rng.integers(2), 1 if young else 0
        start = p - n * 0.05 - stem * scale * 0.35
        mid = start + stem * scale * 0.5 + face * scale * 0.05
        end = start + stem * scale - n * scale * 0.04
        half = across * scale / 2
        rows_ = np.array([[c - half, c + half] for c in ((start, mid, end) if lod == 0 else (start, end))])
        v = np.linspace(0, 1, len(rows_))
        uvs = [[((col + 0.01) / 2, (row + 0.004 + 0.99 * t) / 2), ((col + 0.99) / 2, (row + 0.004 + 0.99 * t) / 2)] for t in v]
        soft = unit(n * 0.8 + face * 0.35)
        mesh.grid(rows_, uvs, 1, np.tile(soft, (len(rows_) * 2, 1)))

    if lod < 2:
        spots = [(rng.uniform(-0.12, 0.12), y) for y in (-0.8, -0.4, 0, 0.4, 0.8)] if kind == "row" else [(0, 0)]
        for x, y in spots:
            for _ in range(4 if lod == 0 else 2):
                a, r = rng.uniform(0, 2 * np.pi), rng.uniform(0.12, 0.26)
                path = np.array([[x, y, -0.08], [x + 0.3 * r * np.cos(a), y + 0.3 * r * np.sin(a), 0.12], [x + r * np.cos(a), y + r * np.sin(a), 0.42]])
                mesh.tube(path, [0.018, 0.014, 0.008], 5 if lod == 0 else 3, 2, (0, 1), [0, 0.5, 1])
    return mesh.build(name, materials)


# ---- 匯出 ----

def used_only(obj):
    """移除此網格沒用到的材質，避免 GLB 夾帶多餘貼圖。"""
    mesh = obj.data
    index = np.zeros(len(mesh.polygons), np.int32)
    mesh.polygons.foreach_get("material_index", index)
    used = np.unique(index)
    keep = [mesh.materials[i] for i in used]
    mesh.materials.clear()
    for m in keep:
        mesh.materials.append(m)
    mesh.polygons.foreach_set("material_index", np.searchsorted(used, index).astype(np.int32))


def export(obj, path):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.gltf(
        filepath=str(path), export_format="GLB", use_selection=True, export_yup=True, export_apply=False,
        export_animations=False, export_tangents=False, export_image_format="AUTO", export_extras=False,
    )


def main():
    args = sys.argv[sys.argv.index("--") + 1 :]
    out = Path(args[0]).resolve() / VERSION
    if out.exists():
        raise SystemExit(f"{out} 已存在，版本不可變")
    work = Path(args[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)

    trunk, trunk_n = textures.trunk(work)
    atlas, atlas_n = textures.palm_atlas(work)
    palm = [
        material("M_ArecaTrunk", trunk, trunk_n, 0.88), material("M_ArecaLeaf", atlas, atlas_n, 0.42),
        material("M_ArecaFrondCard", textures.frond_card(work), None, 0.5, cutout=True),
    ]
    leaves = [
        material("M_TeaSurface", textures.tea_surface(work), None, 0.8),
        material("M_TeaSprig", textures.tea_sprigs(work), None, 0.75, cutout=True), material("M_TeaStem", (0.12, 0.085, 0.055), None, 0.9),
    ]
    out.mkdir(parents=True)
    assets = []
    plans = [
        ("areca_a", "檳榔，高株", lambda n, l: areca(n, 11.2, 0.35, 11, 1, l, palm), (0.09, 11.2)),
        ("areca_b", "檳榔，中株", lambda n, l: areca(n, 8.6, 0.75, 10, 2, l, palm), (0.09, 8.6)),
        ("areca_c", "檳榔，幼株，無果", lambda n, l: areca(n, 5.0, 0.15, 9, 3, l, palm), (0.09, 5.0)),
        ("tea_row", "修剪茶行，沿南北向每 2 m 拼接", lambda n, l: tea(n, "row", 5, l, leaves), None),
        ("tea_bush", "單株茶叢，可作茶行端點", lambda n, l: tea(n, "bush", 6, l, leaves), None),
    ]
    for asset, label, make, trunk_size in plans:
        lods = []
        for lod in range(3):
            name = f"{asset}_lod{lod}"
            obj = make(name, lod)
            used_only(obj)
            path = out / f"{name}.glb"
            export(obj, path)
            obj.data.calc_loop_triangles()
            lods.append({"path": path.name, "triangles": len(obj.data.loop_triangles), "bytes": path.stat().st_size,
                         "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        collision = {"shape": "capsule", "radius_m": trunk_size[0], "height_m": trunk_size[1]} if trunk_size else None
        assets.append({"asset": asset, "label": label, "lods": lods, "collision": collision})
    data = {
        "version": VERSION, "license": LICENSE, "source": "專案自製，程式產生，未使用外部模型或照片",
        "blender": bpy.app.version_string, "units": "m", "up": "+Y", "north": "-Z", "origin": "地面中心", "assets": assets,
    }
    (out / "plants.json").write_bytes((json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))
    for a in assets:
        print("ASSET", a["asset"], [(x["triangles"], x["bytes"] // 1024) for x in a["lods"]])


if __name__ == "__main__":
    main()
