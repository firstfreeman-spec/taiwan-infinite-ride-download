"""把下載的 10 m 地表分類裁成環線各格與鄰格，轉到 TWD97，供 export.py 決定市區、農田、樹林與水面的位置。

來源為 Esri / Impact Observatory 的 Sentinel-2 10m Land Use/Land Cover 2025，CC BY 4.0。原始檔只讀不改，也不進儲存庫。
"""

import argparse
import hashlib
from pathlib import Path

import numpy as np
from scipy.ndimage import map_coordinates, uniform_filter

FILES = {
    "51Q_20250101-20251231.tif": "75c01ed9ddf1d68d3d230f9241d4a3a1097f994f45cc0ab887d7bdc2bd2ff3a9",
    "51R_20250101-20251231.tif": "a01c7da908c33289c169abd4999939eac403f9510d42edeedd0c166f7e478ddf",
}
WATER, WOOD, MARSH, CROP, BUILT, BARE, CLOUD, OPEN = 1, 2, 4, 5, 7, 8, 10, 11
CELL, SIDE = 10, 100  # 每格 10 m，每公里 100 格
REACH = 51  # 以約 500 m 見方內的建成比例判斷是不是市區


class Land:
    """kind 與 built 依 [第幾塊, 東, 北] 排列。built 為周圍建成比例，0 至 255。沒有資料處一律為 0。"""

    def __init__(self, tiles: np.ndarray, kind: np.ndarray, built: np.ndarray):
        self.low = tiles.min(axis=0)
        self.where = np.zeros(tiles.max(axis=0) - self.low + 1, int)  # 0 號留給沒有資料的地方
        self.where[tuple((tiles - self.low).T)] = np.arange(1, len(tiles) + 1)
        blank = np.zeros((1, SIDE, SIDE), np.uint8)
        self.kind, self.built = np.concatenate([blank, kind]), np.concatenate([blank, built])

    @classmethod
    def read(cls, path: Path) -> "Land":
        with np.load(path) as f:
            return cls(f["tiles"], f["kind"], f["built"])

    def _at(self, grid: np.ndarray, i: np.ndarray, j: np.ndarray) -> np.ndarray:
        a, b = i // SIDE - self.low[0], j // SIDE - self.low[1]
        ok = (a >= 0) & (b >= 0) & (a < self.where.shape[0]) & (b < self.where.shape[1])
        return grid[np.where(ok, self.where[np.where(ok, a, 0), np.where(ok, b, 0)], 0), i % SIDE, j % SIDE]

    def kinds(self, xy: np.ndarray) -> np.ndarray:
        """各點的分類代碼。"""
        i, j = np.moveaxis(np.floor(np.asarray(xy) / CELL).astype(int), -1, 0)
        return self._at(self.kind, i, j)

    def share(self, xy: np.ndarray) -> np.ndarray:
        """各點周圍的建成比例，0 至 1。"""
        i, j = np.moveaxis(np.floor(np.asarray(xy) / CELL).astype(int), -1, 0)
        return self._at(self.built, i, j) / 255.0

    def part(self, west: int, south: int, at: np.ndarray, *kinds: int) -> np.ndarray:
        """一格內屬於這些分類的程度，0 至 1，邊緣平滑。以 [東, 北] 排列，at 為離西緣與南緣的公尺數。"""
        i, j = np.meshgrid(np.arange(west // CELL - 2, west // CELL + SIDE + 2), np.arange(south // CELL - 2, south // CELL + SIDE + 2), indexing="ij")
        mark = np.isin(self._at(self.kind, i, j), kinds).astype(float)
        q = at / CELL + 1.5  # 格心對齊
        return map_coordinates(mark, np.meshgrid(q, q, indexing="ij"), order=1)


def make(source: Path, tiles: Path, out: Path):
    import rasterio
    from rasterio.transform import from_origin
    from rasterio.warp import Resampling, reproject

    names = {tuple(int(v) for v in x.name.split("_")[1:]) for x in tiles.glob("tw121_*") if x.is_dir()}
    want = np.array(sorted({(e + i, n + j) for e, n in names for i in (-1, 0, 1) for j in (-1, 0, 1)}))
    low, high = want.min(axis=0), want.max(axis=0) + 1
    shape = tuple(((high - low) * SIDE)[::-1])
    grid = np.zeros(shape, np.uint8)
    for name, digest in FILES.items():
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"檔案內容不同：{name}")
        with rasterio.open(source / name) as f:
            part = np.zeros(shape, np.uint8)
            reproject(rasterio.band(f, 1), part, dst_transform=from_origin(low[0] * 1000, high[1] * 1000, CELL, CELL), dst_crs="EPSG:3826", resampling=Resampling.nearest, num_threads=8)
        grid = np.where(grid == 0, part, grid)
    grid = grid[::-1].T  # 改成 [東, 北]
    built = np.rint(uniform_filter((grid == BUILT).astype("<f4"), REACH) * 255).astype(np.uint8)
    cut = lambda g: np.stack([g[(e - low[0]) * SIDE : (e - low[0] + 1) * SIDE, (n - low[1]) * SIDE : (n - low[1] + 1) * SIDE] for e, n in want])
    np.savez_compressed(out, tiles=want, kind=cut(grid), built=cut(built))
    print(len(want), "tiles", {k: round(float((cut(grid) == k).mean()), 3) for k in np.unique(grid)})


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--source", type=Path, required=True)
    a.add_argument("--tiles", type=Path, required=True)
    a.add_argument("out", type=Path)
    x = a.parse_args()
    make(x.source, x.tiles, x.out)
