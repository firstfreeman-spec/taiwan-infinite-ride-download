"""python -m unittest discover -s world/signals -p "test_*.py\""""

import hashlib
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

import verify

SOURCE = Path(__file__).parent / "0.1.0"


class VerifyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "0.1.0"
        shutil.copytree(SOURCE, self.folder)

    def errors(self):
        return "\n".join(verify.check(self.folder))

    def edit(self, change):
        path = self.folder / "signals.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data["assets"][0])  # signal_a
        path.write_text(json.dumps(data), encoding="utf-8")

    def rewrite(self, change):
        """改 LOD0 的內容並更新雜湊，確認不是只靠雜湊擋下。"""
        path = self.folder / "signal_a_lod0.glb"
        doc, blob = verify.read_glb(path)
        blob = bytearray(blob)
        change(doc, blob)
        text = json.dumps(doc).encode()
        text += b" " * (-len(text) % 4)
        data = struct.pack("<4sIII4s", b"glTF", 2, 28 + len(text) + len(blob), len(text), b"JSON") + text
        data += struct.pack("<I4s", len(blob), b"BIN\0") + blob
        path.write_bytes(data)
        self.edit(lambda a: a["lods"][0].update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))

    def test_delivered_package_passes(self):
        self.assertEqual(self.errors(), "")

    def test_rewrite_without_change_passes(self):
        self.rewrite(lambda doc, blob: None)
        self.assertEqual(self.errors(), "")

    def test_changed_file_is_rejected(self):
        path = self.folder / "signal_a_lod0.glb"
        data = bytearray(path.read_bytes())
        data[-5] ^= 1
        path.write_bytes(data)
        self.assertIn("SHA-256", self.errors())

    def test_missing_file_is_rejected(self):
        (self.folder / "signal_a_lod1.glb").unlink()
        self.assertIn("檔案不存在", self.errors())

    def test_unlisted_file_is_rejected(self):
        (self.folder / "extra.glb").write_bytes(b"x")
        self.assertIn("未登錄", self.errors())

    def test_reversed_lods_are_rejected(self):
        self.edit(lambda a: a["lods"].reverse())
        self.assertIn("面數遞減", self.errors())

    def test_swapped_red_and_green_is_rejected(self):
        def swap(doc, blob):
            names = {"M_Signal_A1_Red": "M_Signal_A1_Green", "M_Signal_A1_Green": "M_Signal_A1_Red"}
            for m in doc["materials"]:
                m["name"] = names.get(m["name"], m["name"])
        self.rewrite(swap)
        self.assertIn("A1 燈序不是紅黃綠", self.errors())

    def test_swapped_heads_are_rejected(self):
        def swap(doc, blob):
            for m in doc["materials"]:
                m["name"] = m["name"].replace("_A1_", "_X_").replace("_A2_", "_A1_").replace("_X_", "_A2_")
        self.rewrite(swap)
        self.assertIn("不朝方位角 195", self.errors())

    def test_wrong_azimuth_in_manifest_is_rejected(self):
        self.edit(lambda a: a["heads"][2].update(azimuth_deg=195))
        self.assertIn("燈具清單不符", self.errors())

    def test_low_clearance_is_rejected(self):
        def lower(doc, blob):
            for part in doc["meshes"][0]["primitives"]:
                a = doc["accessors"][part["attributes"]["POSITION"]]
                start = doc["bufferViews"][a["bufferView"]].get("byteOffset", 0) + a.get("byteOffset", 0)
                for i in range(a["count"]):
                    y, = struct.unpack_from("<f", blob, start + i * 12 + 4)
                    struct.pack_into("<f", blob, start + i * 12 + 4, y - 0.5)
        self.rewrite(lower)
        self.assertIn("A1 燈箱底部高度", self.errors())

    def test_merged_lens_material_is_rejected(self):
        def merge(doc, blob):
            next(m for m in doc["materials"] if m["name"] == "M_Signal_A3_Red")["name"] = "M_Signal_A1_Red"
        self.rewrite(merge)
        self.assertIn("材質不符", self.errors())


if __name__ == "__main__":
    unittest.main()
