"""讀取內政部 20 m DTM 分幅檔：Big5 編碼的 .hdr 與文字 .grd（每列 E N H）。"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.ndimage import binary_dilation, binary_fill_holes

STEP = 20
VERTICAL = "TWVD2001"
HORIZONTAL = ("TWD97[2010]", "TWD97[2020]")


class DtmError(ValueError):
    """來源不符規格，必須拒收。"""


@dataclass(frozen=True)
class Header:
    sheet: str
    name: str
    horizontal: str
    vertical: str
    points: int
    method: str
    source_date: str


@dataclass(frozen=True)
class Mosaic:
    """values[row, col]：row 0 為最南列，col 0 為最西行；NaN 為缺值。"""

    e0: int
    n0: int
    values: np.ndarray
    overlap_points: int
    overlap_max_diff: float

    def window(self, e_min: int, n_min: int, e_max: int, n_max: int, sea_edge: float = 0) -> np.ndarray:
        """取出含兩端的範圍。超出涵蓋或有缺值即拒收。sea_edge 大於 0 時，與圖幅外相連、且岸邊不高於 sea_edge 公尺的缺值視為海面 0 m。"""
        if any(v % STEP for v in (e_min, n_min, e_max, n_max)):
            raise DtmError(f"範圍必須是 {STEP} m 的整數倍")
        c0, r0 = (e_min - self.e0) // STEP, (n_min - self.n0) // STEP
        c1, r1 = (e_max - self.e0) // STEP, (n_max - self.n0) // STEP
        if sea_edge > 0:
            return self._with_sea(r0, r1, c0, c1, sea_edge)
        rows, cols = self.values.shape
        if c0 < 0 or r0 < 0 or c1 >= cols or r1 >= rows or c1 < c0 or r1 < r0:
            raise DtmError("範圍超出圖幅涵蓋")
        part = self.values[r0 : r1 + 1, c0 : c1 + 1]
        missing = int(np.isnan(part).sum())
        if missing:
            raise DtmError(f"範圍內有 {missing} 個缺值")
        return part

    def patched(self, spots: list) -> "Mosaic":
        """把指明座標的單格缺值補成周圍八點平均。八點必須都有資料，否則拒收。"""
        values = self.values.copy()
        for e, n in spots:
            if e % STEP or n % STEP:
                raise DtmError(f"補值座標不在格點上：{[e, n]}")
            c, r = (int(e) - self.e0) // STEP, (int(n) - self.n0) // STEP
            around = self.values[max(r - 1, 0) : r + 2, max(c - 1, 0) : c + 2]
            if r < 1 or c < 1 or around.shape != (3, 3) or not np.isnan(around[1, 1]) or np.isnan(around).sum() != 1:
                raise DtmError(f"不是單格缺值，不可補值：{[e, n]}")
            values[r, c] = round(float(np.nanmean(around)), 2)
        return Mosaic(self.e0, self.n0, values, self.overlap_points, self.overlap_max_diff)

    def _with_sea(self, r0: int, r1: int, c0: int, c1: int, sea_edge: float) -> np.ndarray:
        rows, cols = self.values.shape
        pad = [(max(-r0, 0) + 1, max(r1 + 1 - rows, 0) + 1), (max(-c0, 0) + 1, max(c1 + 1 - cols, 0) + 1)]
        whole = np.pad(self.values, pad, constant_values=np.nan)
        gap = np.isnan(whole)
        r, c = r0 + pad[0][0], c0 + pad[1][0]
        near = np.s_[r - 1 : r + r1 - r0 + 2, c - 1 : c + c1 - c0 + 2]
        if (binary_fill_holes(~gap) & gap)[near].any():  # 範圍外的缺值用不到，不管
            raise DtmError("陸地內有缺值，不可當成海面")
        shore = binary_dilation(gap[near], np.ones((3, 3), bool)) & ~gap[near]
        high = float(whole[near][shore].max(initial=0))
        if high > sea_edge:
            raise DtmError(f"缺值旁的地面高 {high:.2f} m，超過 {sea_edge} m，不像海岸")
        part = whole[r : r + r1 - r0 + 1, c : c + c1 - c0 + 1]
        return np.where(np.isnan(part), 0.0, part)

    def interior_gaps(self) -> list[tuple[int, int]]:
        """被有效值包圍的缺值座標 (E, N)。海域與縣界外不算。"""
        valid = ~np.isnan(self.values)
        gaps = binary_fill_holes(valid) & ~valid
        return [(self.e0 + int(c) * STEP, self.n0 + int(r) * STEP) for r, c in np.argwhere(gaps)]


def read_header(path: Path) -> Header:
    lines = [s.strip() for s in path.read_bytes().decode("big5", "replace").splitlines()]
    if len(lines) < 20:
        raise DtmError(f"{path.name} 檔頭欄位不足")
    if lines[2] not in HORIZONTAL:
        raise DtmError(f"{path.name} 平面基準未知：{lines[2] or '空白'}")
    if lines[3] != VERTICAL:
        raise DtmError(f"{path.name} 高程基準不是 {VERTICAL}：{lines[3] or '空白'}")
    if lines[5] != str(STEP) or lines[6] != str(STEP):
        raise DtmError(f"{path.name} 網格間距不是 {STEP} m")
    return Header(lines[1], lines[0], lines[2], lines[3], int(lines[7]), lines[12], lines[19])


def read_points(path: Path) -> np.ndarray:
    """回傳 N×3 的 E、N、H。點數以實際內容為準，檔頭點數不可靠。"""
    try:
        data = np.array(path.read_bytes().split(), dtype=np.float64)
    except ValueError as error:
        raise DtmError(f"{path.name} 含非數值內容") from error
    if data.size == 0 or data.size % 3:
        raise DtmError(f"{path.name} 欄數不完整")
    points = data.reshape(-1, 3)
    if not np.isfinite(points).all():
        raise DtmError(f"{path.name} 含非有限值")
    if (points[:, :2] % STEP).any():
        raise DtmError(f"{path.name} 有座標不在 {STEP} m 格點上")
    return points


def read_sheets(directory: Path, sheets: list[str] | None = None) -> list[tuple[Header, np.ndarray]]:
    paths = sorted(directory.glob("*.hdr"))
    if sheets is not None:
        paths = [directory / f"{sheet}dem.hdr" for sheet in sheets]
    if not paths:
        raise DtmError(f"{directory} 沒有圖幅")
    return [(read_header(p), read_points(p.with_suffix(".grd"))) for p in paths]


def build_mosaic(
    sheets: list[tuple[Header, np.ndarray]], *, allow_mixed: bool = False, tolerance: float = 0.02
) -> Mosaic:
    """合併圖幅。平面基準混用或重疊高差超過容差即拒收。"""
    datums = {header.horizontal for header, _ in sheets}
    if len(datums) != 1 and not allow_mixed:
        raise DtmError(f"平面基準混用：{'、'.join(sorted(datums))}")
    lows = np.min([p[:, :2].min(axis=0) for _, p in sheets], axis=0).astype(int)
    highs = np.max([p[:, :2].max(axis=0) for _, p in sheets], axis=0).astype(int)
    cols, rows = (highs - lows) // STEP + 1
    values = np.full((rows, cols), np.nan)
    low, high = values.copy(), values.copy()  # 每點所有圖幅的極值
    overlap, worst = 0, 0.0
    for header, points in sheets:
        index = ((points[:, :2] - lows) // STEP).astype(int)
        col, row = index[:, 0], index[:, 1]
        if np.unique(row * cols + col).size != len(points):
            raise DtmError(f"{header.sheet} 有重複座標")
        both = ~np.isnan(values[row, col])
        low[row, col] = np.fmin(low[row, col], points[:, 2])
        high[row, col] = np.fmax(high[row, col], points[:, 2])
        if both.any():
            overlap += int(both.sum())
            # 取整到微米，避免浮點誤差誤拒恰等於容差的高差
            worst = max(worst, round(float((high[row, col] - low[row, col]).max()), 6))
            if worst > tolerance:
                raise DtmError(f"{header.sheet} 重疊高差 {worst:.3f} m 超過容差")
        values[row, col] = points[:, 2]
    return Mosaic(int(lows[0]), int(lows[1]), values, overlap, worst)
