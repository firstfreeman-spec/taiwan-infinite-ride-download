"""命令列：doctor、inspect、sample-a、tile、verify。"""

import argparse
import json
import platform
import sys
from collections import Counter
from importlib.metadata import version
from pathlib import Path

import numpy as np
import pyproj
import rasterio

from . import crs, dtm, link, ring, sample_a, scene, tiler
from .verify import VerifyError, verify


def doctor() -> dict:
    e, n = crs.to_projected(121.0, 23.5)
    lon, lat = crs.to_geographic(e, n)
    if abs(e - 250000) > 0.001 or abs(lon - 121.0) > 1e-9 or abs(lat - 23.5) > 1e-9:
        raise RuntimeError("EPSG:3826 轉換結果異常")
    packages = ("numpy", "pyproj", "pyshp", "rasterio", "scipy")
    return {
        "python": platform.python_version(),
        "packages": {name: version(name) for name in packages},
        "gdal": rasterio.__gdal_version__,
        "proj": pyproj.proj_version_str,
        "proj_network": pyproj.network.is_network_enabled(),
        "epsg_3826": pyproj.CRS(crs.PROJECTED).name,
        "sample_enu": [round(e, 4), round(n, 4)],
    }


def inspect(directory: Path, sheets: list[str] | None, bounds: list[int] | None) -> dict:
    data = dtm.read_sheets(directory, sheets)
    mosaic = dtm.build_mosaic(data, allow_mixed=True)
    headers = [header for header, _ in data]
    differs = [(h.sheet, h.points, len(p)) for h, p in data if h.points != len(p)]
    gaps = mosaic.interior_gaps()
    report = {
        "sheets": len(data),
        "horizontal": Counter(h.horizontal for h in headers),
        "vertical": Counter(h.vertical for h in headers),
        "source_year": Counter(h.source_date[:4] for h in headers),
        "method": Counter(h.method for h in headers),
        "valid_points": int((~np.isnan(mosaic.values)).sum()),
        "height_m": [float(np.nanmin(mosaic.values)), float(np.nanmax(mosaic.values))],
        "overlap_points": mosaic.overlap_points,
        "overlap_max_diff_m": mosaic.overlap_max_diff,
        "header_count_differs": len(differs),
        "header_count_exceeds_actual": sum(a > b for _, a, b in differs),
        "interior_gaps": len(gaps),
        "interior_gap_en": gaps,
    }
    if bounds:
        part = mosaic.window(*bounds)
        report["window"] = {"bounds": bounds, "points": int(part.size), "missing": 0}
    return report


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="tir-gis", description="無限環島 GIS 環境工具")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="列出版本並驗證座標轉換")
    look = commands.add_parser("inspect", help="統計 20 m DTM 圖幅品質")
    look.add_argument("directory", type=Path, help="含 .hdr 與 .grd 的目錄")
    look.add_argument("--sheets", nargs="+", help="只讀指定圖號")
    look.add_argument("--bounds", nargs=4, type=int, metavar=("E0", "N0", "E1", "N1"), help="檢查範圍內無缺值")
    make = commands.add_parser("sample-a", help="產生合成樣本 A 並驗證")
    make.add_argument("out", type=Path, help="輸出根目錄")
    make.add_argument("--version", choices=sample_a.VERSIONS, default=sample_a.VERSION, help="預設 0.1.0")
    check = commands.add_parser("verify", help="離線驗證候選清單與區塊")
    check.add_argument("release", type=Path)
    cut = commands.add_parser("tile", help="由設定檔與真實來源切格，驗證通過才輸出")
    cut.add_argument("recipe", type=Path, help="設定檔 JSON")
    cut.add_argument("--dtm", type=Path, required=True, help="已解壓的 .hdr 與 .grd 目錄")
    cut.add_argument("--road", type=Path, required=True, help="道路中線 ZIP")
    cut.add_argument("out", type=Path, help="輸出根目錄")
    cut.add_argument("--tiles", type=Path, help="既有區塊的目錄，設定檔有 joins 時必填")
    dress = commands.add_parser("scene", help="在既有實景區塊上擺放素材，另出新版")
    dress.add_argument("recipe", type=Path, help="配置檔 JSON")
    dress.add_argument("--tiles", type=Path, required=True, help="含舊版區塊的目錄")
    dress.add_argument("out", type=Path, help="輸出根目錄")
    tie = commands.add_parser("link", help="把兩組已交付的區塊接成一組，補上中間缺的道路")
    tie.add_argument("recipe", type=Path, help="接合設定檔 JSON")
    tie.add_argument("--tiles", type=Path, required=True, help="含兩組舊版區塊的目錄")
    tie.add_argument("out", type=Path, help="輸出根目錄")
    loop = commands.add_parser("ring", help="把環島各批的道路接成一圈，另出每批新版與環線索引")
    loop.add_argument("recipe", type=Path, help="環線設定檔 JSON")
    loop.add_argument("--tiles", type=Path, required=True, help="含各批舊版區塊的目錄")
    loop.add_argument("--workers", type=int, default=4, help="同時處理幾批，預設 4")
    loop.add_argument("out", type=Path, help="輸出根目錄")
    args = parser.parse_args()
    try:
        if args.command == "tile":
            _, report = tiler.build(args.recipe, args.dtm, args.road, args.out, args.tiles)
        elif args.command == "scene":
            report = scene.build(args.recipe, args.tiles, args.out)
        elif args.command == "link":
            report = link.build(args.recipe, args.tiles, args.out)
        elif args.command == "ring":
            report = ring.build(args.recipe, args.tiles, args.out, args.workers)
        elif args.command == "doctor":
            report = doctor()
        elif args.command == "inspect":
            report = inspect(args.directory, args.sheets, args.bounds)
        else:
            report = verify(sample_a.build(args.out, args.version) if args.command == "sample-a" else args.release)
    except (dtm.DtmError, VerifyError, scene.SceneError, link.LinkError, ring.RingError, OSError) as error:
        print(f"拒收：{error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0
