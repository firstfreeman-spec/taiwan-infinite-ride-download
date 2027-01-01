"""確認 GDAL 與 Shapefile 讀寫可用，且座標落點符合規格。"""

import numpy as np
import rasterio
import shapefile
from rasterio.transform import from_origin

from tir_gis import cli


def test_geotiff_float32_epsg3826_point_registration(tmp_path):
    path = tmp_path / "t.tif"
    data = np.arange(12, dtype=np.float32).reshape(3, 4) + 0.25
    # 格點對齊像素中心：左上格點為 (286000, 2594002)
    transform = from_origin(286000 - 0.5, 2594002 + 0.5, 1, 1)
    profile = dict(driver="GTiff", width=4, height=3, count=1, dtype="float32", crs="EPSG:3826", transform=transform)
    with rasterio.open(path, "w", **profile) as out:
        out.write(data, 1)
        out.update_tags(AREA_OR_POINT="Point")
    with rasterio.open(path) as source:
        assert source.crs.to_epsg() == 3826
        assert source.tags()["AREA_OR_POINT"] == "Point"
        assert source.xy(0, 0) == (286000, 2594002)
        assert source.xy(2, 3) == (286003, 2594000)
        np.testing.assert_array_equal(source.read(1), data)


def test_shapefile_utf8_attributes(tmp_path):
    line = [[286118.874, 2594944.467], [286124.109, 2595000.0]]
    with shapefile.Writer(str(tmp_path / "r"), shapeType=shapefile.POLYLINE, encoding="utf-8") as out:
        out.field("ROADNUM", "C", 36)
        out.line([line])
        out.record("台9")
    with shapefile.Reader(str(tmp_path / "r"), encoding="utf-8") as source:
        item = source.shapeRecord(0)
        assert item.record["ROADNUM"] == "台9"
        np.testing.assert_allclose(item.shape.points, line, atol=1e-9)


def test_doctor_reports_offline_proj():
    report = cli.doctor()
    assert report["proj_network"] is False
    assert report["epsg_3826"] == "TWD97 / TM2 zone 121"
    assert report["sample_enu"][0] == 250000
