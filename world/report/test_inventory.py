"""python -m unittest discover -s world/report -p "test_*.py"

以暫存 git 倉庫製作小型假套件，不需要各 PR 的分支。
"""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import inventory

sha = lambda data: hashlib.sha256(data).hexdigest()
dump = lambda data: json.dumps(data, ensure_ascii=False).encode()


class InventoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name) / "repo"
        self.repo.mkdir()
        inventory.git(self.repo, "init", "-q")
        self.glb = b"tree" * 10
        self.real = {"tree_lod0.glb": self.glb, "roads.json": b"{}\n"}
        self.manifest = {k: 0 for k in inventory.FIELDS} | {"version": "1.0.0", "synthetic": True, "files": [
            {"path": k, "bytes": len(v), "sha256": sha(v), "license": "project-internal"} for k, v in self.real.items()]}
        self.pack = {"version": "1.0.0", "license": "project-internal", "source": "自製", "assets": [
            {"asset": "tree", "lods": [{"path": "tree_lod0.glb", "bytes": len(self.glb), "sha256": sha(self.glb)}]}]}
        self.extra, self.manifest_sha = {}, None

    def collect(self):
        """寫入檔案並提交。GLB 以 LFS 指標存放，與正式倉庫相同。"""
        body = dump(self.manifest)
        self.release = dump({"version": "1.0.0", "status": "candidate", "manifests": [
            {"path": "t1/1.0.0/manifest.json", "sha256": self.manifest_sha or sha(body)}]})
        pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{sha(self.glb)}\nsize {len(self.glb)}\n".encode()
        files = {"tiles/a.json": self.release, "tiles/t1/1.0.0/manifest.json": body, "tiles/t1/1.0.0/tree_lod0.glb": pointer,
                 "tiles/t1/1.0.0/roads.json": self.real["roads.json"], "pack/plants.json": dump(self.pack), "pack/tree_lod0.glb": pointer} | self.extra
        for name, data in files.items():
            if data is not None:
                path = self.repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        inventory.git(self.repo, "-c", "core.autocrlf=false", "add", "-A")
        inventory.git(self.repo, "-c", "user.name=t", "-c", "user.email=t@localhost", "commit", "-q", "-m", "t")
        commit = inventory.git(self.repo, "rev-parse", "HEAD").decode().strip()
        common = {"version": "1.0.0", "pr": 1, "commit": commit}
        return inventory.collect(self.repo / "pack", [common | {"name": "地圖", "release": "tiles/a.json"}, common | {"name": "素材", "pack": "pack/plants.json"}])

    def rejects(self, message):
        self.assertIn(message, "\n".join(self.collect()[1]))

    def test_good_packages_pass_and_shared_files_count_once(self):
        data, errors = self.collect()
        self.assertEqual(errors, [])
        self.assertEqual([p["file_count"] for p in data["packages"]], [2, 1])
        self.assertEqual(data["unique_files"], 2)

    def test_changed_content_is_rejected(self):
        self.extra = {"tiles/t1/1.0.0/roads.json": b"{ }\n"}
        self.rejects("大小或摘要不符：roads.json")

    def test_unlisted_file_is_rejected(self):
        self.extra = {"tiles/t1/1.0.0/other.txt": b"x"}
        self.rejects("未列入清單")

    def test_missing_file_is_rejected(self):
        self.extra = {"tiles/t1/1.0.0/roads.json": None}
        self.rejects("缺檔：roads.json")

    def test_missing_licence_is_rejected(self):
        del self.manifest["files"][0]["license"]
        self.rejects("沒有授權：tree_lod0.glb")

    def test_missing_pack_source_is_rejected(self):
        del self.pack["source"]
        self.rejects("沒有來源說明")

    def test_missing_field_is_rejected(self):
        del self.manifest["vertical_datum"]
        self.rejects("vertical_datum")

    def test_wrong_manifest_digest_is_rejected(self):
        self.manifest_sha = "0" * 64
        self.rejects("manifest 摘要不符")

    def test_same_asset_with_other_content_is_rejected(self):
        other = b"bush"
        self.pack["assets"][0]["lods"][0] |= {"bytes": len(other), "sha256": sha(other)}
        self.extra = {"pack/tree_lod0.glb": other}
        self.rejects("同名素材內容不同")

    def test_rebuilt_folder_must_match_exactly(self):
        data, _ = self.collect()
        out = self.repo.parent / "out"
        (out / "t1/1.0.0").mkdir(parents=True)
        (out / "a.json").write_bytes(self.release)
        (out / "t1/1.0.0/manifest.json").write_bytes(dump(self.manifest))
        for name, body in self.real.items():
            (out / "t1/1.0.0" / name).write_bytes(body)
        self.assertEqual(inventory.rebuilt(data, "地圖", out), [])
        (out / "extra").write_bytes(b"x")
        (out / "t1/1.0.0/roads.json").write_bytes(b"[]")
        self.assertEqual(len(inventory.rebuilt(data, "地圖", out)), 2)
        self.assertEqual(inventory.rebuilt(data, "沒有", out), ["沒有套件：沒有"])


if __name__ == "__main__":
    unittest.main()
