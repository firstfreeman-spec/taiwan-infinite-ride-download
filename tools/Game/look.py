"""檢查錄下的畫面：車前路面範圍內不得出現地面的綠色。

python look.py <ride.bgra> [縮小倍數，與 -TirShrink 相同]
"""

import sys

import numpy as np

WIDTH, HEIGHT = 1280, 720


def covered(frame: np.ndarray, shrink: int = 1) -> float:
    """車道內、車頭上方的梯形範圍中，綠色像素的比例。"""
    rows = np.arange(380, 580, 5)  # 再遠會把急彎外側的草地算進來
    hits = total = 0
    for y in rows:
        t = (y - 270) / 450
        strip = frame[y // shrink, np.arange(int(640 - 90 * t), int(640 + 230 * t), 3) // shrink].astype(int)
        blue, green, red = strip[:, 0], strip[:, 1], strip[:, 2]
        hits += int(((green > red * 1.25 + 4) & (green > blue * 1.25 + 4)).sum())
        total += len(strip)
    return hits / total


if __name__ == "__main__":
    k = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    frames = np.memmap(sys.argv[1], np.uint8, "r").reshape(-1, HEIGHT // k, WIDTH // k, 4)
    share = [covered(f, k) for f in frames]
    bad = [i for i, v in enumerate(share) if v > 0.01]
    print(f"畫面 {len(share)} 張，路面被蓋住 {len(bad)} 張，最大比例 {max(share):.3f}", bad[:20])
    sys.exit(1 if bad else 0)
