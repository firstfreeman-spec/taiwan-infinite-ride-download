"""python -m unittest discover -s world/landscape -p "test_*.py" """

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

    def errors(self):
        return "\n".join(verify.check(self.folder)[0])

    def edit(self, change):
        path = self.folder / "plants.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data["assets"])
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_delivered_package_passes(self):
        self.assertEqual(self.errors(), "")

    def test_changed_file_is_rejected(self):
        path = self.folder / "tree_a_lod0.glb"
        data = bytearray(path.read_bytes())
        data[-5] ^= 1
        path.write_bytes(data)
        self.assertIn("SHA-256", self.errors())

    def test_missing_asset_is_rejected(self):
        self.edit(lambda a: a.pop())
        self.assertIn("素材清單不符", self.errors())

    def test_swapped_trees_are_rejected(self):
        def swap(assets):
            assets[4]["lods"], assets[5]["lods"] = assets[5]["lods"], assets[4]["lods"]
        self.edit(swap)
        self.assertIn("高度", self.errors())

    def test_reversed_lods_are_rejected(self):
        self.edit(lambda a: a[2]["lods"].reverse())
        self.assertIn("面數遞減", self.errors())


if __name__ == "__main__":
    unittest.main()
