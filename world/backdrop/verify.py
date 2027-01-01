"""檢查交付的遠山：雜湊、面向、各層接縫，以及與實景區塊外緣是否密合。不需要來源圖資。

python world/backdrop/verify.py world/backdrop/0.1.0
"""

import hashlib
import json
import struct
import sys
from pathlib import Path

import numpy as np
import rasterio

TILES = Path(__file__).resolve().parents[1] / "tiles"
MAX_TRIANGLES = 400_000


def read(path):
    """回傳頂點（東、北、高）、法線與三角形。"""
    raw = path.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", raw)
    if magic != b"glTF" or version != 2 or length != len(raw):
        raise ValueError(f"{path.name} 不是完整的 GLB")
    size = struct.unpack_from("<I", raw, 12)[0]
    doc, start = json.loads(raw[20 : 20 + size]), 28 + size

    def get(k, kind, width):
        accessor = doc["accessors"][k]
        view = doc["bufferViews"][accessor["bufferView"]]
        return np.frombuffer(raw, kind, accessor["count"] * width, start + view["byteOffset"]).reshape(-1, width)

    part = doc["meshes"][0]["primitives"][0]
    turn = lambda v: np.column_stack([v[:, 0], -v[:, 2], v[:, 1]]).astype(float)
    place, normal = (turn(get(part["attributes"][k], "<f4", 3)) for k in ("POSITION", "NORMAL"))
    if any("uri" in x for x in doc["images"] + doc["buffers"]) or doc["nodes"][0].keys() - {"name", "mesh"}:
        raise ValueError(f"{path.name} 含外部連結或未套用的變換")
    return place, normal, get(part["indices"], "<u4", 1).reshape(-1, 3)


def check(folder, tiles=TILES):
    data = json.loads((folder / "backdrop.json").read_text("utf-8"))
    errors, listed, clouds, total = [], {"backdrop.json"}, [], 0
    for key in ("license", "source", "notes", "origin_enh"):
        if not data.get(key):
            errors.append(f"backdrop.json 缺少 {key}")
    if data.get("crs") != "EPSG:3826" or data.get("vertical_datum") != "TWVD2001":
        errors.append("座標或高程基準不符")
    for item in data["assets"]:
        path = folder / item["path"]
        listed.add(item["path"])
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            errors.append(f"{item['path']} 不存在或 SHA-256 不符")
            continue
        place, normal, faces = read(path)
        total += len(faces)
        if len(faces) != item["triangles"]:
            errors.append(f"{item['path']} 三角形數不符")
        if not (np.isfinite(place).all() and np.isfinite(normal).all()) or np.abs(np.linalg.norm(normal, axis=1) - 1).max() > 0.01:
            errors.append(f"{item['path']} 座標或法線無效")
            continue
        a, b, c = (place[faces[:, k]] for k in range(3))
        if (np.cross(b - a, c - a)[:, 2] <= 0).any():
            errors.append(f"{item['path']} 有面朝下或退化")
        clouds.append(place)
    if total > MAX_TRIANGLES:
        errors.append(f"三角形共 {total}，超過 {MAX_TRIANGLES}")
    if extra := {p.name for p in folder.iterdir()} - listed:
        errors.append(f"未登錄的檔案：{sorted(extra)}")
    report = {"triangles": total}
    if len(clouds) != len(data["assets"]):
        return errors, report

    points = np.vstack(clouds)
    worst = 0.0
    for lower, upper in zip(data["rings"], data["rings"][1:]):
        x0, y0, x1, y1 = lower["box"]
        for axis, value, low, high in ((0, x0, y0, y1), (0, x1, y0, y1), (1, y0, x0, x1), (1, y1, x0, x1)):
            on = points[(points[:, axis] == value) & (points[:, 1 - axis] >= low) & (points[:, 1 - axis] <= high)]
            coarse = on[on[:, 1 - axis] % upper["step_m"] == 0]
            order = np.unique(coarse[:, 1 - axis], return_index=True)[1]
            if len(order) != (high - low) // upper["step_m"] + 1 or len(np.unique(on[:, 1 - axis])) != (high - low) // lower["step_m"] + 1:
                errors.append(f"{lower['step_m']} m 層外框有缺口")
                continue
            line = np.interp(on[:, 1 - axis], coarse[order, 1 - axis], coarse[order, 2])
            worst = max(worst, float(np.abs(on[:, 2] - line).max()))
    report["ring_gap_m"] = round(worst, 4)
    if worst > 0.01:
        errors.append(f"各層接縫高差 {worst:.3f} m")

    x0, y0, x1, y1 = data["hole"]
    inside = (points[:, 0] > x0) & (points[:, 0] < x1) & (points[:, 1] > y0) & (points[:, 1] < y1)
    if inside.any():
        errors.append("遠山伸入實景區塊")
    worst = 0.0
    height = {tuple(p[:2].astype(int)): p[2] for p in points if (p[0] in (x0, x1) and y0 <= p[1] <= y1) or (p[1] in (y0, y1) and x0 <= p[0] <= x1)}
    for join in data["joins"]:
        _, e, n = join["tile_id"].split("_")
        west, south = int(e) * 1000 - data["origin_enh"][0], int(n) * 1000 - data["origin_enh"][1]
        with rasterio.open(tiles / join["tile_id"] / join["version"] / "terrain.tif") as source:
            z = source.read(1)[::-1]
        for k in range(1001):
            for c, r in ((k, 0), (k, 1000), (0, k), (1000, k)):
                p = (west + c, south + r)
                if p[0] in (x0, x1) or p[1] in (y0, y1):
                    worst = max(worst, abs(height.get(p, np.inf) - float(z[r, c])))
    report["tile_gap_m"] = round(worst, 4)
    if worst > 0.01:
        errors.append(f"與實景區塊外緣高差 {worst:.3f} m")
    return errors, report


if __name__ == "__main__":
    try:
        found, summary = check(Path(sys.argv[1]))
    except (OSError, KeyError, ValueError) as problem:
        found, summary = [f"無法讀取：{problem!r}"], {}
    print(json.dumps(summary))
    for line in found:
        print("錯誤：", line)
    print("遠山檢查", "失敗" if found else "通過")
    raise SystemExit(bool(found))
