"""獨立檢查交付的植物 GLB，只用 Python 標準函式庫，不需要 Blender。"""

import hashlib
import json
import struct
import sys
from pathlib import Path

# 樹高（含樹冠）與寬度的合理範圍，公尺
SIZE = {"areca_a": ((11.5, 14.5), 5), "areca_b": ((9, 12), 5), "areca_c": ((5.5, 8), 5),
        "tea_row": ((0.75, 1.15), 2.6), "tea_bush": ((0.75, 1.15), 1.8)}
MAX_TRIANGLES = (16000, 2500, 250)


def read_glb(path):
    data = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", data)
    if magic != b"glTF" or version != 2 or length != len(data):
        raise ValueError("不是完整的 GLB 2.0")
    size, kind = struct.unpack_from("<I4s", data, 12)
    if kind != b"JSON":
        raise ValueError("缺少 JSON 區塊")
    return json.loads(data[20 : 20 + size]), data[28 + size :]


def floats(doc, blob, index, width):
    a = doc["accessors"][index]
    if a["componentType"] != 5126:
        raise ValueError("座標應為 Float32")
    view = doc["bufferViews"][a["bufferView"]]
    start = view.get("byteOffset", 0) + a.get("byteOffset", 0)
    step = view.get("byteStride", width * 4)
    return [struct.unpack_from(f"<{width}f", blob, start + i * step) for i in range(a["count"])]


def indices(doc, blob, index):
    a = doc["accessors"][index]
    view = doc["bufferViews"][a["bufferView"]]
    code = {5121: "B", 5123: "H", 5125: "I"}[a["componentType"]]
    return struct.unpack_from(f"<{a['count']}{code}", blob, view.get("byteOffset", 0) + a.get("byteOffset", 0))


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


def check(folder):
    errors, bounds = [], {}
    manifest = json.loads((folder / "plants.json").read_text(encoding="utf-8"))
    if {a["asset"] for a in manifest["assets"]} != set(SIZE):
        errors.append("plants.json 的素材清單不符")
    listed = {"plants.json"}
    for asset in manifest["assets"]:
        name = asset["asset"]
        counts = []
        for lod, item in enumerate(asset["lods"]):
            path = folder / item["path"]
            listed.add(item["path"])
            say = lambda text: errors.append(f"{item['path']}：{text}")
            if not path.is_file():
                say("檔案不存在")
                continue
            if path.stat().st_size != item["bytes"] or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                say("大小或 SHA-256 不符")
                continue
            try:
                doc, blob = read_glb(path)
            except (ValueError, struct.error) as error:
                say(str(error))
                continue
            for node in doc["nodes"]:
                if any(k in node for k in ("scale", "rotation", "translation", "matrix")):
                    say("節點帶有未套用的變換")
            if any("uri" in x for x in doc.get("images", []) + doc["buffers"]):
                say("含外部檔案連結")
            triangles, low, high = 0, [9e9] * 3, [-9e9] * 3
            for part in doc["meshes"][0]["primitives"]:
                points = floats(doc, blob, part["attributes"]["POSITION"], 3)
                normals = floats(doc, blob, part["attributes"]["NORMAL"], 3)
                uvs = floats(doc, blob, part["attributes"]["TEXCOORD_0"], 2)
                faces = indices(doc, blob, part["indices"])
                triangles += len(faces) // 3
                for row in (*points, *normals, *uvs):
                    if any(x != x or abs(x) > 1000 for x in row):
                        say("座標、法線或 UV 含無效值")
                        break
                if any(abs(sum(x * x for x in n) - 1) > 0.01 for n in normals):
                    say("法線長度不是 1")
                if (ratio := outward(points, normals, faces)) < 0.97:
                    say(f"只有 {ratio:.0%} 的面與法線同向")
                low = [min(low[k], *(q[k] for q in points)) for k in range(3)]
                high = [max(high[k], *(q[k] for q in points)) for k in range(3)]
            if triangles != item["triangles"] or triangles > MAX_TRIANGLES[lod]:
                say(f"三角形數 {triangles} 不符或超過上限 {MAX_TRIANGLES[lod]}")
            counts.append(triangles)
            (least, most), width = SIZE[name]
            if not least <= high[1] <= most:
                say(f"高度 {high[1]:.2f} m 不在 {least}–{most} m")
            if max(high[0] - low[0], high[2] - low[2]) > width:
                say("寬度過大")
            if not -0.3 <= low[1] <= 0.35:
                say(f"底部高度 {low[1]:.2f} m 不合理")
            bounds[name, lod] = low, high
        if len(asset["lods"]) != 3 or counts != sorted(counts, reverse=True):
            errors.append(f"{name}：應有 3 級 LOD 且面數遞減")
        for lod in (1, 2):
            if (name, 0) in bounds and (name, lod) in bounds:
                gap = abs(bounds[name, 0][1][1] - bounds[name, lod][1][1])
                if gap > 0.03 * bounds[name, 0][1][1] + 0.12:
                    errors.append(f"{name} LOD{lod}：頂部與 LOD0 差 {gap:.2f} m")
    extra = {p.name for p in folder.iterdir()} - listed
    if extra:
        errors.append(f"未登錄的檔案：{sorted(extra)}")
    return errors, bounds


def main():
    folder = Path(sys.argv[1])
    try:
        errors, bounds = check(folder)
    except (OSError, KeyError, ValueError) as error:
        errors, bounds = [f"無法讀取：{error!r}"], {}
    for (name, lod), (low, high) in bounds.items():
        print(f"{name} LOD{lod} 高 {high[1]:.2f} m 寬 {high[0] - low[0]:.2f} × {high[2] - low[2]:.2f} m")
    for e in errors:
        print("錯誤：", e)
    print("植物素材檢查", "失敗" if errors else "通過")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
