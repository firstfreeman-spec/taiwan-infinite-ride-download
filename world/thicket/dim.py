"""把 GLB 裡遠景葉簇的貼圖調暗，讓遠的幾級和近的一樣亮。遠景圖是平的，少了葉片之間的陰影，所以偏亮。

用法：python dim.py <GLB> <倍率>   （opencv）
倍率乘在線性亮度上，由同一鏡頭拍的各級平均亮度相除得到。會直接改寫檔案，只做一次。
"""

import json
import struct
import sys
from pathlib import Path

import cv2
import numpy as np


def dim(path: Path, part: float):
    raw = path.read_bytes()
    size = struct.unpack("<I", raw[12:16])[0]
    head, body = json.loads(raw[20 : 20 + size]), raw[28 + size :]
    if head["asset"].get("extras", {}).get("far"):
        raise ValueError(f"{path} 已經調過")
    pieces = [body[v.get("byteOffset", 0) :][: v["byteLength"]] for v in head["bufferViews"]]
    view = next(x["bufferView"] for x in head["images"] if x["name"] == "far")
    image = cv2.imdecode(np.frombuffer(pieces[view], np.uint8), cv2.IMREAD_UNCHANGED)
    image[..., :3] = np.rint(((image[..., :3] / 255.0) ** 2.2 * part) ** (1 / 2.2) * 255)
    pieces[view] = cv2.imencode(".png", image)[1].tobytes()
    out = b""
    for v, piece in zip(head["bufferViews"], pieces):
        v["byteOffset"], v["byteLength"] = len(out), len(piece)
        out += piece + bytes(-len(piece) % 4)
    head["buffers"][0]["byteLength"] = len(out)
    head["asset"].setdefault("extras", {})["far"] = part
    text = json.dumps(head, separators=(",", ":"), ensure_ascii=False).encode()
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<4sIIII", b"glTF", 2, 28 + len(text) + len(out), len(text), 0x4E4F534A) + text + struct.pack("<II", len(out), 0x004E4942) + out)


if __name__ == "__main__":
    dim(Path(sys.argv[1]), float(sys.argv[2]))
