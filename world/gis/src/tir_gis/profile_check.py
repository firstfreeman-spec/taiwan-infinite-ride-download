"""路面與地形三角網的高差。計算全部轉折點，不靠取樣。"""

import numpy as np


def triangle_heights(grid: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """回傳兩種對角線切法的高程，形狀 2×N。grid row 0 最南，x、y 為格內公尺。"""
    c = np.clip(np.floor(x).astype(int), 0, grid.shape[1] - 2)
    r = np.clip(np.floor(y).astype(int), 0, grid.shape[0] - 2)
    u, v = x - c, y - r
    sw, se, nw, ne = grid[r, c], grid[r, c + 1], grid[r + 1, c], grid[r + 1, c + 1]
    rising = np.where(u > v, sw + u * (se - sw) + v * (ne - se), sw + v * (nw - sw) + u * (ne - nw))
    falling = np.where(u + v <= 1, sw + u * (se - sw) + v * (nw - sw), ne + (1 - u) * (nw - ne) + (1 - v) * (se - ne))
    return np.stack([rising, falling])


def breakpoints(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """線段 a→b 穿過 1 m 格線與兩種對角線的位置，另含兩端。

    兩點之間路面與地形都是直線，因此最大高差必在這些點上。
    """
    found = [np.array([0.0, 1.0])]
    for w in ((1, 0), (0, 1), (1, 1), (1, -1)):
        start, stop = float(np.dot(a[:2], w)), float(np.dot(b[:2], w))
        if start != stop:
            marks = np.arange(np.ceil(min(start, stop)), np.floor(max(start, stop)) + 1)
            found.append(np.clip((marks - start) / (stop - start), 0, 1))
    t = np.unique(np.concatenate(found))
    return a + t[:, None] * (b - a)


def compare(lines: list[tuple[np.ndarray, np.ndarray]], tiles: list[tuple[np.ndarray, int, int]]) -> dict:
    """lines 為 E、N、H 線段；tiles 為 (高程, 西界, 南界)。回傳最大高差與位置。"""
    points = np.concatenate([breakpoints(a, b) for a, b in lines])
    worst = np.full(len(points), -1.0)
    for grid, west, south in tiles:
        x, y = points[:, 0] - west, points[:, 1] - south
        inside = (x >= 0) & (y >= 0) & (x <= grid.shape[1] - 1) & (y <= grid.shape[0] - 1)
        gap = np.abs(triangle_heights(grid, x[inside], y[inside]) - points[inside, 2]).max(axis=0)
        worst[inside] = np.maximum(worst[inside], gap)
    k = int(worst.argmax())
    return {
        "max_m": round(float(worst[k]), 6), "at_en": [round(float(v), 3) for v in points[k, :2]],
        "points": len(points), "outside": int((worst < 0).sum()),
    }
