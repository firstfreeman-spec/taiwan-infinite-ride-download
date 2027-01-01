"""以獨立副本驗證拒收流程，不修改交付原件。"""
from pathlib import Path
import os, shutil
import prepare
import pytest

@pytest.mark.parametrize("case",["version","sha","bytes","missing","extra","manifest"])
def test_reject(tmp_path,case):
    src=Path(os.environ["TIR_RELEASE"])
    root=shutil.copytree(src.parent,tmp_path/"tiles")
    candidate=root/src.name
    manifest=root/prepare.read(candidate)["manifests"][0]["path"]
    road=manifest.parent/"roads.json"
    if case=="version":
        candidate.write_bytes(candidate.read_bytes().replace(b"0.1.0",b"0.2.0"))
    elif case=="sha":
        road.write_bytes(b"X"+road.read_bytes()[1:])
    elif case=="bytes":
        road.write_bytes(b"")
    elif case=="missing":
        road.unlink()
    elif case=="extra":
        (manifest.parent/"unknown.txt").write_text("x")
    else:
        manifest.write_bytes(manifest.read_bytes()+b" ")
    with pytest.raises(ValueError):
        prepare.prepare(candidate,tmp_path/"out")
    assert not (tmp_path/"out").exists()
