"""汽車的駕駛座：把 Epic City Sample Vehicles 的休旅車切出前座看得到的部分，補上會動的時速表、方向盤上的手與三面後照鏡。

    python tools/Game/cockpit.py --blender <blender.exe> <精細版 glb 資料夾> <轉好的素材>

精細版由 Unreal 關掉 Nanite 後匯出（<編號>_body.glb 與 info.json），模型只能用在 Unreal 做的作品，不放進儲存庫。
輸出 cabin、cabin_wheel、cabin_needle、cabin_glass、cabin_arms 與 cabin.json，座標同 bike.py：右、上、前，由駕駛的眼睛起算。
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

CAR = "05"
EYE = np.array([-0.12, 0.41, 1.42])  # 駕駛的眼睛，車子座標：前、左、上（公尺），原點在車子正中間的地面
SINK, SMALL = np.array([0.0, 0.0, -0.055]), 0.95  # 方向盤調低並略為縮小，才看得到整個儀表
PANEL = np.array([0.662, 0.405, 1.170])  # 儀表凹槽的中央
HOUR = 62.0  # 雙手離方向盤正上方幾度
ZERO, SPREAD = 225.0, 1.5  # 時速 0 的角度與每公里轉幾度
CABIN, SEAT, LINER = ("M_Bike_Cabin", (0.040, 0.041, 0.044, 1.0), 0.72), ("M_Bike_Seat", (0.085, 0.074, 0.062, 1.0), 0.88), ("M_Bike_Liner", (0.26, 0.25, 0.23, 1.0), 0.92)
DROP = "undercar", "engine", "licensePlate", "caliper"


def local(p):
    """車子座標轉成右、上、前。"""
    p = np.asarray(p, float)
    return np.stack([-(p[..., 1] - EYE[1]), p[..., 2] - EYE[2], p[..., 0] - EYE[0]], axis=-1)


def turn(v):
    v = np.asarray(v, float)
    return np.stack([-v[..., 1], v[..., 2], v[..., 0]], axis=-1)


def pieces(v, f):
    """相連的零件編號，每個面一個。"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    _, w = np.unique(np.round(v, 5), axis=0, return_inverse=True)
    g = w.ravel()[f]
    a, b = np.r_[g[:, 0], g[:, 1]], np.r_[g[:, 1], g[:, 2]]
    return connected_components(coo_matrix((np.ones(len(a)), (a, b)), (g.max() + 1,) * 2))[1][g[:, 0]]


def pack(name, rows):
    """rows 為 (外觀, 點, 法線, 面)。一塊最多 65535 點，多的自動分開。"""
    from tir_gis import glb

    out = []
    for (material, colour, rough), p, n, f in rows:
        for k in range(0, len(f), 20000):
            used, index = np.unique(f[k : k + 20000], return_inverse=True)
            index = index.reshape(-1, 3)
            q, m = p[used] * [1, 1, -1], n[used] * [1, 1, -1]
            back = (np.cross(q[index[:, 1]] - q[index[:, 0]], q[index[:, 2]] - q[index[:, 0]]) * m[index].sum(axis=1)).sum(axis=1) < 0
            index[back] = index[back][:, ::-1]
            out.append(glb.Part(material, colour, q.astype("<f4"), m.astype("<f4"), None, index.reshape(-1).astype("<u2"), rough))
    return glb.pack(name, out)


def rows_of(model):
    """bike.Model 的內容。"""
    return [(look, p, n, f) for look, items in model.parts.items() for p, n, f in items]


def frame(points):
    """一片大致平的零件：中心、朝駕駛的法線。"""
    middle = (points.min(axis=0) + points.max(axis=0)) / 2
    normal = np.linalg.svd(points - points.mean(axis=0), full_matrices=False)[2][2]
    return middle, normal * (-1 if normal[2] > 0 else 1)


def mirror_of(p, normal):
    """鏡面中心、往外與往上的方向與半寬，單位公分，前、右、上。左邊的以對稱到右邊的數字表示。"""
    side = -1 if (p[:, 0].min() + p[:, 0].max()) < 0 else 1
    p, normal = p * [side, 1, 1], normal * [side, 1, 1]
    across = np.array([1.0, 0, 0]) - normal * normal[0]
    across /= np.linalg.norm(across)
    rise = np.cross(normal, across)
    rise *= np.sign(rise[1])
    flat = np.stack([(p - p[0]) @ across, (p - p[0]) @ rise], axis=1)
    shift = (flat.min(axis=0) + flat.max(axis=0)) / 2
    spot = p[0] + across * shift[0] + rise * shift[1]
    return [round(float(x), 4) for x in (*(spot[[2, 0, 1]] * 100), *across[[2, 0, 1]], *rise[[2, 0, 1]], np.ptp(flat[:, 0]) / 2 * 100)]


def hold(data: bytes, grip: list, middle, normal, radius: float) -> bytes:
    """把握著龍頭的雙手移到方向盤上：握把的軸線對到輪圈的切線，手背維持朝外。直接改寫 glb 裡的點。"""
    size = int.from_bytes(data[12:16], "little")
    info, body = json.loads(data[20 : 20 + size]), bytearray(data[28 + size :])
    up = np.array([0, 1.0, 0]) - normal * normal[1]
    up /= np.linalg.norm(up)
    right = np.array([1.0, 0, 0])
    a, b = (np.array(x, float) for x in grip)

    def pose(side):
        flip, h = np.array([side, 1, 1]), np.radians(HOUR)
        along = (b - a) * flip
        along /= np.linalg.norm(along)
        back = np.array([0, 0, -1.0]) + along * along[2]
        back /= np.linalg.norm(back)
        to = side * np.cos(h) * right - np.sin(h) * up
        spot = middle + radius * (side * np.sin(h) * right + np.cos(h) * up)
        turned = np.stack([to, normal, np.cross(to, normal)], axis=1) @ np.stack([along, back, np.cross(along, back)], axis=1).T
        return turned, (a + b) / 2 * flip, spot

    poses = {s: pose(s) for s in (-1, 1)}
    for part in info["meshes"][0]["primitives"]:
        views = []
        for key in ("POSITION", "NORMAL"):
            box = info["accessors"][part["attributes"][key]]
            start = info["bufferViews"][box["bufferView"]].get("byteOffset", 0) + box.get("byteOffset", 0)
            views.append((box, np.frombuffer(body, "<f4", box["count"] * 3, start).reshape(-1, 3)))
        (box, p), (_, n) = views
        old, bend = p * [1.0, 1, -1], n * [1.0, 1, -1]
        for s, (m, at, spot) in poses.items():
            mine = old[:, 0] * s > 0
            p[mine] = ((old[mine] - at) @ m.T + spot) * [1, 1, -1]
            n[mine] = (bend[mine] @ m.T) * [1, 1, -1]
        box["min"], box["max"] = p.min(axis=0).tolist(), p.max(axis=0).tolist()
    head = json.dumps(info).encode()
    head += b" " * (-len(head) % 4)
    out = b"glTF" + (2).to_bytes(4, "little") + (28 + len(head) + len(body)).to_bytes(4, "little") + len(head).to_bytes(4, "little") + b"JSON" + head + len(body).to_bytes(4, "little") + b"BIN\0" + bytes(body)
    return out


def dials(model, needle):
    """兩個圓錶與中間的里程窗。左邊是時速，指針會動；右邊是轉速，固定在怠速上方。"""
    import bike

    r, gap = 0.050, 0.083
    circle = np.linspace(0, 2 * np.pi, 48, endpoint=False)
    ring = lambda x, k: (x + k * np.cos(circle), k * np.sin(circle))
    x = np.array([-0.150, 0.150, 0.150, -0.150])
    model.flat(bike.BLACK, bike.face(x, np.array([-0.054, -0.054, 0.054, 0.054]), 0), bike.OUT)
    for side, most, step, small in ((-1, 180, 20, 10), (1, 8, 1, 0.5)):
        middle = side * gap
        model.flat(bike.STEEL, bike.face(*ring(middle, r), 0.0010), bike.OUT)
        model.flat(bike.BLACK, bike.face(*ring(middle, r * 0.965), 0.0014), bike.OUT)
        for k in np.arange(0, most + small / 2, small):
            a = np.radians(ZERO - k / most * 270)
            d, big = np.array([np.cos(a), np.sin(a)]), abs(k / step - round(k / step)) < 0.01
            hot = side > 0 and k >= 6.5
            bike.line(model, bike.HOT if hot else bike.LIT if big else bike.RING, [middle, 0] + d * r * (0.80 if big else 0.86), [middle, 0] + d * r * 0.93, r * (0.035 if big else 0.018), 0.0022)
            if big and (side > 0 or k % 40 == 0):
                bike.text(model, bike.HOT if hot else bike.LIT, str(round(k)), np.array([middle, 0]) + d * r * 0.60, r * 0.17, 0.0024, 0.8)
    a = np.radians(ZERO - 1.6 / 8 * 270)
    d = np.array([np.cos(a), np.sin(a)])
    bike.line(model, bike.HAND, [gap, 0] - d * r * 0.12, [gap, 0] + d * r * 0.80, r * 0.035, 0.0034)
    model.flat(bike.LCD, bike.face(np.array([-0.022, 0.022, 0.022, -0.022]), np.array([-0.030, -0.030, -0.014, -0.014]), 0.0014), bike.OUT)
    bike.text(model, bike.BLACK, "2206", np.array([0.0, -0.022]), 0.009, 0.0020, 0.7)
    for side in (-1, 1):  # 方向燈
        x, y = np.array([(0.012, 0), (0.005, 0.006), (0.005, -0.006)][::side]).T
        model.flat(bike.GREEN, bike.face(side * x + side * 0.006, 0.036 + y, 0.0016), bike.OUT)
    x, y = np.array([(-0.007, -0.004), (0.007, -0.004), (0.007, 0.004), (-0.007, 0.004)]).T
    model.flat(bike.HIGH, bike.face(x, 0.018 + y, 0.0016), bike.OUT)
    for x in (gap, None):  # 錶心
        to = model if x else needle
        p = bike.face(*ring(x or 0, r * 0.09), 0.0044)
        to.flat(bike.BLACK, p if x else p - bike.CENTRE, bike.OUT)
    a = np.radians(ZERO)
    d, side = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    q = np.array([d * k + side * w for k, w in ((-0.14, -0.025), (-0.14, 0.025), (0.84, 0.010), (0.84, -0.010))]) * r
    needle.flat(bike.HAND, np.outer(q[:, 0], bike.RIGHT) + np.outer(q[:, 1], bike.UP) + bike.OUT * 0.0036, bike.OUT)
    return -gap


def run(blender: Path, source: Path, ready: Path):
    import bike

    work = source / f"{CAR}.npz"
    subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", Path(__file__).resolve()], env=os.environ | {"TIR_COCKPIT": str(source.resolve())}, check=True, stdout=subprocess.DEVNULL)
    d = np.load(work)
    v, f, n, names = d["v"], d["f"], d["n"], d["names"]
    kind, part = names[d["k"]], pieces(v, f)
    order = np.argsort(part, kind="stable")
    starts = np.flatnonzero(np.diff(part[order], prepend=-1))
    low, high = np.zeros((part.max() + 1, 3)), np.zeros((part.max() + 1, 3))
    corner = v[f[order]]
    low[part[order][starts]] = np.minimum.reduceat(corner.min(axis=1), starts)
    high[part[order][starts]] = np.maximum.reduceat(corner.max(axis=1), starts)
    low, high = low[part], high[part]  # 每個面所屬零件的範圍
    c = v[f].mean(axis=1)
    normal = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    normal *= np.sign((normal * n[f].sum(axis=1)).sum(axis=1))[:, None]
    inner = kind == "interior"
    whole = lambda lo, hi: (low >= np.array(lo) - 0.02).all(axis=1) & (high <= np.array(hi) + 0.02).all(axis=1)

    wheel = inner & whole((0.40, 0.23, 0.90), (0.53, 0.59, 1.24)) & (high[:, 2] - low[:, 2] > 0.3)
    glass = kind == "mirror"
    seen = ((EYE - c) * normal).sum(axis=1) > -0.02 * np.linalg.norm(normal, axis=1)
    keep = seen & ~np.isin(kind, DROP) & ~wheel & ~glass & (c[:, 0] > EYE[0] - 0.05) & (c[:, 2] > 0.5)
    keep &= ~(inner & (high[:, 0] < 0.2) & (low[:, 0] < -0.2))  # 椅背與後方的柱子
    keep |= (kind == "carPaint") & (c[:, 2] > 1.5)  # 車頂要擋太陽
    roof = inner & (low[:, 2] > 1.3) | inner & (high[:, 2] > 1.5)
    soft = inner & (high[:, 2] < 0.80) & (high[:, 0] < 0.6)
    look = np.full(len(f), 0)
    looks = [bike.BLACK, CABIN, SEAT, LINER, bike.WHITE, bike.RUBBER, bike.STEEL]
    for test, k in ((inner, 1), (soft, 2), (roof, 3), (kind == "carPaint", 4), (np.isin(kind, ("plastic_matte", "rubber_smooth")), 5), (np.isin(kind, ("metal_chrome", "light", "glass")), 6)):
        look[test] = k
    look[(kind == "carPaint") & ((c[:, 0] < 0.95) & (np.abs(c[:, 1]) < 0.84) | (c[:, 0] < 1.3) & (c[:, 2] < 0.95))] = 1  # 車內側的車漆改成內裝的顏色
    p, m = local(v), turn(n)
    rows = [(looks[k], p, m, f[keep & (look == k)]) for k in range(len(looks)) if (keep & (look == k)).any()]

    # 方向盤：由輪圈量出中心與轉軸
    q = p[np.unique(f[wheel])]
    axis = np.linalg.svd(q - q.mean(axis=0), full_matrices=False)[2][2]
    axis *= -np.sign(axis[2])
    middle = (q.min(axis=0) + q.max(axis=0)) / 2
    out = q - middle
    reach = np.linalg.norm(out - np.outer(out @ axis, axis), axis=1)
    ring = reach > reach.max() - 0.035
    middle = middle + axis * np.median((out @ axis)[ring])
    radius = float(reach.max() - 0.014) * SMALL
    spot = middle + turn(SINK)
    rows_wheel = [(bike.BLACK, (p - middle) * SMALL + spot, m, f[wheel])]

    model, needle = bike.Model(), bike.Model()
    bike.CENTRE, bike.RIGHT, bike.UP, bike.OUT = local(PANEL), np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), np.array([0, 0, -1.0])
    at = dials(model, needle)
    pivot = bike.face(at, 0, 0)

    mirrors, rows_glass = [], []
    for group in np.unique(part[glass]):
        faces = f[glass & (part == group)]
        flat = np.cross(p[faces[:, 1]] - p[faces[:, 0]], p[faces[:, 2]] - p[faces[:, 0]])
        flat *= np.sign((flat * m[faces].sum(axis=1)).sum(axis=1))[:, None]
        faces = faces[flat[:, 2] < -0.6 * np.linalg.norm(flat, axis=1)]
        points = p[np.unique(faces)]
        _, facing = frame(points)
        mirrors.append(mirror_of(points, facing))
        rows_glass.append(((f"M_Bike_Glass{len(mirrors)}", *bike.GLASS[1:]), p, np.broadcast_to(facing, p.shape), faces))

    info = json.loads((ready / "bike.json").read_text())
    files = {"cabin": pack("cabin", rows + rows_of(model)), "cabin_wheel": pack("cabin_wheel", rows_wheel), "cabin_needle": pack("cabin_needle", rows_of(needle)), "cabin_glass": pack("cabin_glass", rows_glass),
             "cabin_arms": hold((ready / "bike_arms.glb").read_bytes(), info["grip"], spot, axis, radius)}
    for name, data in files.items():
        (ready / f"{name}.glb").write_bytes(data)
    cm = lambda x: [round(float(y), 3) for y in (np.asarray(x)[[2, 0, 1]] * 100)]
    unit = lambda x: [round(float(y), 5) for y in np.asarray(x)[[2, 0, 1]]]
    data = {"name": "汽車", "mesh": "cabin", "car": True, "eye_cm": [round(-EYE[1] * 100, 1), round(EYE[2] * 100, 1)], "dial_cm": [*cm(pivot), *unit(bike.OUT), SPREAD], "steer_cm": [*cm(spot), *unit(axis)], "mirrors_cm": mirrors, "lamp_cm": [round((2.25 - EYE[0]) * 100), 72]}
    (ready / "cabin.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    print(data, {k: len(x) // 1024 for k, x in files.items()}, {r[0][0]: len(r[3]) for r in rows}, "輪圈半徑", round(radius, 3))


def make(source: Path):
    """在 Blender 內執行：讀出點、法線與材質名稱。"""
    import bpy

    slots = next(v for k, v in json.loads((source / "info.json").read_text()).items() if k.startswith(CAR))["slots"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(source / f"{CAR}_body.glb"))
    o = max((x for x in bpy.data.objects if x.type == "MESH"), key=lambda x: len(x.data.polygons))
    mesh = o.data
    mesh.calc_loop_triangles()
    turned = np.array(o.matrix_world)[:3, :3]

    def get(items, key, count, kind=float):
        out = np.empty(len(items) * count, kind)
        items.foreach_get(key, out)
        return out.reshape(-1, count)

    corner = get(mesh.loops, "vertex_index", 1, int).ravel()
    normal = np.zeros((len(mesh.vertices), 3))
    np.add.at(normal, corner, get(mesh.corner_normals, "vector", 3))
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-9)[:, None]
    np.savez(source / f"{CAR}.npz", v=get(mesh.vertices, "co", 3) @ turned.T, n=normal @ turned.T, f=get(mesh.loop_triangles, "vertices", 3, int),
             k=get(mesh.loop_triangles, "material_index", 1, int).ravel(), names=np.array([slots.get(x.name.split(".")[0], x.name).removeprefix("veh_") for x in mesh.materials]))


if __name__ == "__main__":
    if "TIR_COCKPIT" in os.environ:
        make(Path(os.environ["TIR_COCKPIT"]))
        sys.exit()
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--blender", type=Path, required=True)
    a.add_argument("source", type=Path)
    a.add_argument("ready", type=Path)
    x = a.parse_args()
    run(x.blender, x.source, x.ready)
