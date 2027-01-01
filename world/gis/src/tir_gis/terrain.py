"""20 m 來源內插成 1 m 格點。全程整數運算，不同機器重跑結果相同。"""

import numpy as np

STEP = 20
_SCALE = 2 * STEP**3


def _weights(offsets: np.ndarray) -> np.ndarray:
    """Catmull-Rom 權重乘以 _SCALE 後的整數，offsets 為格內 0–19 m。"""
    t, s = offsets.astype(np.int64), STEP
    return np.stack(
        [
            -(t**3) + 2 * s * t**2 - s**2 * t,
            3 * t**3 - 5 * s * t**2 + 2 * s**3,
            -3 * t**3 + 4 * s * t**2 + s**2 * t,
            t**3 - s * t**2,
        ]
    )


def _along(source: np.ndarray, coords: np.ndarray, origin: int) -> np.ndarray:
    """沿第 0 軸內插。"""
    index, offset = np.divmod(coords - origin, STEP)
    if index.min() < 1 or index.max() + 2 >= source.shape[0]:
        raise ValueError("來源緩衝不足，無法內插")
    return sum(w[:, None] * source[index + k - 1] for k, w in enumerate(_weights(offset)))


def resample_mm(source_cm: np.ndarray, e0: int, n0: int, e: np.ndarray, n: np.ndarray) -> np.ndarray:
    """source_cm[row, col] 為公分整數，row 0 最南。回傳 e×n 格點的公釐整數。"""
    if not np.issubdtype(source_cm.dtype, np.integer):
        raise TypeError("來源必須是整數公分")
    rows = _along(source_cm.astype(np.int64), n, n0)
    total = _along(rows.T, e, e0).T * 10
    unit = _SCALE * _SCALE
    return (total + unit // 2) // unit
