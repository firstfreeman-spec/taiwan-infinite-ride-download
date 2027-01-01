"""座標轉換與網格編號，規格見 docs/MAP_INTERFACE.md。"""

import math
from functools import cache

import pyproj
from pyproj import Transformer

PROJECTED = "EPSG:3826"  # TWD97 / TM2 zone 121

# 禁止 PROJ 連網抓取格網，確保各機器結果相同
pyproj.network.set_network_enabled(False)


@cache
def _transformer(source: str, target: str) -> Transformer:
    return Transformer.from_crs(source, target, always_xy=True)


def to_projected(lon: float, lat: float, source: str = "EPSG:4326") -> tuple[float, float]:
    """經緯度轉 EPSG:3826 的 (E, N)。

    WGS84 與 TWD97 在此視為等同，屬近似；來源若是 TWD97 經緯度請傳 EPSG:3824。
    """
    return _transformer(source, PROJECTED).transform(lon, lat, errcheck=True)


def to_geographic(e: float, n: float, target: str = "EPSG:4326") -> tuple[float, float]:
    """EPSG:3826 的 (E, N) 轉 (經度, 緯度)。"""
    return _transformer(PROJECTED, target).transform(e, n, errcheck=True)


def tile_id(e: float, n: float) -> str:
    """1 km 網格編號：西、南邊界含，東、北邊界不含。"""
    return f"tw121_{math.floor(e / 1000)}_{math.floor(n / 1000)}"
