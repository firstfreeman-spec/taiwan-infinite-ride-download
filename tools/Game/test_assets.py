import tempfile
import unittest
from pathlib import Path

import numpy as np

import assets
import export


class AssetTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "clump.glb"
        self.path.write_bytes(export.grass_clump("clump", *export.GRASS["grass_tall"][1:]))

    def test_height_and_ground(self):
        data, info = assets.convert(self.path, "clump", tall=4)
        self.path.write_bytes(data)
        points = np.vstack([p[1] for p in assets.Source(self.path).parts()])
        self.assertAlmostEqual(points[:, 1].min(), 0, 5)
        self.assertAlmostEqual(points[:, 1].max(), 4, 4)
        self.assertEqual(info["faces"], 30 * 6)

    def test_far_version_keeps_whole_pieces(self):
        _, info = assets.convert(self.path, "clump", keep=0.4)
        self.assertEqual(info["faces"] % 6, 0)
        self.assertLess(info["faces"], 30 * 6 * 0.4)

    def test_large_mesh_is_split(self):
        tri = np.arange(300000).reshape(-1, 3)
        parts = list(assets.chunks(tri))
        self.assertTrue(all(new.max() < 65535 for _, new in parts))
        self.assertEqual(sum(len(new) for _, new in parts), len(tri))

    def test_file_outside_the_folder_is_refused(self):
        with self.assertRaises(ValueError):
            assets.Source(self.path).near("../other.bin")


if __name__ == "__main__":
    unittest.main()