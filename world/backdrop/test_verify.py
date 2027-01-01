"""python -m unittest discover -s world/backdrop -p "test_*.py" """

import hashlib
import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

import numpy as np
import verify

SOURCE = Path(__file__).parent / "0.1.0"


class VerifyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "0.1.0"
        shutil.copytree(SOURCE, self.folder)

    def rejects(self, message):
        self.assertIn(message, "\n".join(verify.check(self.folder)[0]))

    def record(self, change):
        path = self.folder / "backdrop.json"
        data = json.loads(path.read_text("utf-8"))
        change(data)
        path.write_text(json.dumps(data), "utf-8")

    def move(self, name, choose, change):
        """改動符合條件的頂點並重新登錄雜湊。GLB 頂點為東、高、−北。"""
        path = self.folder / name
        raw = bytearray(path.read_bytes())
        start = 28 + struct.unpack_from("<I", raw, 12)[0]
        points = np.frombuffer(raw, "<f4", 3 * len(verify.read(path)[0]), start).reshape(-1, 3)
        chosen = choose(points[:, 0], -points[:, 2])
        self.assertTrue(chosen.any())
        points[chosen] += change
        path.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        self.record(lambda d: next(a for a in d["assets"] if a["path"] == name).update(sha256=digest))

    def test_delivered_package_passes(self):
        self.assertEqual(verify.check(self.folder)[0], [])

    def test_changed_file_is_rejected(self):
        path = self.folder / "wuhe_near.glb"
        path.write_bytes(path.read_bytes()[:-1] + b"\1")
        self.rejects("SHA-256")

    def test_unlisted_file_is_rejected(self):
        (self.folder / "extra.glb").write_bytes(b"x")
        self.rejects("未登錄")

    def test_missing_source_is_rejected(self):
        self.record(lambda d: d.pop("source"))
        self.rejects("缺少 source")

    def test_gap_against_the_tiles_is_rejected(self):
        self.move("wuhe_near.glb", lambda x, y: (x == 0) & (y == 777), (0, 0.05, 0))
        self.rejects("實景區塊外緣高差")

    def test_crack_between_rings_is_rejected(self):
        self.move("wuhe_near.glb", lambda x, y: (x == -2000) & (y == 40), (0, 0.5, 0))
        self.rejects("各層接縫高差")

    def test_intrusion_into_the_tiles_is_rejected(self):
        self.move("wuhe_near.glb", lambda x, y: (x == -20) & (y == 500), (25, 0, 0))
        self.rejects("伸入實景區塊")

    def test_flipped_face_is_rejected(self):
        self.move("wuhe_far.glb", lambda x, y: (x == -8000) & (y == 0), (400, 0, 0))
        self.rejects("朝下")


if __name__ == "__main__":
    unittest.main()
