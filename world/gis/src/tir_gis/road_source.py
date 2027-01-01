"""讀取國土測繪中心「國道及省道道路中線」ZIP，接成單一連續中線。"""

import io
import zipfile
from pathlib import Path

import numpy as np
import shapefile
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree

from .dtm import DtmError

JOIN = 0.05  # 端點相距 5 cm 內視為相接
FIELDS = ("ROADCLASS1", "ROADCLASS2", "ROADNUM", "BRITUNNAME", "UPD_YYYYMM", "EPSGCode")


class RoadError(DtmError):
    """道路來源不符條件，必須拒收。"""


def read_zip(path: Path, number: str, box: tuple) -> list[tuple[dict, np.ndarray]]:
    """取出 box（E0, N0, E1, N1）附近指定編號的路段。"""
    try:
        with zipfile.ZipFile(path) as archive:
            def member(suffix):
                names = [n for n in archive.namelist() if n.lower().endswith(suffix)]
                if len(names) != 1:
                    raise RoadError(f"{path.name} 應有一個 {suffix} 檔，實際 {len(names)} 個")
                return archive.read(names[0])

            prj = member(".prj").decode("utf-8", "replace")
            files = {k: io.BytesIO(member(f".{k}")) for k in ("shp", "dbf", "shx")}
    except zipfile.BadZipFile as error:
        raise RoadError(f"{path.name} 不是 ZIP：{error}") from error
    if not all(key in prj for key in ("TWD97", "Transverse_Mercator", "250000", "121.0", "0.9999")):
        raise RoadError(f"{path.name} 平面基準不是 TWD97 TM2 121")
    found = []
    with shapefile.Reader(**files, encoding="utf-8") as source:
        names = {f[0] for f in source.fields}
        missing = [f for f in FIELDS if f not in names]
        if missing:
            raise RoadError(f"{path.name} 缺少欄位：{'、'.join(missing)}")
        for item in source.iterShapeRecords(bbox=list(box)):
            record = item.record.as_dict()
            if record["ROADNUM"] not in number.split("+"):  # 「台9+台9戊」表示兩個編號
                continue
            if record["EPSGCode"] != "EPSG:3826":
                raise RoadError(f"道路座標系不是 EPSG:3826：{record['EPSGCode'] or '空白'}")
            points = np.array(item.shape.points, float)
            starts = [*item.shape.parts, len(points)]
            found += [(record, points[a:b]) for a, b in zip(starts, starts[1:])]
    return found


def _clip(points: np.ndarray, box: tuple) -> list[np.ndarray]:
    """折線裁切到矩形內，回傳各段線段。"""
    low, high = np.array(box[:2]), np.array(box[2:])
    out = []
    for a, b in zip(points, points[1:]):
        d = b - a
        with np.errstate(divide="ignore", invalid="ignore"):
            t = np.stack([(low - a) / d, (high - a) / d])
        flat = d == 0
        if (flat & ((a < low) | (a > high))).any():
            continue
        t[:, flat] = [[-np.inf], [np.inf]]
        start, stop = max(0.0, t.min(axis=0).max()), min(1.0, t.max(axis=0).min())
        if stop > start:
            out.append(np.stack([a + start * d, a + stop * d]))
    return out


def chain(segments: list[tuple[dict, np.ndarray]], box: tuple) -> tuple[np.ndarray, list[str]]:
    """把 box 內路段接成一條線，回傳座標與各路段更新年月。橋隧、快速公路、分岔與斷線一律拒收。"""
    pieces, updated = [], set()
    for record, points in segments:
        inside = _clip(points, box)
        if not inside:
            continue
        if record["ROADCLASS1"] not in ("1U", "1W", "1E"):
            raise RoadError(f"含國道或快速公路，類別 {record['ROADCLASS1']}")
        if record["ROADCLASS2"].startswith("944") or record["BRITUNNAME"]:
            raise RoadError(f"含橋梁或隧道：{record['BRITUNNAME'] or record['ROADCLASS2']}")
        pieces += inside
        updated.add(record["UPD_YYYYMM"])
    if not pieces:
        raise RoadError("範圍內沒有指定道路")
    ends = np.concatenate(pieces)
    pairs = cKDTree(ends).query_pairs(JOIN, output_type="ndarray")
    graph = coo_matrix((np.ones(len(pairs)), pairs.T), shape=(len(ends), len(ends)))
    count, label = connected_components(graph, directed=False)
    links = {tuple(sorted(x)) for x in label.reshape(-1, 2).tolist() if x[0] != x[1]}  # 去除零長與重複線段
    near = [[] for _ in range(count)]
    for a, b in links:
        near[a].append(b)
        near[b].append(a)
    tips = [k for k, x in enumerate(near) if len(x) == 1]
    if any(len(x) > 2 for x in near):
        raise RoadError("道路分岔或為分隔雙中線")
    if len(tips) != 2:
        raise RoadError(f"道路中斷或成環，端點 {len(tips)} 個")
    order, previous = [min(tips)], None
    while True:
        after = [x for x in near[order[-1]] if x != previous]
        if not after:
            break
        previous = order[-1]
        order.append(after[0])
    if len(order) != len(links) + 1:
        raise RoadError("道路另有不相連的環")
    place = np.array([ends[label == k].mean(axis=0) for k in order])
    for tip in place[[0, -1]]:
        if min(np.abs(tip - box[:2]).min(), np.abs(tip - box[2:]).min()) > JOIN:
            raise RoadError(f"道路在範圍內中斷，位置 {tip.round(3).tolist()}")
    return place, sorted(updated)
