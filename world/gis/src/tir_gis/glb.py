"""讀寫簡單 GLB：+X 東、+Y 上、−Z 北，公尺。"""

import json
import struct
from dataclasses import dataclass

import numpy as np

# 名稱、最小角、最大角、顏色。三軸長度不同，即使看不到顏色也能分辨
_BARS = (
    ("east_3m_red", (0.0, 0.0, -0.1), (3.0, 0.2, 0.1), (0.8, 0.05, 0.05, 1.0)),
    ("up_2m_green", (-0.1, 0.0, -0.1), (0.1, 2.0, 0.1), (0.05, 0.6, 0.1, 1.0)),
    ("north_5m_blue", (-0.1, 0.0, -5.0), (0.1, 0.2, 0.0), (0.05, 0.15, 0.8, 1.0)),
)


def _box(low, high) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    low, high = np.array(low), np.array(high)
    positions, normals, indices = [], [], []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        for side in (0, 1):
            corners = [(0, 0), (1, 0), (1, 1), (0, 1)] if side else [(0, 0), (0, 1), (1, 1), (1, 0)]
            base = len(positions)
            for a, b in corners:
                p = low.copy()
                p[axis] = (low, high)[side][axis]
                p[u], p[v] = (low, high)[a][u], (low, high)[b][v]
                normal = np.zeros(3)
                normal[axis] = 1 if side else -1
                positions.append(p)
                normals.append(normal)
            indices += [base, base + 1, base + 2, base, base + 2, base + 3]
    return np.array(positions, "<f4"), np.array(normals, "<f4"), np.array(indices, "<u2")


@dataclass(frozen=True)
class Part:
    """一種材質的三角面。uv 可省略。"""

    material: str
    colour: tuple
    positions: np.ndarray
    normals: np.ndarray
    uv: np.ndarray | None
    indices: np.ndarray
    roughness: float | None = None


def pack(name: str, parts: list[Part]) -> bytes:
    blob, views, accessors, primitives, materials = b"", [], [], [], []
    for number, part in enumerate(parts):
        arrays = {"POSITION": part.positions, "NORMAL": part.normals, "TEXCOORD_0": part.uv, "indices": part.indices}
        used = {}
        for key, array in arrays.items():
            if array is None:
                continue
            raw, target = array.tobytes(), 34963 if key == "indices" else 34962
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(raw), "target": target})
            blob += raw + b"\0" * (-len(raw) % 4)
            item = {"bufferView": len(views) - 1, "componentType": 5126 if array.ndim == 2 else 5123,
                    "count": len(array), "type": f"VEC{array.shape[1]}" if array.ndim == 2 else "SCALAR"}
            if key == "POSITION":
                item |= {"min": array.min(axis=0).tolist(), "max": array.max(axis=0).tolist()}
            used[key] = len(accessors)
            accessors.append(item)
        surface = {"baseColorFactor": part.colour, "metallicFactor": 0}
        if part.roughness is not None:
            surface["roughnessFactor"] = part.roughness
        materials.append({"name": part.material, "pbrMetallicRoughness": surface})
        index = used.pop("indices")
        primitives.append({"attributes": used, "indices": index, "material": number})
    document = {
        "asset": {"version": "2.0", "generator": "tir-gis"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": name, "mesh": 0}],
        "meshes": [{"name": name, "primitives": primitives}],
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    text = json.dumps(document, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    chunks = struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(blob), 0x004E4942) + blob
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def axis_marker() -> bytes:
    parts = []
    for name, low, high, colour in _BARS:
        positions, normals, indices = _box(low, high)
        parts.append(Part(name, colour, positions, normals, None, indices))
    return pack("axis_marker", parts)


def read(data: bytes) -> list[Part]:
    """讀回 pack 寫出的格式，不是通用 GLB 讀取器。"""
    magic, version, size = struct.unpack_from("<4sII", data)
    if (magic, version, size) != (b"glTF", 2, len(data)):
        raise ValueError("GLB 檔頭不符")
    length = struct.unpack_from("<I", data, 12)[0]
    doc, start = json.loads(data[20 : 20 + length]), 28 + length

    def array(index):
        item = doc["accessors"][index]
        view = doc["bufferViews"][item["bufferView"]]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[item["type"]]
        kind = {5126: "<f4", 5123: "<u2"}[item["componentType"]]
        values = np.frombuffer(data, kind, item["count"] * width, start + view["byteOffset"])
        return values if width == 1 else values.reshape(-1, width)

    out = []
    for p in doc["meshes"][0]["primitives"]:
        m, use = doc["materials"][p["material"]], p["attributes"]
        uv = array(use["TEXCOORD_0"]) if "TEXCOORD_0" in use else None
        out.append(Part(m["name"], tuple(m["pbrMetallicRoughness"]["baseColorFactor"]), array(use["POSITION"]),
                        array(use["NORMAL"]), uv, array(p["indices"])))
    return out
