"""舞鶴 0.2.0 固定 GLB 套件轉為分區三角網格。"""
import json
import struct
import warnings
from collections import Counter, defaultdict
from functools import lru_cache

import numpy as np
import rasterio
from scipy.spatial import cKDTree


@lru_cache(None)
def mesh(path):
    blob = path.read_bytes()
    length = struct.unpack_from("<I", blob, 12)[0]
    doc = json.loads(blob[20:20+length])
    assert len(doc["nodes"]) == 1 and set(doc["nodes"][0]) <= {"name", "mesh"}

    def view(index):
        v = doc["bufferViews"][index]
        start = 28 + length + v.get("byteOffset", 0)
        return blob[start:start+v["byteLength"]]

    def array(index):
        a = doc["accessors"][index]
        dtype = {5126: "<f4", 5123: "<u2"}[a["componentType"]]
        return np.frombuffer(view(a["bufferView"]), dtype, offset=a.get("byteOffset", 0)).reshape(a["count"], -1)

    vertices, colors, indices = [], [], []
    for primitive in doc["meshes"][0]["primitives"]:
        attr = primitive["attributes"]
        xyz = array(attr["POSITION"])[:, [2, 0, 1]] * [-1, 1, 1]
        normals = array(attr["NORMAL"])[:, [2, 0, 1]] * [-1, 1, 1]
        mat = doc["materials"][primitive["material"]]
        pbr = mat["pbrMetallicRoughness"]
        rgb = np.tile(pbr.get("baseColorFactor", [1,1,1,1])[:3], (len(xyz),1)).astype(float)
        if "baseColorTexture" in pbr:
            tex = doc["textures"][pbr["baseColorTexture"]["index"]]
            image = doc["images"][tex["source"]]
            with warnings.catch_warnings(), rasterio.MemoryFile(view(image["bufferView"])) as mem:
                warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
                with mem.open() as src:
                    pixels = src.read([1,2,3]).transpose(1,2,0)
            u,v = (array(attr["TEXCOORD_0"]) % 1 * pixels.shape[1::-1]).astype(int).T
            rgb *= (pixels[v % len(pixels),u % pixels.shape[1]] / 255.) ** 2.2
        rgb *= (.48 + .52 * np.maximum(0, normals @ [.4,-.3,.866]))[:,None]
        indices.append(array(primitive["indices"]).flatten().astype(np.int32)+sum(map(len,vertices)))
        vertices.append(xyz)
        colors.append(rgb)
    return np.vstack(vertices), np.vstack(colors), np.concatenate(indices)


def export_scene(path, out, road):
    tree = cKDTree(road[:,:2]/100)
    cells = defaultdict(list)
    counts = Counter()
    for entry in json.loads(path.read_bytes())["manifests"]:
        folder = (path.parent/entry["path"]).parent
        manifest = json.loads((folder/"manifest.json").read_bytes())
        groups = {g["group"]:g for g in manifest["placements"]}
        actual = defaultdict(Counter)
        for inst in json.loads((folder/"instances.json").read_bytes()):
            asset = inst["asset"]
            if asset == "road.glb":
                continue
            group = groups[inst["group"]]
            if not group["basis"] or not group["uncertain"] or not group["inferred"]:
                raise ValueError(group)
            actual[inst["group"]][asset.split("_lod")[0]] += 1
            counts[group["kind"]] += 1
            pos = (np.array(inst["enh"])-[286000,2594000,0])[[1,0,2]]
            dist = tree.query(pos[:2])[0]
            lod = 0 if dist < 25 else (1 if dist < 60 else 2)
            if asset.startswith("tea_"):
                lod = 1 if dist < 25 else 2
            key = (int(pos[0]//100),int(pos[1]//100),dist<20)
            cells[key].append((folder/asset.replace("lod0",f"lod{lod}"),pos,inst))
        for name, group in groups.items():
            if actual[name] != Counter(group["count"]):
                raise ValueError((name, actual[name],group["count"]))
    print("scene", counts, len(cells))
    with (out/"scene.bin").open("wb") as stream:
        stream.write(struct.pack("<ii",len(cells),sum(counts.values())))
        for key, items in cells.items():
            verts, triangles, size = [], [], 0
            for file, pos, inst in items:
                xyz, color, indices = mesh(file)
                a = np.deg2rad(inst["yaw_deg"])
                c,s = np.cos(a),np.sin(a)
                world = (xyz * inst["scale"]) @ [[c,s,0],[-s,c,0],[0,0,1]] + pos
                verts.append(np.column_stack((world*100,color)).astype("<f4"))
                triangles.append(indices+size)
                size += len(xyz)
            faces = np.concatenate(triangles).astype("<i4")
            stream.write(struct.pack("<iii",size,len(faces),key[2]))
            np.vstack(verts).tofile(stream)
            faces.tofile(stream)
