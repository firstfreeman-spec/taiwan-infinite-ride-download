import math

import pytest

from tir_gis import crs


def reference(lat, lon):
    """獨立的橫麥卡托級數公式（GRS80、中央經線 121、尺度 0.9999），不經過 PROJ。"""
    a, f = 6378137.0, 1 / 298.257222101
    e2 = f * (2 - f)
    p = math.radians(lat)
    s, c, t = math.sin(p), math.cos(p), math.tan(p) ** 2
    ep = e2 / (1 - e2)
    cc = ep * c * c
    d = math.radians(lon - 121) * c
    v = a / math.sqrt(1 - e2 * s * s)
    m = a * (
        (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * p
        - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024) * math.sin(2 * p)
        + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * p)
        - 35 * e2**3 / 3072 * math.sin(6 * p)
    )
    east = v * (d + (1 - t + cc) * d**3 / 6 + (5 - 18 * t + t * t + 72 * cc - 58 * ep) * d**5 / 120)
    north = m + v * math.tan(p) * (
        d * d / 2 + (5 - t + 9 * cc + 4 * cc * cc) * d**4 / 24 + (61 - 58 * t + t * t + 600 * cc - 330 * ep) * d**6 / 720
    )
    return 250000 + 0.9999 * east, 0.9999 * north


POINTS = [(23.4565, 121.3535), (22.0, 120.8), (25.2, 121.6), (23.97, 121.0)]


@pytest.mark.parametrize(("lat", "lon"), POINTS)
@pytest.mark.parametrize("source", ["EPSG:4326", "EPSG:3824"])
def test_projection_matches_independent_formula(lat, lon, source):
    e, n = crs.to_projected(lon, lat, source)
    re, rn = reference(lat, lon)
    assert math.hypot(e - re, n - rn) < 0.001


@pytest.mark.parametrize(("lat", "lon"), POINTS)
def test_round_trip_within_one_millimetre(lat, lon):
    e, n = crs.to_projected(lon, lat)
    e2, n2 = crs.to_projected(*crs.to_geographic(e, n))
    assert math.hypot(e - e2, n - n2) < 0.001


def test_tile_id_boundaries():
    assert crs.tile_id(250000, 2650000) == "tw121_250_2650"
    assert crs.tile_id(249999.999, 2649999.999) == "tw121_249_2649"
    assert crs.tile_id(286124.109, 2595000) == "tw121_286_2595"
