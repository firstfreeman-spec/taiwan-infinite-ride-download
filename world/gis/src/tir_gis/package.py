"""寫出區塊套件與候選清單，格式見 docs/ASSET_FORMAT.md。"""

import hashlib
import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

SIZE = 1000


def write_json(path: Path, data) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=1, allow_nan=False)
    path.write_bytes((text + "\n").encode("utf-8"))


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_terrain(path: Path, heights: np.ndarray, west: int, north: int) -> None:
    """heights 為 row 0 最南；檔案為北向上，格點對齊像素中心。"""
    if np.isnan(heights).any():
        raise ValueError("地形不可有缺值")
    rows, cols = heights.shape
    profile = dict(
        driver="GTiff", width=cols, height=rows, count=1, dtype="float32", crs="EPSG:3826",
        transform=from_origin(west - 0.5, north + 0.5, 1, 1), compress="deflate", predictor=3, zlevel=9,
    )
    with rasterio.open(path, "w", **profile) as out:
        out.write(heights[::-1].astype(np.float32), 1)
        out.update_tags(AREA_OR_POINT="Point")


def write_landcover(path: Path, classes: np.ndarray, west: int, north: int) -> None:
    """classes 為 row 0 最南的 uint8 分類，格點與 terrain.tif 相同。"""
    rows, cols = classes.shape
    profile = dict(
        driver="GTiff", width=cols, height=rows, count=1, dtype="uint8", crs="EPSG:3826",
        transform=from_origin(west - 0.5, north + 0.5, 1, 1), compress="deflate", zlevel=9,
    )
    with rasterio.open(path, "w", **profile) as out:
        out.write(classes[::-1], 1)
        out.update_tags(AREA_OR_POINT="Point")


def write_manifest(folder: Path, meta: dict, licenses: dict[str, str]) -> str:
    files = [
        {"path": name, "bytes": (folder / name).stat().st_size, "sha256": digest(folder / name), "license": licenses[name]}
        for name in sorted(licenses)
    ]
    write_json(folder / "manifest.json", meta | {"files": files})
    return digest(folder / "manifest.json")
