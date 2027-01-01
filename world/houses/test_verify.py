"""python -m unittest discover -s world/houses -p "test_*.py" """

import json
import shutil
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

    def rejects(self, message, change=None):
        if change:
            path = self.folder / "houses.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            change(data)
            path.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn(message, "\n".join(verify.check(self.folder)[0]))

    def test_delivered_package_passes(self):
        self.assertEqual(verify.check(self.folder)[0], [])

    def test_changed_file_is_rejected(self):
        path = self.folder / "metal_a_lod0.glb"
        data = bytearray(path.read_bytes())
        data[-5] ^= 1
        path.write_bytes(data)
        self.rejects("SHA-256")

    def test_missing_file_is_rejected(self):
        (self.folder / "metal_b_lod1.glb").unlink()
        self.rejects("檔案不存在")

    def test_unlisted_file_is_rejected(self):
        (self.folder / "extra.glb").write_bytes(b"x")
        self.rejects("未登錄")

    def test_missing_asset_is_rejected(self):
        self.rejects("素材清單不符", lambda d: d["assets"].pop())

    def test_swapped_houses_are_rejected(self):
        def swap(data):
            a, b = data["assets"][0], data["assets"][3]
            a["lods"], b["lods"] = b["lods"], a["lods"]
        self.rejects("不在", swap)

    def test_reversed_lods_are_rejected(self):
        self.rejects("面數遞減", lambda d: d["assets"][0]["lods"].reverse())

    def test_missing_statement_is_rejected(self):
        self.rejects("不對應真實住戶", lambda d: d.pop("represents"))

    def test_collision_outside_the_house_is_rejected(self):
        self.rejects("碰撞方塊", lambda d: d["assets"][0]["collision"][0].update(center_enh=[3, 0, 4.95]))

    def test_missing_collision_is_rejected(self):
        self.rejects("沒有碰撞", lambda d: d["assets"][1].update(collision=[]))


if __name__ == "__main__":
    unittest.main()
