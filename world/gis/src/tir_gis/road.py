"""道路中線、縱坡剖面與路基修整。座標單位為公尺，皆先取整到 1 mm。"""

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

SPACING = 2.0


@dataclass(frozen=True)
class Road:
    enh: np.ndarray  # N×3
    width: float
    speed: float

    @property
    def lengths(self) -> np.ndarray:
        d = np.diff(self.enh[:, :2], axis=0)
        return np.sqrt(d[:, 0] ** 2 + d[:, 1] ** 2)

    @property
    def mileage(self) -> np.ndarray:
        return np.concatenate([[0.0], np.cumsum(self.lengths)])


def _cumulative(points: np.ndarray) -> np.ndarray:
    d = np.diff(points, axis=0)
    return np.concatenate([[0.0], np.cumsum(np.sqrt(d[:, 0] ** 2 + d[:, 1] ** 2))])


def centreline(dense: np.ndarray, border_e: int) -> np.ndarray:
    """等距重採樣，並在 border_e 插入精確落在格線上的節點。"""
    s = _cumulative(dense)
    at = np.linspace(0, s[-1], round(s[-1] / SPACING) + 1)
    points = np.stack([np.interp(at, s, dense[:, k]) for k in (0, 1)], axis=1)
    side = dense[:, 0] >= border_e
    crossing = np.flatnonzero(side[1:] != side[:-1])
    if len(crossing) != 1:
        raise ValueError(f"中線跨越格線 {len(crossing)} 次，應為一次")
    a, b = dense[crossing[0]], dense[crossing[0] + 1]
    ratio = (border_e - a[0]) / (b[0] - a[0])
    border = np.array([border_e, a[1] + ratio * (b[1] - a[1])])
    points = np.round(points, 3)
    distance = np.sqrt(((points - border) ** 2).sum(axis=1))
    distance[[0, -1]] = np.inf  # 不移除路線端點
    points = points[distance >= SPACING / 2]  # 避免產生過短的邊
    after = int(np.argmax(points[:, 0] >= border_e))
    return np.insert(points, after, np.round(border, 3), axis=0)


def bilinear(grid: np.ndarray, e0: int, n0: int, e: np.ndarray, n: np.ndarray) -> np.ndarray:
    x, y = np.asarray(e) - e0, np.asarray(n) - n0
    c = np.clip(np.floor(x).astype(int), 0, grid.shape[1] - 2)
    r = np.clip(np.floor(y).astype(int), 0, grid.shape[0] - 2)
    u, v = x - c, y - r
    low = grid[r, c] * (1 - u) + grid[r, c + 1] * u
    high = grid[r + 1, c] * (1 - u) + grid[r + 1, c + 1] * u
    return low * (1 - v) + high * v


def profile(points: np.ndarray, grid: np.ndarray, e0: int, n0: int, half_window: float = 50.0) -> np.ndarray:
    """沿整條路線取地形高，兩次移動平均後得到路面高程。"""
    s = _cumulative(points)
    at = np.linspace(0, s[-1], round(s[-1]) + 1)
    e, n = (np.interp(at, s, points[:, k]) for k in (0, 1))
    z = bilinear(grid, e0, n0, e, n)
    half = round(half_window)
    for _ in range(2):
        padded = np.pad(z, half, mode="edge")
        total = np.concatenate([[0.0], np.cumsum(padded)])
        z = (total[2 * half + 1 :] - total[: -2 * half - 1]) / (2 * half + 1)
    return np.round(np.interp(s, at, z), 3)


def grade_terrain(grid: np.ndarray, e0: int, n0: int, road: Road, shoulder: float = 1.5, slope: float = 18.0) -> np.ndarray:
    """路面與路肩貼合剖面，外側以平滑曲線接回原地形。"""
    flat = road.width / 2 + shoulder
    reach = flat + slope
    out = grid.copy()
    line = road.enh
    low = np.floor(line[:, :2].min(axis=0) - reach).astype(int)
    high = np.ceil(line[:, :2].max(axis=0) + reach).astype(int)
    c0, r0 = max(low[0] - e0, 0), max(low[1] - n0, 0)
    c1, r1 = min(high[0] - e0 + 1, grid.shape[1]), min(high[1] - n0 + 1, grid.shape[0])
    rr, cc = np.mgrid[r0:r1, c0:c1]
    rr, cc = rr.ravel(), cc.ravel()
    cells = np.stack([cc + e0, rr + n0], axis=1).astype(float)
    near, index = cKDTree(line[:, :2]).query(cells, distance_upper_bound=reach + SPACING)
    keep = np.isfinite(near)
    cells, rr, cc, index = cells[keep], rr[keep], cc[keep], index[keep]
    best, height = np.full(len(cells), np.inf), np.zeros(len(cells))
    for k in (index - 1, index):  # 最近節點兩側的線段
        k = np.clip(k, 0, len(line) - 2)
        a, b = line[k], line[k + 1]
        d = b[:, :2] - a[:, :2]
        t = np.clip(((cells - a[:, :2]) * d).sum(axis=1) / (d * d).sum(axis=1), 0, 1)
        gap = cells - a[:, :2] - t[:, None] * d
        distance = np.sqrt((gap * gap).sum(axis=1))
        closer = distance < best
        best[closer] = distance[closer]
        height[closer] = (a[:, 2] + t * (b[:, 2] - a[:, 2]))[closer]
    t = np.clip((best - flat) / slope, 0, 1)
    blend = t * t * (3 - 2 * t)
    out[rr, cc] = height * (1 - blend) + out[rr, cc] * blend
    return np.round(out, 3)
