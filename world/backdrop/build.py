"""由內政部 20 m DTM 產生舞鶴周圍遠山。

python world/backdrop/build.py <含 hualien 與 taitung 圖幅的資料夾> <輸出資料夾>
座標以 tw121_286_2594 西南角為原點，x 東、y 北，公尺。
"""

import hashlib
import json
import struct
import sys
import warnings
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import rasterio
import rasterio.errors
from rasterio.io import MemoryFile
from scipy.ndimage import gaussian_filter, map_coordinates

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "gis" / "src"))
from tir_gis import dtm  # noqa: E402

VERSION = "0.1.0"
ORIGIN = (286000, 2594000)
TILES = ("tw121_286_2594", "tw121_286_2595")
TILE_VERSION = "0.1.0"
STEP = 20
# 圖幅檔名與 SHA-256 依序串接後的摘要。來源改變即拒收
SOURCE_DIGEST = "0fc9a2b08c88da942321bacc77ce58cac2f811d8f2cb919aeef80e45e1428b50"
HOLE = (0, 0, 1000, 2000)  # 兩格 1 km 區塊，由實景套件負責
# (外框 x0, y0, x1, y1, 網格間距)。外框須對齊本層與下一層的間距
RINGS = (
    ("near", (-400, -400, 1400, 2400), 20),
    ("near", (-2000, -2000, 3040, 4000), 40),
    ("far", (-6080, -6080, 7040, 8000), 80),
    ("far", (-48000, -40000, 20000, 42080), 160),
)
MARGIN = 400
EXTENT = (-48000 - MARGIN, -40000 - MARGIN, 20000 + MARGIN, 42080 + MARGIN)
TEXTURE = 2048


def _load(path: Path):
    header, points = dtm.read_header(path), dtm.read_points(path.with_suffix(".grd"))
    place = points[:, :2] - ORIGIN
    inside = ((place >= EXTENT[:2]) & (place <= EXTENT[2:])).all(axis=1)
    if not inside.any():
        return None
    sums = [(p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in (path, path.with_suffix(".grd"))]
    index = ((place[inside] - EXTENT[:2]) // STEP).astype(int)
    return header, sums, index, points[inside, 2]


class Ground:
    """20 m 高程網格。沒有資料處為 NaN（海域與外縣市）。"""

    def __init__(self, raw: Path):
        shape = ((EXTENT[3] - EXTENT[1]) // STEP + 1, (EXTENT[2] - EXTENT[0]) // STEP + 1)
        self.z = np.full(shape, np.nan)
        self.sheets, total, worst = [], hashlib.sha256(), 0.0
        with Pool(4) as pool:
            for county in ("hualien", "taitung"):
                for found in pool.imap(_load, sorted((raw / county).glob("*.hdr")), 16):
                    if found is None:
                        continue
                    header, sums, index, height = found
                    old = self.z[index[:, 1], index[:, 0]]
                    both = np.isfinite(old)
                    if both.any():
                        worst = max(worst, float(np.abs(old - height)[both].max()))
                    self.z[index[:, 1], index[:, 0]] = height
                    self.sheets.append(f"{county}/{header.sheet}")
                    for name, digest in sums:
                        total.update(f"{county}/{name} {digest}\n".encode())
        if worst > 0.02:
            raise dtm.DtmError(f"圖幅重疊高差 {worst:.3f} m")
        self.digest = total.hexdigest()

    def at(self, x, y, step):
        """網格點高程。缺值時取鄰近半格內有效點的平均，仍沒有則為 NaN。"""
        c, r = (np.asarray(x) - EXTENT[0]) // STEP, (np.asarray(y) - EXTENT[1]) // STEP
        h = self.z[r, c].copy()
        reach, holes = step // STEP // 2, np.flatnonzero(np.isnan(h))
        for k in holes:
            part = self.z[r[k] - reach : r[k] + reach + 1, c[k] - reach : c[k] + reach + 1]
            if np.isfinite(part).any():
                h[k] = np.nanmean(part)
        return h

    def normal(self, x, y, step):
        gap = max(step, 40)
        c, r, d = (x - EXTENT[0]) // STEP, (y - EXTENT[1]) // STEP, gap // STEP
        here = self.z[r, c]
        side = [np.where(np.isnan(v), here, v) for v in (self.z[r, c + d], self.z[r, c - d], self.z[r + d, c], self.z[r - d, c])]
        n = np.column_stack([side[1] - side[0], side[3] - side[2], np.full(len(x), 2.0 * gap)])
        n[~np.isfinite(n).all(axis=1)] = (0, 0, 1)
        return n / np.linalg.norm(n, axis=1, keepdims=True)


def tile_edge(tiles: Path) -> dict:
    """兩格外緣每 1 m 的高程，讓遠山與實景區塊完全密合。"""
    parts = []
    for tile in TILES:
        with rasterio.open(tiles / tile / TILE_VERSION / "terrain.tif") as source:
            parts.append(source.read(1)[::-1].astype(float))
    z = np.vstack([parts[0], parts[1][1:]])
    x0, y0, x1, y1 = HOLE
    around = [(x, y) for x in range(x0, x1 + 1) for y in (y0, y1)] + [(x, y) for y in range(y0, y1 + 1) for x in (x0, x1)]
    return {(x, y): float(z[y, x]) for x, y in around}


def ring(ground, inner, outer, step, coarse, edge):
    """回傳一層的頂點 (x, y, h)、法線與三角形。外框的奇數點落在下一層的直線上。"""
    x0, y0, x1, y1 = outer
    for box, unit in ((outer, step), (outer, coarse or step), (inner, step)):
        if any(v % unit for v in box):
            raise ValueError(f"外框 {box} 未對齊 {unit} m")
    cx, cy = (v.ravel() for v in np.meshgrid(np.arange(x0, x1, step), np.arange(y0, y1, step)))
    keep = ~((cx >= inner[0]) & (cx < inner[2]) & (cy >= inner[1]) & (cy < inner[3]))
    cx, cy = cx[keep], cy[keep]
    corners = np.stack([np.column_stack([cx + a * step, cy + b * step]) for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))], axis=1)
    points, index = np.unique(corners.reshape(-1, 2), axis=0, return_inverse=True)
    quads = index.reshape(-1, 4)
    x, y = points.T
    h = ground.at(x, y, step)
    if coarse:
        for fixed, value, along in ((x, x0, y), (x, x1, y), (y, y0, x), (y, y1, x)):
            odd = np.flatnonzero((fixed == value) & (along % coarse != 0))
            move = coarse // 2
            ends = []
            for sign in (-1, 1):
                px, py = (x[odd], y[odd] + sign * move) if fixed is x else (x[odd] + sign * move, y[odd])
                ends.append(ground.at(px, py, coarse))
            h[odd] = (ends[0] + ends[1]) / 2
            even = np.flatnonzero((fixed == value) & (along % coarse == 0))
            h[even] = ground.at(x[even], y[even], coarse)
    normals = ground.normal(x, y, step)
    if coarse:
        rim = (x == x0) | (x == x1) | (y == y0) | (y == y1)
        normals[rim] = ground.normal(x[rim], y[rim], coarse)
    faces = []
    if edge:  # 緊鄰實景區塊：一側改用 1 m 頂點
        for k, p in enumerate(points.tolist()):
            if tuple(p) in edge:
                h[k] = edge[tuple(p)]
        lookup, extra = {tuple(p): k for k, p in enumerate(points.tolist())}, []
        plain = np.ones(len(quads), bool)
        for q, quad in enumerate(quads.tolist()):
            for k in range(4):
                a, b, c, d = (quad[(k + j) % 4] for j in range(4))
                (ax, ay), (bx, by) = points[a].tolist(), points[b].tolist()
                middle = ((ax + bx) // 2, (ay + by) // 2)
                if middle not in edge or tuple(points[a]) not in edge or tuple(points[b]) not in edge:
                    continue
                plain[q] = False
                line = [a]
                for m in range(1, step):
                    p = (ax + (bx - ax) * m // step, ay + (by - ay) * m // step)
                    if p not in lookup:
                        lookup[p] = len(points) + len(extra)
                        t = m / step
                        extra.append((*p, edge[p], *((1 - t) * normals[a] + t * normals[b])))
                    line.append(lookup[p])
                line.append(b)
                faces += [(line[m], line[m + 1], d) for m in range(step)] + [(b, c, d)]
                break
        quads = quads[plain]
        extra = np.array(extra)
        points, h = np.vstack([points, extra[:, :2].astype(int)]), np.concatenate([h, extra[:, 2]])
        normals = np.vstack([normals, extra[:, 3:] / np.linalg.norm(extra[:, 3:], axis=1, keepdims=True)])
    faces = np.vstack([np.array(faces, int).reshape(-1, 3), quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]])
    faces = faces[np.isfinite(h[faces]).all(axis=1)]  # 海域與外縣市不建面，也不填補
    used, faces = np.unique(faces, return_inverse=True)
    return np.column_stack([points, h])[used], normals[used], faces.reshape(-1, 3)


def noise(shape, cells, seed):
    grid = np.random.default_rng(seed).random((cells + 3, cells + 3))
    at = np.meshgrid(*(np.linspace(1, cells + 1, n) for n in shape), indexing="ij")
    return map_coordinates(grid, at, order=3, mode="nearest")


def paint(ground, box):
    """依坡度與高度推估的示意顏色，不是土地覆蓋資料。"""
    x0, y0, x1, y1 = box
    n = TEXTURE
    at = [np.linspace(y1, y0, n), np.linspace(x0, x1, n)]
    z = ground.z[(y0 - EXTENT[1]) // STEP : (y1 - EXTENT[1]) // STEP + 1, (x0 - EXTENT[0]) // STEP : (x1 - EXTENT[0]) // STEP + 1]
    z = np.where(np.isnan(z), 0, z)
    gy, gx = np.gradient(gaussian_filter(z, 1.0), STEP)
    rows, cols = np.meshgrid((at[0] - y0) / STEP, (at[1] - x0) / STEP, indexing="ij")
    pick = lambda a: map_coordinates(a, [rows, cols], order=1)
    slope, height = np.degrees(np.arctan(pick(np.hypot(gx, gy)))), pick(z)
    # 紋路在近、遠兩張貼圖的交界淡出，避免看出方形邊界
    seam = RINGS[1][1]
    east, north = np.meshgrid(at[1], at[0])
    apart = np.maximum(np.maximum(seam[0] - east, east - seam[2]), np.maximum(seam[1] - north, north - seam[3]))
    strength = np.clip(np.abs(apart) / (600 if box == seam else 3000), 0, 1)
    broad = 0.5 + strength * (noise((n, n), 24, 1) - 0.5)
    fine = 0.5 + strength * (0.5 * noise((n, n), 330, 2) + 0.5 * noise((n, n), 900, 3) - 0.5)
    soft = lambda a, b, v: (lambda t: t * t * (3 - 2 * t))(np.clip((v - a) / (b - a), 0, 1))[..., None]
    colour = np.array([0.40, 0.47, 0.24]) + 0.10 * (fine[..., None] - 0.5) + np.array([0.05, 0.02, -0.02]) * (broad[..., None] - 0.5)
    forest = np.array([0.17, 0.26, 0.13]) * (0.82 + 0.36 * fine[..., None]) + np.array([0.03, 0.03, 0.0]) * (broad[..., None] - 0.5)
    colour += (forest - colour) * soft(5, 13, slope + 5 * (fine - 0.5))
    alpine = np.array([0.36, 0.36, 0.25]) * (0.85 + 0.3 * fine[..., None])
    colour += (alpine - colour) * soft(3000, 3400, height + 300 * (broad - 0.5))
    return np.round(np.clip(colour, 0, 1) * 255).astype(np.uint8)


def png(image) -> bytes:
    with warnings.catch_warnings(), MemoryFile() as memory:
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with memory.open(driver="PNG", width=image.shape[1], height=image.shape[0], count=3, dtype="uint8") as target:
            target.write(image.transpose(2, 0, 1))
        return memory.read()


def write_glb(path: Path, name, points, normals, faces, box, picture: bytes):
    """GLB 為公尺、Y 向上、−Z 為北。"""
    turn = lambda v: np.column_stack([v[:, 0], v[:, 2], -v[:, 1]]).astype("<f4")
    place, normal = turn(points), turn(normals)
    uv = np.column_stack([(points[:, 0] - box[0]) / (box[2] - box[0]), (box[3] - points[:, 1]) / (box[3] - box[1])]).astype("<f4")
    blobs = [place.tobytes(), normal.tobytes(), uv.tobytes(), faces.astype("<u4").tobytes(), picture + b"\0" * (-len(picture) % 4)]
    views, offset = [], 0
    for blob, target in zip(blobs, (34962, 34962, 34962, 34963, None)):
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(blob)} | ({"target": target} if target else {}))
        offset += len(blob)
    views[-1]["byteLength"] = len(picture)
    doc = {
        "asset": {"version": "2.0", "generator": "world/backdrop"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0}],
        "meshes": [{"name": name, "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1, "TEXCOORD_0": 2}, "indices": 3, "material": 0}]}],
        "materials": [{"name": name, "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0, "roughnessFactor": 1}}],
        "textures": [{"source": 0, "sampler": 0}], "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
        "images": [{"name": name, "mimeType": "image/png", "bufferView": 4}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(place), "type": "VEC3", "min": place.min(0).tolist(), "max": place.max(0).tolist()},
            {"bufferView": 1, "componentType": 5126, "count": len(place), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5126, "count": len(place), "type": "VEC2"},
            {"bufferView": 3, "componentType": 5125, "count": faces.size, "type": "SCALAR"}],
        "bufferViews": views, "buffers": [{"byteLength": offset}],
    }
    head = json.dumps(doc, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 4)
    body = b"".join(blobs)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(body)) + struct.pack("<I4s", len(head), b"JSON") + head
                     + struct.pack("<I4s", len(body), b"BIN\0") + body)


def main(raw: Path, out: Path):
    folder = out / VERSION
    if folder.exists():
        raise SystemExit(f"{folder} 已存在，版本不可變")
    ground = Ground(raw)
    if ground.digest != SOURCE_DIGEST:
        raise SystemExit(f"來源圖幅摘要不符，實際 {ground.digest}")
    edge = tile_edge(HERE.parent / "tiles")
    built, inner = {}, HOLE
    for k, (mesh, outer, step) in enumerate(RINGS):
        coarse = RINGS[k + 1][2] if k + 1 < len(RINGS) else None
        built.setdefault(mesh, []).append((outer, ring(ground, inner, outer, step, coarse, edge if k == 0 else None)))
        inner = outer
    folder.mkdir(parents=True)
    records = []
    for mesh, layers in built.items():
        start, points, normals, faces = 0, [], [], []
        for _, (p, n, f) in layers:
            points.append(p), normals.append(n), faces.append(f + start)
            start += len(p)
        box = layers[-1][0]
        file = folder / f"wuhe_{mesh}.glb"
        write_glb(file, f"wuhe_{mesh}", np.vstack(points), np.vstack(normals), np.vstack(faces), box, png(paint(ground, box)))
        records.append({"asset": f"wuhe_{mesh}", "path": file.name, "triangles": int(sum(map(len, faces))), "bytes": file.stat().st_size,
                        "sha256": hashlib.sha256(file.read_bytes()).hexdigest()})
        print(records[-1])
    licence = "政府資料開放授權條款第 1 版"
    data = {
        "version": VERSION, "license": licence, "crs": "EPSG:3826", "vertical_datum": "TWVD2001",
        "origin_enh": [*ORIGIN, 0], "hole": HOLE, "rings": [{"mesh": m, "box": b, "step_m": s} for m, b, s in RINGS],
        "joins": [{"tile_id": t, "version": TILE_VERSION} for t in TILES],
        "source": {"title": "2025 年版全臺灣 20 公尺網格數值地形模型 DTM 資料", "url": "https://data.gov.tw/dataset/176927", "license": licence,
                   "attribution": "內政部 2025", "sheets": len(ground.sheets), "sheets_digest": ground.digest},
        "notes": ["只供遠景，沒有碰撞", "顏色依坡度與高度推估，不是土地覆蓋資料", "海域與花蓮、臺東以外縣市沒有資料，不建面也不填補",
                  "個別缺值點以鄰近有效點平均", "混用 TWD97[2010] 與 TWD97[2020] 圖幅", "未計地球曲率"],
        "assets": records,
    }
    (folder / "backdrop.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
