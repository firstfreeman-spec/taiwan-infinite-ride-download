"""獨立檢查交付的房屋 GLB，只用 Python 標準函式庫，不需要 Blender。"""

import hashlib
import importlib.util
import json
import struct
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("plant_verify", Path(__file__).resolve().parents[1] / "plants" / "verify.py")
glb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(glb)

# 東西寬、南北深（含陽台與屋簷）與總高的合理範圍，公尺
SIZE = {"townhouse_a": ((4.5, 5.6), (13, 14), (14, 15.5)), "townhouse_b": ((7.2, 8.4), (11, 12.2), (9.5, 10.5)),
        "metal_a": ((9, 10.2), (13.5, 15), (5.9, 6.4)), "metal_b": ((6, 7.2), (5.5, 6.2), (3.5, 4))}
MAX_TRIANGLES = (6000, 2000, 300)


def measure(path):
    """回傳三角形數、低點、高點與問題。軸向為東、上、南。"""
    doc, blob = glb.read_glb(path)
    errors, triangles, low, high = [], 0, [9e9] * 3, [-9e9] * 3
    if any(k in node for node in doc["nodes"] for k in ("scale", "rotation", "translation", "matrix")):
        errors.append("節點帶有未套用的變換")
    if any("uri" in x for x in doc.get("images", []) + doc["buffers"]):
        errors.append("含外部檔案連結")
    for part in doc["meshes"][0]["primitives"]:
        points = glb.floats(doc, blob, part["attributes"]["POSITION"], 3)
        normals = glb.floats(doc, blob, part["attributes"]["NORMAL"], 3)
        uvs = glb.floats(doc, blob, part["attributes"]["TEXCOORD_0"], 2)
        faces = glb.indices(doc, blob, part["indices"])
        triangles += len(faces) // 3
        if any(x != x or abs(x) > 1000 for row in (*points, *normals, *uvs) for x in row):
            errors.append("座標、法線或 UV 含無效值")
        if any(abs(sum(x * x for x in n) - 1) > 0.01 for n in normals):
            errors.append("法線長度不是 1")
        if glb.outward(points, normals, faces) < 0.995:
            errors.append("有面與法線反向")
        low = [min(low[k], *(q[k] for q in points)) for k in range(3)]
        high = [max(high[k], *(q[k] for q in points)) for k in range(3)]
    return triangles, low, high, errors


def check(folder):
    errors, bounds = [], {}
    data = json.loads((folder / "houses.json").read_text(encoding="utf-8"))
    if {a["asset"] for a in data["assets"]} != set(SIZE):
        errors.append("houses.json 的素材清單不符")
    for key, text in (("license", "授權"), ("source", "來源"), ("represents", "不對應真實住戶的說明"), ("dimensions", "尺寸依據")):
        if not data.get(key):
            errors.append(f"houses.json 缺少{text}")
    listed = {"houses.json"}
    for asset in data["assets"]:
        name, counts = asset["asset"], []
        for lod, item in enumerate(asset["lods"]):
            path = folder / item["path"]
            listed.add(item["path"])
            if not path.is_file():
                errors.append(f"{item['path']}：檔案不存在")
                continue
            if path.stat().st_size != item["bytes"] or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                errors.append(f"{item['path']}：大小或 SHA-256 不符")
                continue
            try:
                triangles, low, high, found = measure(path)
            except (ValueError, struct.error) as error:
                errors.append(f"{item['path']}：{error}")
                continue
            errors += [f"{item['path']}：{x}" for x in found]
            if triangles != item["triangles"] or triangles > MAX_TRIANGLES[lod]:
                errors.append(f"{item['path']}：三角形數 {triangles} 不符或超過上限 {MAX_TRIANGLES[lod]}")
            counts.append(triangles)
            size = (high[0] - low[0], high[2] - low[2], high[1])
            for value, (least, most), label in zip(size, SIZE.get(name, ()), ("寬", "深", "高")):
                if not least <= value <= most:
                    errors.append(f"{item['path']}：{label} {value:.2f} m 不在 {least}–{most} m")
            if not -0.31 <= low[1] <= -0.29:
                errors.append(f"{item['path']}：基礎應埋入 0.3 m")
            bounds[name, lod] = low, high
        if len(asset["lods"]) != 3 or counts != sorted(counts, reverse=True):
            errors.append(f"{name}：應有 3 級 LOD 且面數遞減")
        for lod in (1, 2):
            if (name, 0) in bounds and (name, lod) in bounds:
                gap = max(abs(a - b) for p, q in zip(bounds[name, 0], bounds[name, lod]) for a, b in zip(p, q))
                if gap > 0.45:  # 鐵窗與冷氣室外機在遠景省略
                    errors.append(f"{name} LOD{lod}：外框與 LOD0 差 {gap:.2f} m")
        wide, deep = asset["footprint_m"]
        if not asset["collision"]:
            errors.append(f"{name}：沒有碰撞")
        for box in asset["collision"]:
            (e, n, h), (x, y, z) = box["center_enh"], box["size_enh"]
            if box["shape"] != "box" or min(x, y, z) <= 0 or abs(e) + x / 2 > wide / 2 + 0.01 or abs(n) + y / 2 > deep / 2 + 0.01 or abs(h - z / 2) > 0.01:
                errors.append(f"{name}：碰撞方塊超出建物或沒有落地")
    if extra := {p.name for p in folder.iterdir()} - listed:
        errors.append(f"未登錄的檔案：{sorted(extra)}")
    return errors, bounds


def main():
    try:
        errors, bounds = check(Path(sys.argv[1]))
    except (OSError, KeyError, ValueError) as error:
        errors, bounds = [f"無法讀取：{error!r}"], {}
    for (name, lod), (low, high) in bounds.items():
        print(f"{name} LOD{lod} 寬 {high[0] - low[0]:.2f} 深 {high[2] - low[2]:.2f} 高 {high[1]:.2f} m")
    for e in errors:
        print("錯誤：", e)
    print("房屋素材檢查", "失敗" if errors else "通過")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
