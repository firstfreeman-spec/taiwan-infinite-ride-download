"""把下載的現成模型轉成遊戲匯入用的單純 GLB：烘入節點變換、依材質合併、貼地、調整大小。貼圖原樣帶入，由引擎縮小。

來源、作者、授權與檔案雜湊記在 assets.json。原始檔只讀不改，也不進儲存庫。
"""

import argparse
import hashlib
import json
import struct
from pathlib import Path

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

import sound

LIST = Path(__file__).with_name("assets.json")
KINDS = {5121: "<u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
WIDTH = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
LIMIT = 65535  # 匯入程式只讀 uint16 索引，超過就分塊


class Source:
    def __init__(self, path: Path):
        self.folder = path.parent
        raw = path.read_bytes()
        if raw[:4] == b"glTF":
            size = struct.unpack_from("<I", raw, 12)[0]
            self.doc, self.buffers = json.loads(raw[20 : 20 + size]), [raw[28 + size :]]
        else:
            self.doc = json.loads(raw)
            self.buffers = [self.near(b["uri"]).read_bytes() for b in self.doc["buffers"]]

    def near(self, uri: str) -> Path:
        path = (self.folder / uri).resolve()
        if self.folder.resolve() not in path.parents:
            raise ValueError(f"檔案不在素材資料夾內：{uri}")
        return path

    def view(self, index: int) -> bytes:
        v = self.doc["bufferViews"][index]
        at = v.get("byteOffset", 0)
        return self.buffers[v["buffer"]][at : at + v["byteLength"]]

    def read(self, index: int) -> np.ndarray:
        a = self.doc["accessors"][index]
        if "sparse" in a:
            raise ValueError("不支援 sparse")
        kind, wide = np.dtype(KINDS[a["componentType"]]), WIDTH[a["type"]]
        step = self.doc["bufferViews"][a["bufferView"]].get("byteStride") or kind.itemsize * wide
        raw = np.frombuffer(self.view(a["bufferView"]), "u1")[a.get("byteOffset", 0) :]
        rows = np.lib.stride_tricks.as_strided(raw, (a["count"], kind.itemsize * wide), (step, 1), writeable=False)
        out = np.ascontiguousarray(rows).view(kind).reshape(a["count"], wide)
        return out / np.iinfo(kind).max if a.get("normalized") else out

    def image(self, texture: int) -> bytes:
        item = self.doc["images"][self.doc["textures"][texture]["source"]]
        return self.view(item["bufferView"]) if "bufferView" in item else self.near(item["uri"]).read_bytes()

    def parts(self):
        """逐一回傳（材質序號、位置、法線、UV、三角形），已套用節點變換。"""

        def walk(index, above):
            node = self.doc["nodes"][index]
            here = above @ matrix(node)
            if "mesh" in node:
                for p in self.doc["meshes"][node["mesh"]]["primitives"]:
                    if p.get("mode", 4) != 4:
                        continue
                    use = p["attributes"]
                    xyz = self.read(use["POSITION"]).astype(float) @ here[:3, :3].T + here[:3, 3]
                    tri = (self.read(p["indices"]).reshape(-1) if "indices" in p else np.arange(len(xyz))).astype(np.int64).reshape(-1, 3)
                    if np.linalg.det(here[:3, :3]) < 0:
                        tri = tri[:, ::-1]
                    if "NORMAL" in use:
                        up = self.read(use["NORMAL"]).astype(float) @ np.linalg.inv(here[:3, :3])
                    else:
                        up = np.zeros_like(xyz)
                        face = np.cross(xyz[tri[:, 1]] - xyz[tri[:, 0]], xyz[tri[:, 2]] - xyz[tri[:, 0]])
                        for k in range(3):
                            np.add.at(up, tri[:, k], face)
                    up /= np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-12)
                    uv = self.read(use["TEXCOORD_0"]).astype(float) if "TEXCOORD_0" in use else np.zeros((len(xyz), 2))
                    yield p.get("material"), xyz, up, uv, tri
            for child in node.get("children", []):
                yield from walk(child, here)

        for root in self.doc["scenes"][self.doc.get("scene", 0)]["nodes"]:
            yield from walk(root, np.eye(4))

    def surface(self, index: int | None) -> dict:
        m = self.doc["materials"][index] if index is not None else {}
        gloss = m.get("extensions", {}).get("KHR_materials_pbrSpecularGlossiness", {})
        base = m.get("pbrMetallicRoughness", {})
        picture = gloss.get("diffuseTexture") or base.get("baseColorTexture")
        colour = gloss.get("diffuseFactor") or base.get("baseColorFactor") or [1, 1, 1, 1]
        bump = m.get("normalTexture")
        return {"texture": picture["index"] if picture else None, "bump": bump["index"] if bump else None, "colour": colour, "mask": m.get("alphaMode") in ("MASK", "BLEND") and picture is not None}


def matrix(node: dict) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], float).reshape(4, 4).T
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    turn = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)], [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)], [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    out = np.eye(4)
    out[:3, :3] = turn * np.array(node.get("scale", [1, 1, 1]))
    out[:3, 3] = node.get("translation", [0, 0, 0])
    return out


def chunks(tri: np.ndarray):
    """切成每塊不超過 65,535 個頂點，回傳（原頂點序號、新三角形）。"""
    step = LIMIT // 3
    for i in range(0, len(tri), step) if tri.max() >= LIMIT else (0,):
        part = tri[i : i + step] if tri.max() >= LIMIT else tri
        used, new = np.unique(part, return_inverse=True)
        yield used, new.reshape(-1, 3)


def thin(xyz, up, uv, tri, mask: bool, keep: float, seed: int):
    """遠景版：以相連的一片為單位減少。葉片隨機留下一部分並放大補滿，枝幹只留最大的幾段。"""
    _, same = np.unique(xyz.round(4), axis=0, return_inverse=True)
    q = same.reshape(-1)[tri]
    size = q.max() + 1
    _, label = connected_components(coo_matrix((np.ones(len(q) * 2), (q[:, [0, 1]].ravel(), q[:, [1, 2]].ravel())), shape=(size, size)), directed=False)
    face = label[q[:, 0]]
    pieces = np.unique(face)
    count = max(1, round(len(pieces) * (keep if mask else keep / 2)))
    if count >= len(pieces):
        return xyz, up, uv, tri
    if mask:
        chosen = np.random.default_rng(seed).permutation(pieces)[:count]
    else:
        reach = [np.ptp(xyz[tri[face == k].ravel()], axis=0).max() for k in pieces]
        chosen = pieces[np.argsort(reach)[::-1][:count]]
    tri = tri[np.isin(face, chosen)]
    if mask:
        xyz, grow = xyz.copy(), min(2.2, (len(pieces) / count) ** 0.5)
        for k in chosen:
            own = np.unique(np.nonzero(label[same.reshape(-1)] == k)[0])
            middle = xyz[own].mean(0)
            xyz[own] = middle + (xyz[own] - middle) * grow
    return xyz, up, uv, tri


def convert(path: Path, name: str, tall: float | None = None, scale: float = 1, drop: list = [], tint: dict = {}, keep: float = 1) -> tuple[bytes, dict]:
    src = Source(path)
    groups = {}
    for material, *rest in src.parts():
        label = src.doc["materials"][material].get("name", "") if material is not None else ""
        if [label, len(rest[3])] not in drop:  # 以材質名稱與面數指定不要的部分
            groups.setdefault(material, []).append(rest)
    points = np.vstack([p[0] for g in groups.values() for p in g])
    low, high = points.min(0), points.max(0)
    factor = tall / (high[1] - low[1]) if tall else scale
    foot = points[points[:, 1] < low[1] + 0.03 * (high[1] - low[1])]
    origin = np.array([foot[:, 0].mean(), low[1], foot[:, 2].mean()]) if tall else np.array([(low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2])
    doc = {"asset": {"version": "2.0", "generator": "tools/Game/assets.py"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": name, "mesh": 0}],
           "meshes": [{"name": name, "primitives": []}], "materials": [], "accessors": [], "bufferViews": []}
    body = bytearray()

    def store(raw: bytes) -> int:
        body.extend(b"\0" * (-len(body) % 4))
        doc["bufferViews"].append({"buffer": 0, "byteOffset": len(body), "byteLength": len(raw)})
        body.extend(raw)
        return len(doc["bufferViews"]) - 1

    def accessor(values: np.ndarray, kind: int, shape: str) -> int:
        doc["accessors"].append({"bufferView": store(values.tobytes()), "componentType": kind, "count": len(values), "type": shape})
        return len(doc["accessors"]) - 1

    pictures, faces = {}, 0

    def picture(texture: int) -> dict:
        if texture not in pictures:
            raw = src.image(texture)
            doc.setdefault("images", []).append({"mimeType": "image/png" if raw[:4] == b"\x89PNG" else "image/jpeg", "bufferView": store(raw)})
            doc.setdefault("textures", []).append({"source": len(doc["images"]) - 1})
            pictures[texture] = len(doc["textures"]) - 1
        return {"index": pictures[texture]}

    for number, (material, items) in enumerate(groups.items()):
        look = src.surface(material)
        entry = {"name": f"M_{name}_{number}", "doubleSided": True, "pbrMetallicRoughness": {"metallicFactor": 0}}
        if look["texture"] is None:
            entry["pbrMetallicRoughness"]["baseColorFactor"] = [float(v) for v in look["colour"]]
        else:
            if (label := src.doc["materials"][material].get("name")) in tint:
                entry["pbrMetallicRoughness"]["baseColorFactor"] = [*tint[label], 1]
            entry["pbrMetallicRoughness"]["baseColorTexture"] = picture(look["texture"])
            if look["bump"] is not None:
                entry["normalTexture"] = picture(look["bump"])
        if look["mask"]:
            entry["alphaMode"] = "MASK"
        doc["materials"].append(entry)
        base = np.cumsum([0] + [len(p[0]) for p in items])
        xyz, up, uv = (np.vstack([p[k] for p in items]) for k in range(3))
        tri = np.vstack([p[3] + b for p, b in zip(items, base)])
        if keep < 1:
            xyz, up, uv, tri = thin(xyz, up, uv, tri, look["mask"], keep, number)
        xyz = (xyz - origin) * factor
        for used, new in chunks(tri):
            faces += len(new)
            corner = accessor(xyz[used].astype("<f4"), 5126, "VEC3")
            doc["accessors"][corner] |= {"min": xyz[used].min(0).tolist(), "max": xyz[used].max(0).tolist()}
            doc["meshes"][0]["primitives"].append({"material": number, "indices": accessor(new.reshape(-1).astype("<u2"), 5123, "SCALAR"),
                "attributes": {"POSITION": corner, "NORMAL": accessor(up[used].astype("<f4"), 5126, "VEC3"), "TEXCOORD_0": accessor(uv[used].astype("<f4"), 5126, "VEC2")}})
    doc["buffers"] = [{"byteLength": len(body) + -len(body) % 4}]
    body.extend(b"\0" * (-len(body) % 4))
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    data = struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(body)) + struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(body), b"BIN\0") + bytes(body)
    return data, {"faces": faces, "size_m": [round(float(v), 2) for v in (high - low) * factor], "materials": len(groups)}


def fingerprint(data: bytes) -> str:
    """檔案內容的 SHA-256。MP3 不算開頭的 ID3 標籤：傳檔工具會在裡面加來源標記，聲音本身不變。"""
    if data[:3] == b"ID3":
        a, b, c, d = data[6:10]
        data = data[10 + (a << 21 | b << 14 | c << 7 | d):]
    return hashlib.sha256(data).hexdigest()


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--source", type=Path, required=True, help="下載檔所在資料夾")
    a.add_argument("--ffmpeg", type=Path, required=True, help="ffmpeg.exe，用來解碼錄音")
    a.add_argument("out", type=Path)
    a = a.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    for item in json.loads(LIST.read_text("utf-8")):
        for file, digest in item["files"].items():
            if fingerprint((a.source / file).read_bytes()) != digest:
                raise SystemExit(f"檔案與清單不符：{file}")
        if item["use"] == "texture":
            for file, kind in zip(item["files"], item.get("kinds", ("color", "normal")), strict=True):
                (a.out / f"{item['name']}_{kind}.jpg").write_bytes((a.source / file).read_bytes())
        elif item["use"] == "sound":
            for name, data in sound.make(a.ffmpeg, a.source / next(iter(item["files"])), item["name"], **item["options"]).items():
                sound.save(a.out / f"{name}.wav", data)
                print(name, f"{len(data) / sound.RATE:.1f} s")
        elif item["use"] == "mesh":
            for lod, keep in enumerate(item.get("lods", [1])):
                data, info = convert(a.source / next(iter(item["files"])), item["name"], keep=keep, **item.get("options", {}))
                (a.out / f"{item['name']}_lod{lod}.glb").write_bytes(data)
                print(item["name"], lod, info, f"{len(data) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
