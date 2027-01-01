"""獨立檢查交付的紅綠燈 GLB，只用 Python 標準函式庫，不需要 Blender。"""

import hashlib
import json
import math
import struct
import sys
from pathlib import Path

COLORS = ("Red", "Yellow", "Green")
SHARED = {"M_SignalPole", "M_SignalBody", "M_SignalBase"}
# 每支桿的燈：編號、型式、燈面方位角（由北順時針）
HEADS = {
    "signal_a": {"A1": ("horizontal", 195), "A2": ("horizontal", 15), "A3": ("vertical", 230)},
    "signal_b": {"B1": ("horizontal", 22), "B2": ("vertical", 95)},
    "signal_c": {"C1": ("horizontal", 22), "C2": ("horizontal", 202), "C3": ("horizontal", 290), "C4": ("vertical", 200)},
    "signal_d": {"D1": ("horizontal", 35)},
}
MAX_TRIANGLES = (4500, 1300, 300)
# 燈箱底部離地範圍，公尺。道路交通標誌標線號誌設置規則第 220 條
BOTTOM = {"horizontal": (4.6, 5.6), "vertical": (2.4, 4.6)}


def read_glb(path):
    data = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", data)
    if magic != b"glTF" or version != 2 or length != len(data):
        raise ValueError("不是完整的 GLB 2.0")
    size, kind = struct.unpack_from("<I4s", data, 12)
    if kind != b"JSON":
        raise ValueError("缺少 JSON 區塊")
    return json.loads(data[20 : 20 + size]), data[28 + size :]


def values(doc, blob, index, width, code="f"):
    a = doc["accessors"][index]
    view = doc["bufferViews"][a["bufferView"]]
    if code == "f" and a["componentType"] != 5126:
        raise ValueError("座標應為 Float32")
    if code != "f":
        code = {5121: "B", 5123: "H", 5125: "I"}[a["componentType"]]
    start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
    step = view.get("byteStride", width * struct.calcsize(code))
    return [struct.unpack_from(f"<{width}{code}", blob, start + i * step) for i in range(a["count"])]


def outward(points, normals, faces):
    """面的繞行方向與法線一致的比例。"""
    good = total = 0
    for i in range(0, len(faces), 3):
        a, b, c = (points[k] for k in faces[i : i + 3])
        u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        if sum(x * x for x in n) < 1e-16:
            continue
        total += 1
        good += sum(n[k] * normals[faces[i]][k] for k in range(3)) > 0
    return good / max(total, 1)


def lens_names(code):
    return [f"M_Signal_{code}_{color}" for color in COLORS]


def check_head(parts, code, kind, azimuth):
    """檢查一組燈的燈面尺寸、朝向、燈序與離地高度。"""
    errors, centres = [], []
    a = math.radians(azimuth)
    facing = (math.sin(a), 0, -math.cos(a))
    right = (-math.cos(a), 0, -math.sin(a))  # 面對燈的人的右手邊
    along = lambda v, axis: sum(x * y for x, y in zip(v, axis))
    for cell, name in enumerate(lens_names(code)):
        points, normals, uvs = parts[name]
        for axis in (right, (0, 1, 0)):
            spread = [along(q, axis) for q in points]
            if not 0.27 <= max(spread) - min(spread) <= 0.301:
                errors.append(f"{name} 的燈面直徑不是 30 cm")
        if min(along(n, facing) for n in normals) < 0.9:
            errors.append(f"{name} 的燈面不朝方位角 {azimuth}")
        if not all(cell / 4 <= u <= (cell + 1) / 4 for u, _ in uvs):
            errors.append(f"{name} 的 UV 不在對應色格")
        centres.append([(min(q[k] for q in points) + max(q[k] for q in points)) / 2 for k in range(3)])
    order = [along(c, right) if kind == "horizontal" else -c[1] for c in centres]
    if order != sorted(order):
        errors.append(f"{code} 燈序不是紅黃綠")
    middle = centres[1]
    body = [q[1] for q in parts["M_SignalBody"][0] if math.hypot(q[0] - middle[0], q[2] - middle[2]) < 0.9]
    least, most = BOTTOM[kind]
    if not body or not least <= min(body) <= most:
        errors.append(f"{code} 燈箱底部高度不在 {least}–{most} m")
    return errors


def check_glb(path, item, lod, heads):
    """回傳錯誤清單與頂部高度。座標為 X 東、Y 上、−Z 北。"""
    errors = []
    doc, blob = read_glb(path)
    for node in doc["nodes"]:
        if any(k in node for k in ("scale", "rotation", "translation", "matrix")):
            errors.append("節點帶有未套用的變換")
    if any("uri" in x for x in doc.get("images", []) + doc["buffers"]):
        errors.append("含外部檔案連結")
    parts, triangles = {}, 0
    for part in doc["meshes"][0]["primitives"]:
        points = values(doc, blob, part["attributes"]["POSITION"], 3)
        normals = values(doc, blob, part["attributes"]["NORMAL"], 3)
        uvs = values(doc, blob, part["attributes"]["TEXCOORD_0"], 2)
        faces = [x[0] for x in values(doc, blob, part["indices"], 1, "index")]
        name = doc["materials"][part["material"]]["name"]
        parts[name] = points, normals, uvs
        triangles += len(faces) // 3
        if any(x != x or abs(x) > 1000 for row in (*points, *normals, *uvs) for x in row):
            errors.append(f"{name} 的座標、法線或 UV 含無效值")
        if any(abs(sum(x * x for x in n) - 1) > 0.01 for n in normals):
            errors.append(f"{name} 的法線長度不是 1")
        if (ratio := outward(points, normals, faces)) < 0.97:
            errors.append(f"{name} 只有 {ratio:.0%} 的面與法線同向")
    if triangles != item["triangles"] or triangles > MAX_TRIANGLES[lod]:
        errors.append(f"三角形數 {triangles} 不符或超過上限 {MAX_TRIANGLES[lod]}")
    expected = SHARED | {n for code in heads for n in lens_names(code)}
    if set(parts) != expected:
        return errors + [f"材質不符：{sorted(set(parts) ^ expected)}"], None
    for code, (kind, azimuth) in heads.items():
        errors += check_head(parts, code, kind, azimuth)
    every = [p for points, _, _ in parts.values() for p in points]
    if not -0.31 <= min(p[1] for p in every) <= -0.25:
        errors.append("基座埋深不是 0.3 m")
    return errors, max(p[1] for p in every)


def check(folder):
    errors, listed = [], {"signals.json"}
    manifest = json.loads((folder / "signals.json").read_text(encoding="utf-8"))
    if [a["asset"] for a in manifest["assets"]] != list(HEADS):
        return ["signals.json 的素材清單不符"]
    for asset in manifest["assets"]:
        name, tops, counts = asset["asset"], [], []
        expected = [(c, k, z, lens_names(c)) for c, (k, z) in HEADS[name].items()]
        if [(h["id"], h["type"], h["azimuth_deg"], h["lens_materials"]) for h in asset["heads"]] != expected:
            errors.append(f"{name}：signals.json 的燈具清單不符")
        for lod, item in enumerate(asset["lods"][:3]):
            path = folder / item["path"]
            listed.add(item["path"])
            counts.append(item["triangles"])
            if not path.is_file():
                errors.append(f"{item['path']}：檔案不存在")
                continue
            if path.stat().st_size != item["bytes"] or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                errors.append(f"{item['path']}：大小或 SHA-256 不符")
                continue
            try:
                found, top = check_glb(path, item, lod, HEADS[name])
            except (ValueError, KeyError, IndexError, struct.error) as error:
                found, top = [f"無法讀取 {error!r}"], None
            errors += [f"{item['path']}：{e}" for e in found]
            if top is not None:
                tops.append(top)
        if len(asset["lods"]) != 3 or counts != sorted(counts, reverse=True):
            errors.append(f"{name}：應有 3 級 LOD 且面數遞減")
        if tops and max(tops) - min(tops) > 0.2:
            errors.append(f"{name}：各 LOD 高度差超過 0.2 m")
    extra = {p.name for p in folder.iterdir()} - listed
    if extra:
        errors.append(f"未登錄的檔案：{sorted(extra)}")
    return errors


def main():
    try:
        errors = check(Path(sys.argv[1]))
    except (OSError, KeyError, ValueError) as error:
        errors = [f"無法讀取：{error!r}"]
    for e in errors:
        print("錯誤：", e)
    print("紅綠燈素材檢查", "失敗" if errors else "通過")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
