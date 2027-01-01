"""珊瑚礁岩的可接續貼圖：溶蝕坑、坑間的尖稜、細孔。對照小琉球島上的礁岩照片調整：
岩面是中性的灰色，凹處近黑，稜上有灰白的斑點。

同一組貼圖也用在地面的礁岩平台，凹凸圖綠色朝上。

用法：python texture.py <輸出資料夾>   （opencv、scipy）
"""

import sys
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial import cKDTree

N = 1024


def noise(cells, rng):
    """可接續的起伏，平均 0、標準差 1。"""
    grid = np.pad(rng.standard_normal((cells, cells)), 4, mode="wrap").astype("f4")
    k = N // cells if N % cells == 0 else N / cells
    out = cv2.resize(grid, (round((cells + 8) * k),) * 2, interpolation=cv2.INTER_CUBIC)
    a = round(4 * k)
    out = out[a : a + N, a : a + N]
    return (out - out.mean()) / out.std()


def pits(count, rng, x, y):
    """離最近兩個坑中心的距離，以平均坑距為單位；以及每個坑的深淺。"""
    p = rng.uniform(0, 1, (count, 2))
    all_ = np.vstack([p + (i, j) for i in (-1, 0, 1) for j in (-1, 0, 1)])
    away, which = cKDTree(all_).query(np.stack([x, y], axis=-1), k=2, workers=-1)
    return away * np.sqrt(count), rng.uniform(0, 1, count)[which[..., 0] % count]


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(31)
    y, x = np.mgrid[:N, :N] / N
    x, y = x + 0.004 * noise(16, rng) + 0.0016 * noise(64, rng), y + 0.004 * noise(16, rng) + 0.0016 * noise(64, rng)
    h = 0.35 * noise(8, rng) + 0.22 * noise(16, rng) + 0.10 * noise(64, rng)
    deep = np.zeros((N, N))
    for count, size, depth in ((130, 0.62, 1.7), (620, 0.62, 1.15), (3200, 0.62, 0.55), (14000, 0.6, 0.2)):
        away, some = pits(count, rng, x, y)
        reach = size * (0.25 + 0.95 * some)
        bowl = np.clip(1 - away[..., 0] / reach, 0, 1) ** 0.6 * (some > 0.15)
        h -= depth * bowl
        deep = np.maximum(deep, bowl * min(1, 0.55 + depth))
    h += 0.05 * noise(256, rng) + 0.03 * rng.standard_normal((N, N))
    wide = cv2.GaussianBlur(np.tile(h, (3, 3)).astype("f4"), (0, 0), 22)[N : 2 * N, N : 2 * N]
    hollow = np.clip((wide - h) / 1.1, 0, 1)
    patch = noise(8, rng)
    colour = np.array((0.225, 0.210, 0.182)) * (1 + 0.16 * patch + 0.10 * noise(32, rng) + 0.26 * noise(256, rng))[..., None]
    pale = np.clip(0.7 * noise(16, rng) + 0.3 * noise(64, rng) - 0.6, 0, 1)[..., None]
    colour = colour * (1 - 0.6 * pale) + np.array((0.42, 0.39, 0.33)) * 0.6 * pale
    fleck = np.clip(0.9 * noise(256, rng) + 0.7 * noise(32, rng) + 0.3 * h - 1.35, 0, 1)[..., None]  # 剛剝落露出的灰白石灰岩
    colour = colour * (1 - 0.75 * fleck) + np.array((0.58, 0.56, 0.50)) * 0.75 * fleck
    dark = np.clip(0.85 * hollow + 0.40 * deep, 0, 0.95)[..., None]
    colour = colour * (1 - dark) + np.array((0.018, 0.017, 0.015)) * dark
    colour = colour * (1 + 0.45 * np.clip((h - wide) / 0.8, 0, 1))[..., None]
    cv2.imwrite(str(out / "coral_color.jpg"), np.rint(np.clip(colour, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 92])
    k = 8.5  # 坑深約 5 cm 時的坡度
    dx, dy = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) / 2 * k, (np.roll(h, -1, 0) - np.roll(h, 1, 0)) / 2 * k
    n = np.dstack([-dx, dy, np.ones_like(h)])
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    cv2.imwrite(str(out / "coral_normal.jpg"), np.rint((n[..., ::-1] * 0.5 + 0.5) * 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 95, cv2.IMWRITE_JPEG_SAMPLING_FACTOR, cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
