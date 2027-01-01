"""小琉球海岸的珊瑚礁石灰岩：大小岩塊、岩盤與花瓶岩。

用法：python build.py <輸出資料夾> [名稱 ...]   （bpy 5.0、scipy、scikit-image）
先執行 texture.py 做貼圖。用立體距離場做出圓鈍、有凹洞的岩體，取表面後減面。手掌大小以下的溶蝕坑在 texture.py 做的可接續貼圖裡，
依表面朝向從三個方向貼上，所有岩石共用。每種三級。Y 軸朝上，單位公尺，原點在地面，地面以下有一截可埋。
"""

import sys
from pathlib import Path

import bpy
import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates
from scipy.spatial import cKDTree
from skimage.measure import marching_cubes

VERSION = "0.1.0"
VASE = [(3.0, -1.2), (2.6, 0.4), (1.7, 1.4), (1.5, 2.6), (2.0, 3.8), (3.4, 5.0), (4.5, 6.2), (4.7, 7.4), (4.0, 8.5), (2.2, 9.1), (0.0, 9.3)]
# 名稱：(亂數, 格子大小, 岩塊 [(東, 北, 高, 半徑, 半徑, 半高)], 起伏大小, 凹洞 [(半徑, 每立方公尺數量)], 貼圖一張蓋幾公尺, 三角形數)
KINDS = {
    "reef_a": (1, 0.03, [(0, 0, 0.0, 1.25, 0.95, 0.80), (0.65, 0.45, -0.1, 0.75, 0.80, 0.65), (-0.75, -0.3, -0.1, 0.70, 0.60, 0.60)], 0.50, [(0.24, 4), (0.13, 22)], 1.7, (3600, 900, 200)),
    "reef_b": (2, 0.04, [(0, 0, -0.1, 1.8, 1.4, 0.75), (1.25, 0.7, -0.15, 1.15, 0.95, 0.80), (-1.35, -0.5, -0.15, 1.15, 1.2, 0.72), (-0.4, 1.2, -0.2, 1.15, 0.85, 0.68), (0.7, -1.2, -0.2, 1.05, 0.75, 0.62)], 0.55, [(0.30, 2.5), (0.15, 14)], 1.7, (6000, 1500, 300)),
    "reef_c": (3, 0.03, [(0, 0, -0.1, 0.95, 0.80, 0.90), (0.05, 0.0, 0.75, 0.62, 0.58, 0.9), (0.12, 0.05, 1.45, 0.98, 0.82, 0.55), (-0.4, 0.1, 1.55, 0.62, 0.70, 0.45)], 0.48, [(0.24, 4), (0.13, 22)], 1.7, (3600, 900, 200)),
    "vase_rock": (4, 0.09, None, 1.5, [(0.75, 0.12), (0.40, 0.9)], 3.4, (9000, 2600, 700)),
}


def wave(shape, size, cell, rng):
    """平滑的立體起伏，cell 為一個起伏的大小（公尺）。約在 -1 到 1。"""
    n = [max(4, int(np.ceil(s * size / cell)) + 3) for s in shape]
    grid = rng.standard_normal(n)
    at = np.meshgrid(*(np.arange(s) * size / cell + 1 for s in shape), indexing="ij")
    return map_coordinates(grid, at, order=2, mode="reflect") * 0.9


def body(name):
    """岩體的距離場（外正內負）與格子原點。"""
    seed, cell, lumps, lump, pits, _, _ = KINDS[name]
    rng = np.random.default_rng(seed)
    if lumps:
        k = np.array(lumps)
        low = np.array([(k[:, i] - k[:, 3 + i]).min() - 0.4 for i in range(2)] + [-0.8])
        high = np.array([(k[:, i] + k[:, 3 + i]).max() + 0.4 for i in range(3)])
    else:
        low, high = np.array([-5.8, -5.8, -1.2]), np.array([5.8, 5.8, 10.2])
    shape = np.ceil((high - low) / cell).astype(int)
    x, y, z = np.meshgrid(*(low[i] + cell * np.arange(shape[i]) for i in range(3)), indexing="ij")
    x = x + 0.22 * lump * wave(shape, cell, 1.6 * lump, rng)
    y = y + 0.22 * lump * wave(shape, cell, 1.6 * lump, rng)
    if lumps:
        far = np.full(shape, 9.0)
        for a, b, c, ra, rb, rc in lumps:
            one = (np.sqrt(((x - a) / ra) ** 2 + ((y - b) / rb) ** 2 + ((z - c) / rc) ** 2) - 1) * min(ra, rb, rc)
            h = np.clip(0.5 + 0.5 * (far - one) / 0.2, 0, 1)
            far = far * (1 - h) + one * h - 0.2 * h * (1 - h)
    else:
        r, h = np.array(VASE).T
        far = np.maximum((np.hypot(x, y) - np.interp(z, h, r, right=0)) * 0.72, z - 9.2)
    # 一團團圓鈍的岩塊，中間有縫
    dots = rng.uniform(low - lump, high + lump, (int(np.prod(high - low + 2 * lump) / (0.55 * lump) ** 3), 3))
    grid = np.stack(np.meshgrid(*(low[i] + cell * np.arange(shape[i]) for i in range(3)), indexing="ij"), axis=-1)
    band = np.abs(far) < 0.8 * lump
    two = cKDTree(dots).query(grid[band], k=2, workers=-1)[0]
    seam = np.zeros(shape)
    seam[band] = np.exp(-(((two[:, 1] - two[:, 0]) / (0.16 * lump)) ** 2))
    far = far + lump * (0.22 * seam + 0.10 * wave(shape, cell, 0.9 * lump, rng) + 0.05 * wave(shape, cell, 0.4 * lump, rng))
    smooth = far.copy()
    for radius, share in pits:
        i = np.nonzero(np.abs(far) < 1.6 * radius)
        dots = rng.uniform(low, high, (int(share * np.prod(high - low)), 3))
        away, which = cKDTree(dots).query(grid[i], workers=-1)
        cut = radius * (0.5 + 0.5 * np.modf(which * 0.61803)[0]) - away  # 每個洞大小不同
        far[i] = np.maximum(far[i], np.minimum(cut, smooth[i] + 0.7 * radius))  # 不會挖穿岩體
    return gaussian_filter(far, 0.7), low, cell


def skin_of(name):
    far, low, cell = body(name)
    v, f, _, _ = marching_cubes(np.pad(far, 1, constant_values=1.0), 0.0)
    v, f = largest(v - 1, f[:, ::-1])
    return v * cell + low, f


def solid(name, v, f):
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(v))
    mesh.vertices.foreach_set("co", np.asarray(v, "f4").ravel())
    mesh.loops.add(3 * len(f))
    mesh.loops.foreach_set("vertex_index", np.asarray(f, "i4").ravel())
    mesh.polygons.add(len(f))
    mesh.polygons.foreach_set("loop_start", np.arange(0, 3 * len(f), 3, dtype="i4"))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(f), bool))
    mesh.update(calc_edges=True)
    mesh.validate()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    return obj


def only(*some):
    bpy.ops.object.select_all(action="DESELECT")
    for o in some:
        o.select_set(True)
    bpy.context.view_layer.objects.active = some[-1]


def thinner(obj, name, count):
    out = obj.copy()
    out.data = obj.data.copy()
    out.name = out.data.name = name
    bpy.context.collection.objects.link(out)
    m = out.modifiers.new("d", "DECIMATE")
    m.ratio, m.use_collapse_triangulate = count / len(obj.data.polygons), True
    only(out)
    bpy.ops.object.modifier_apply(modifier="d")
    return out


def largest(v, f):
    """只留最大的一塊，去掉挖坑後浮在空中的碎屑。"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    e = np.vstack([f[:, :2], f[:, 1:]])
    _, tag = connected_components(coo_matrix((np.ones(len(e)), e.T), (len(v), len(v))), directed=False)
    keep = tag == np.bincount(tag).argmax()
    new = np.cumsum(keep) - 1
    return v[keep], new[f[keep[f[:, 0]]]]


def wrap(obj, span):
    """依表面朝向從三個方向貼圖。朝向先沿表面抹平，接縫才不會太碎。"""
    mesh = obj.data
    n = np.zeros(3 * len(mesh.vertices), "f4")
    mesh.vertices.foreach_get("normal", n)
    p = np.zeros(3 * len(mesh.vertices), "f4")
    mesh.vertices.foreach_get("co", p)
    corner = np.zeros(len(mesh.loops), "i4")
    mesh.loops.foreach_get("vertex_index", corner)
    n, p, f = n.reshape(-1, 3), p.reshape(-1, 3), corner.reshape(-1, 3)
    for _ in range(1):
        total = n.copy()
        for a, b in ((0, 1), (1, 2), (2, 0)):
            np.add.at(total, f[:, a], n[f[:, b]])
            np.add.at(total, f[:, b], n[f[:, a]])
        n = total / np.linalg.norm(total, axis=1)[:, None]
    axis = (np.abs(n[f].mean(1)) * (1, 1, 0.85)).argmax(1)
    own = np.cross(p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]])
    own /= np.maximum(np.linalg.norm(own, axis=1), 1e-9)[:, None]
    slant = np.abs(np.take_along_axis(own, axis[:, None], 1)[:, 0]) < 0.6  # 這個方向會把貼圖拉長，改用這片自己的朝向
    axis = np.where(slant, np.abs(own).argmax(1), axis)
    sign = np.where(np.take_along_axis(own, axis[:, None], 1)[:, 0] < 0, -1, 1)
    q = p[f] / span
    x, y, z = q[..., 0], q[..., 1], q[..., 2]
    s = sign[:, None]
    a = axis[:, None]
    u = np.where(a == 0, s * y + 0.37, np.where(a == 1, -s * x + 0.71, s * x))
    v = np.where(a == 2, y, z + np.where(a == 0, 0.0, 0.43))
    uv = mesh.uv_layers.new(name="UVMap")
    uv.data.foreach_set("uv", np.stack([u, v], axis=-1).astype("f4").ravel())


def rock(folder):
    """所有岩石共用的材質。"""
    skin = bpy.data.materials.new("M_Coral_Rock")
    skin.use_nodes = True
    t = skin.node_tree
    b = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Roughness"].default_value = 0.95
    colour, normal, relief = t.nodes.new("ShaderNodeTexImage"), t.nodes.new("ShaderNodeTexImage"), t.nodes.new("ShaderNodeNormalMap")
    colour.image, normal.image = bpy.data.images.load(str(folder / "coral_color.jpg")), bpy.data.images.load(str(folder / "coral_normal.jpg"))
    normal.image.colorspace_settings.name = "Non-Color"
    t.links.new(colour.outputs[0], b.inputs["Base Color"])
    t.links.new(normal.outputs[0], relief.inputs["Color"])
    t.links.new(relief.outputs[0], b.inputs["Normal"])
    return skin


def make(name, out):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    span, counts = KINDS[name][5:]
    skin, whole = rock(out), solid("whole", *skin_of(name))
    for i, count in enumerate(counts):
        obj = thinner(whole, f"{name}_lod{i}", count)
        obj.data.materials.append(skin)
        wrap(obj, span)
        only(obj)
        bpy.ops.export_scene.gltf(filepath=str(out / f"{obj.name}.glb"), use_selection=True, export_format="GLB", export_yup=True, export_image_format="AUTO")
        box = np.array(obj.bound_box)
        print(obj.name, len(obj.data.polygons), "三角形", box.min(0).round(2), box.max(0).round(2), flush=True)


if __name__ == "__main__":
    folder = Path(sys.argv[1]).resolve() / VERSION
    folder.mkdir(parents=True, exist_ok=True)
    for title in sys.argv[2:] or KINDS:
        make(title, folder)
