from itertools import permutations

import numpy as np
import pytest

from tir_gis import cli, dtm


def height(e, n):
    return 200 + (e - 286000) * 0.03 + (n - 2594000) * 0.01


def write_sheet(folder, sheet, e0, n0, cols=6, rows=5, *, datum="TWD97[2020]", vertical="TWVD2001",
                declared=None, skip=(), lift=0.0):
    points = [(e0 + c * 20, n0 + r * 20) for r in range(rows) for c in range(cols)]
    points = [p for p in points if p not in skip]
    count = len(points) if declared is None else declared
    head = ["測試圖幅", sheet, datum, vertical, "5000", "20", "20", str(count), str(cols), str(rows),
            str(e0), str(n0), "10", "LiDAR", "TEST", "1000", "300", "200", "250", "20231002", "測試", "20231101", "測試"]
    (folder / f"{sheet}dem.hdr").write_bytes("\r\n".join(head).encode("big5"))
    body = "".join(f"{e} {n} {height(e, n) + lift:.2f}\r\n" for e, n in points)
    (folder / f"{sheet}dem.grd").write_text(body, encoding="ascii", newline="")


def test_reads_and_merges_adjacent_sheets(tmp_path):
    write_sheet(tmp_path, "00000001", 286000, 2594000)
    write_sheet(tmp_path, "00000002", 286100, 2594000)
    sheets = dtm.read_sheets(tmp_path)
    assert sheets[0][0].name == "測試圖幅"
    mosaic = dtm.build_mosaic(sheets)
    assert mosaic.values.shape == (5, 11)
    assert (mosaic.overlap_points, mosaic.overlap_max_diff) == (5, 0.0)
    part = mosaic.window(286080, 2594020, 286140, 2594060)
    assert part.shape == (3, 4)
    assert part[0, 0] == pytest.approx(height(286080, 2594020), abs=0.005)
    assert part[-1, -1] == pytest.approx(height(286140, 2594060), abs=0.005)


def test_actual_points_win_over_wrong_header_count(tmp_path):
    write_sheet(tmp_path, "00000001", 286000, 2594000, declared=7)
    header, points = dtm.read_sheets(tmp_path)[0]
    assert (header.points, len(points)) == (7, 30)


def test_gap_is_reported_and_window_rejected(tmp_path):
    write_sheet(tmp_path, "00000001", 286000, 2594000, skip={(286040, 2594040)})
    mosaic = dtm.build_mosaic(dtm.read_sheets(tmp_path))
    assert mosaic.interior_gaps() == [(286040, 2594040)]
    with pytest.raises(dtm.DtmError, match="1 個缺值"):
        mosaic.window(286000, 2594000, 286100, 2594080)
    assert mosaic.window(286060, 2594000, 286100, 2594080).size == 15


def test_window_outside_coverage_is_rejected(tmp_path):
    write_sheet(tmp_path, "00000001", 286000, 2594000)
    mosaic = dtm.build_mosaic(dtm.read_sheets(tmp_path))
    for bounds in [(285980, 2594000, 286040, 2594040), (286000, 2594000, 286120, 2594040), (286001, 2594000, 286040, 2594040)]:
        with pytest.raises(dtm.DtmError):
            mosaic.window(*bounds)


@pytest.mark.parametrize("change", [{"vertical": ""}, {"vertical": "TWVD87"}, {"datum": "TWD67"}, {"datum": ""}])
def test_unknown_datum_is_rejected(tmp_path, change):
    write_sheet(tmp_path, "00000001", 286000, 2594000, **change)
    with pytest.raises(dtm.DtmError, match="基準"):
        dtm.read_sheets(tmp_path)


def test_mixed_realizations_are_rejected_by_default(tmp_path):
    write_sheet(tmp_path, "00000001", 286000, 2594000)
    write_sheet(tmp_path, "00000002", 286100, 2594000, datum="TWD97[2010]")
    sheets = dtm.read_sheets(tmp_path)
    with pytest.raises(dtm.DtmError, match="混用"):
        dtm.build_mosaic(sheets)
    assert dtm.build_mosaic(sheets, allow_mixed=True).overlap_points == 5


def test_overlap_beyond_tolerance_is_rejected(tmp_path):
    write_sheet(tmp_path, "00000001", 286000, 2594000)
    write_sheet(tmp_path, "00000002", 286100, 2594000, lift=0.05)
    with pytest.raises(dtm.DtmError, match="重疊高差"):
        dtm.build_mosaic(dtm.read_sheets(tmp_path))


def stack(heights):
    """每個高度一幅，全部落在同一點 (250000, 2600000)。"""
    head = dtm.Header("0", "測試", "TWD97[2020]", "TWVD2001", 1, "10", "20231101")
    return [(head, np.array([[250000.0, 2600000.0, h]])) for h in heights]


@pytest.mark.parametrize("heights", list(permutations([0.0, 0.015, 0.03])))
def test_range_over_three_sheets_is_rejected_in_any_order(heights):
    with pytest.raises(dtm.DtmError, match="0.030 m"):
        dtm.build_mosaic(stack(heights))


@pytest.mark.parametrize("base", [0.0, 200.0, 3828.58])
@pytest.mark.parametrize("heights", [*permutations([0.0, 0.01, 0.02]), (0.0, 0.02), (0.02, 0.0), (0.0, 0.005, 0.015)])
def test_range_up_to_tolerance_is_accepted(base, heights):
    mosaic = dtm.build_mosaic(stack([base + h for h in heights]))
    assert mosaic.overlap_max_diff == pytest.approx(max(heights) - min(heights), abs=1e-6)
    assert mosaic.overlap_points == len(heights) - 1


@pytest.mark.parametrize("heights", [(0.0, 0.021), (0.021, 0.0)])
def test_two_sheets_just_over_tolerance_are_rejected(heights):
    with pytest.raises(dtm.DtmError, match="重疊高差"):
        dtm.build_mosaic(stack([200 + h for h in heights]))


@pytest.mark.parametrize("body", ["", "286000 2594000", "286000 2594000 x", "286000 2594000 nan", "286001 2594000 1"])
def test_damaged_grid_is_rejected(tmp_path, body):
    write_sheet(tmp_path, "00000001", 286000, 2594000)
    (tmp_path / "00000001dem.grd").write_text(body, encoding="ascii")
    with pytest.raises(dtm.DtmError):
        dtm.read_sheets(tmp_path)


def test_inspect_report(tmp_path):
    write_sheet(tmp_path, "00000001", 286000, 2594000, declared=7)
    report = cli.inspect(tmp_path, None, [286000, 2594000, 286100, 2594080])
    assert report["header_count_differs"] == 1
    assert report["window"] == {"bounds": [286000, 2594000, 286100, 2594080], "points": 30, "missing": 0}
    assert np.isclose(report["height_m"][0], 200)
