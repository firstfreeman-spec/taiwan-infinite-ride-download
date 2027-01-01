"""核對 Phase 1 地圖與素材套件，產生版本清單。只用 Python 標準函式庫與 git，不需下載 LFS 檔。

python inventory.py write              依 sources.json 讀取固定提交，寫出 inventory.json
python inventory.py check              重新核對，並確認與已提交的 inventory.json 相同
python inventory.py rebuilt 名稱 資料夾   比對重新產生的檔案
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
POINTER = re.compile(rb"version https://git-lfs\.github\.com/spec/v1\noid sha256:([0-9a-f]{64})\nsize (\d+)\n")
FIELDS = ("schema_version", "tile_id", "version", "origin_enh", "crs", "vertical_datum", "route_revision", "engine_build", "neighbors", "files")


def git(repo: Path, *args: str, data: bytes | None = None) -> bytes:
    done = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True)
    if done.returncode:
        raise ValueError(f"git {args[0]} 失敗：{done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout


def folder(repo: Path, commit: str, path: str) -> dict[str, tuple[int, str, bytes]]:
    """某提交某資料夾的全部檔案：相對路徑 → 大小、SHA-256、內容。LFS 檔取指標所記的值。"""
    rows = [x.split(b"\t", 1) for x in git(repo, "ls-tree", "-r", "-z", "--full-tree", commit, "--", path + "/").split(b"\0") if x]
    names = [str(PurePosixPath(name.decode()).relative_to(path)) for _, name in rows]
    raw = git(repo, "cat-file", "--batch", data=b"\n".join(meta.split()[2] for meta, _ in rows) + b"\n") if rows else b""
    out, at = {}, 0
    for name in names:
        end = raw.index(b"\n", at)
        size = int(raw[at:end].split()[2])
        body = raw[end + 1 : end + 1 + size]
        at = end + size + 2
        pointer = POINTER.fullmatch(body)
        out[name] = (int(pointer[2]), pointer[1].decode(), b"") if pointer else (size, hashlib.sha256(body).hexdigest(), body)
    return out


def compare(have: dict, listed: list[dict], own: str, say) -> list[dict]:
    """清單與實際檔案必須一對一，大小與摘要相同，且每檔都有授權。"""
    names = [x["path"] for x in listed]
    if len(set(names)) != len(names):
        say("清單有重複檔名")
    if extra := sorted(set(have) - set(names) - {own}):
        say(f"未列入清單：{extra}")
    for x in listed:
        if x["path"] not in have:
            say(f"缺檔：{x['path']}")
        elif have[x["path"]][:2] != (x["bytes"], x["sha256"]):
            say(f"大小或摘要不符：{x['path']}")
        if not x.get("license"):
            say(f"沒有授權：{x['path']}")
    return [{k: x.get(k) for k in ("path", "bytes", "sha256", "license")} for x in sorted(listed, key=lambda x: x["path"])]


def tiles(repo: Path, source: dict, say) -> dict:
    """地圖：候選清單 → manifest → 檔案。"""
    commit, release = source["commit"], PurePosixPath(source["release"])
    raw = git(repo, "show", f"{commit}:{release}")
    data = json.loads(raw)
    if data["version"] != source["version"]:
        say(f"候選清單版本為 {data['version']}")
    parts = []
    for item in data["manifests"]:
        inner = PurePosixPath(item["path"])
        have = folder(repo, commit, str(release.parent / inner.parent))
        if inner.name not in have:
            say(f"缺 manifest：{inner}")
            continue
        if have[inner.name][1] != item["sha256"]:
            say(f"manifest 摘要不符：{inner}")
        manifest = json.loads(have[inner.name][2])
        if missing := [k for k in FIELDS if k not in manifest]:
            say(f"{inner} 缺欄位：{missing}")
        if manifest.get("version") != source["version"]:
            say(f"{inner} 版本不符")
        files = compare(have, manifest["files"], inner.name, lambda text: say(f"{inner.parent}：{text}"))
        parts.append({"folder": str(inner.parent), "manifest": inner.name, "manifest_sha256": item["sha256"], "synthetic": manifest.get("synthetic"),
                      "engine_build": manifest.get("engine_build"), "files": files})
    return {"status": data["status"], "release": [release.name, hashlib.sha256(raw).hexdigest()], "parts": parts}


def pack(repo: Path, source: dict, say) -> dict:
    """素材：說明檔 → 各 LOD。授權寫在說明檔，適用全部檔案。"""
    path = PurePosixPath(source["pack"])
    have = folder(repo, source["commit"], str(path.parent))
    if path.name not in have:
        raise ValueError(f"缺說明檔：{path}")
    data = json.loads(have[path.name][2])
    if data["version"] != source["version"]:
        say(f"說明檔版本為 {data['version']}")
    if not data.get("source"):
        say("沒有來源說明")
    listed = [x | {"license": data.get("license")} for a in data["assets"] for x in a["lods"]]
    files = compare(have, listed, path.name, say)
    return {"status": "candidate", "parts": [{"folder": str(path.parent), "manifest": path.name, "manifest_sha256": have[path.name][1],
                                              "source": data.get("source"), "blender": data.get("blender"), "files": files}]}


def collect(repo: Path, sources: list[dict]) -> tuple[dict, list[str]]:
    errors, packages, seen = [], [], {}
    for source in sources:
        say = lambda text, name=source["name"]: errors.append(f"{name}：{text}")
        try:
            made = tiles(repo, source, say) if "release" in source else pack(repo, source, say)
        except (ValueError, KeyError) as error:
            say(f"無法讀取：{error}")
            continue
        files = [x for p in made["parts"] for x in p["files"]]
        packages.append({k: source[k] for k in ("name", "version", "pr", "commit")} | {
            "file_count": len(files), "bytes": sum(x["bytes"] for x in files)} | made)
        # 地圖內的植物檔必須與素材包同名同內容
        for x in files:
            if "_lod" in x["path"] and seen.setdefault(x["path"], x["sha256"]) != x["sha256"]:
                say(f"與其他套件的同名素材內容不同：{x['path']}")
    unique = {x["sha256"]: x["bytes"] for p in packages for part in p["parts"] for x in part["files"]}
    return {"note": "草稿，未核准發布", "unique_files": len(unique), "unique_bytes": sum(unique.values()), "packages": packages}, errors


def rebuilt(data: dict, name: str, root: Path) -> list[str]:
    """重新產生到空資料夾的結果須與清單完全相同，不多不少。"""
    package = next((p for p in data["packages"] if p["name"] == name), None)
    if not package:
        return [f"沒有套件：{name}"]
    expected = dict([package["release"]]) if "release" in package else {}
    for part in package["parts"]:
        base = part["folder"] + "/" if "release" in package else ""
        expected |= {base + part["manifest"]: part["manifest_sha256"]} | {base + x["path"]: x["sha256"] for x in part["files"]}
    made = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}
    return [f"缺檔、多出或不同：{k}" for k in sorted(expected.keys() | made.keys()) if expected.get(k) != made.get(k)]


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    target = HERE / "inventory.json"
    if argv[:1] == ["rebuilt"] and len(argv) == 3:
        errors = rebuilt(json.loads(target.read_text(encoding="utf-8")), argv[1], Path(argv[2]))
        label = argv[1]
    elif argv in (["write"], ["check"]):
        data, errors = collect(HERE, json.loads((HERE / "sources.json").read_text(encoding="utf-8")))
        text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
        if argv == ["write"] and not errors:
            target.write_bytes(text.encode("utf-8"))
        elif argv == ["check"] and (not target.is_file() or target.read_bytes() != text.encode("utf-8")):
            errors.append("inventory.json 與重新核對的結果不同")
        for p in data["packages"]:
            print(f"{p['name']} {p['version']}｜PR #{p['pr']}｜{p['commit'][:7]}｜{p['file_count']} 檔｜{p['bytes'] / 1e6:.1f} MB")
        print(f"去除重複後 {data['unique_files']} 檔，{data['unique_bytes'] / 1e6:.1f} MB")
        label = "清單核對"
    else:
        print(__doc__)
        return 2
    for error in errors:
        print("錯誤：", error)
    print(label, "失敗" if errors else "通過")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
