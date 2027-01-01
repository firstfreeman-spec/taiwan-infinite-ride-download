"""樣本 A：合成的東西相鄰兩格。只作管線測試，不代表當地實景。"""

import shutil
from pathlib import Path

import numpy as np

from . import glb, landscape, package, road, scenery, terrain
from .crs import tile_id

VERSION = "0.1.0"
# 地形與路線各版相同。0.2.0 加入路面、地表分類與園區；0.3.0 再加草木、樹林與護欄
VERSIONS = (VERSION, "0.2.0", "0.3.0")
E0, N0, SIZE = 250000, 2650000, 1000
BORDER = E0 + SIZE
BUFFER = 100
LICENSE = "project-internal"
ROUTE = "sample-a"


def source_cm() -> tuple[np.ndarray, int, int]:
    """固定輸入：20 m 格點的合成高程，公分整數。"""
    west, south = E0 - BUFFER, N0 - BUFFER
    e = np.arange(west, E0 + 2 * SIZE + BUFFER + 1, terrain.STEP) - E0
    n = np.arange(south, N0 + SIZE + BUFFER + 1, terrain.STEP) - N0
    x, y = np.meshgrid(e, n)
    h = 150 + 15 * np.sin(x / 310 + 0.4) + 7 * np.cos(y / 170) + 3 * np.sin((x + 2 * y) / 83) + 1.5 * np.sin(x / 29) * np.cos(y / 31)
    return np.round(h * 100).astype(np.int64), west, south


def dense_line() -> np.ndarray:
    """彎道斜向穿越共用格線，最小半徑約 200 m。"""
    e = np.arange(0, 18001) / 10 + E0 + 100
    return np.stack([e, N0 + 500 + 110 * np.sin((e - E0 - 100) / 150)], axis=1)


def _graph(line: road.Road) -> tuple[list, list, list]:
    """回傳節點、正向邊、反向邊。ID 由里程公釐數推得，重跑不變。"""
    marks = np.round(line.mileage * 1000).astype(int)
    nodes = []
    for mark, (e, n, h) in zip(marks, line.enh.tolist()):
        prefix = f"x{BORDER}-" if e == BORDER else ""
        nodes.append({"id": f"{ROUTE}-n-{prefix}{mark:08d}", "enh": [e, n, h]})
    def edge(kind, a, b, mark):
        return {"id": f"{ROUTE}-{kind}-{mark:08d}", "from": a["id"], "to": b["id"], "width_m": line.width, "speed_mps": line.speed}
    forward = [edge("f", a, b, m) for a, b, m in zip(nodes, nodes[1:], marks)]
    backward = [edge("r", b, a, m) for a, b, m in zip(nodes, nodes[1:], marks)][::-1]
    return nodes, forward, backward


def _probe(name: str, e: float, n: float, h: float, west: int) -> dict:
    ue = [round(100 * (n - N0), 3), round(100 * (e - west), 3), round(100 * h, 3)]
    return {"name": name, "enh": [e, n, round(float(h), 3)], "ue_cm": ue}


def build(out: Path, version: str = VERSION) -> Path:
    """產生兩格與候選清單，回傳候選清單路徑。版本不可變，已存在即拒絕覆寫。"""
    if version not in VERSIONS:
        raise ValueError(f"沒有版本 {version}")
    release_path = out / f"{ROUTE}-{version}.json"
    tiles = [(E0 + k * SIZE, tile_id(E0 + k * SIZE, N0)) for k in (0, 1)]
    folders = {name: out / name / version for _, name in tiles}
    for path in (release_path, *folders.values()):
        if path.exists():
            raise FileExistsError(f"{path} 已存在，版本不可變")

    # 整個聯集含 1 m 外圈一次處理完，最後才切格
    source, west, south = source_cm()
    e = np.arange(E0 - 1, E0 + 2 * SIZE + 2)
    n = np.arange(N0 - 1, N0 + SIZE + 2)
    natural = terrain.resample_mm(source, west, south, e, n) / 1000
    points = road.centreline(dense_line(), BORDER)
    line = road.Road(np.column_stack([points, road.profile(points, natural, e[0], n[0])]), 7.0, 11.0)
    ground = road.grade_terrain(natural, int(e[0]), int(n[0]), line)
    nodes, forward, backward = _graph(line)
    position = {node["id"]: node["enh"] for node in nodes}
    crossing = next(node for node in nodes if node["enh"][0] == BORDER)

    dressed = version != VERSION
    if dressed:
        track = scenery.Track(line)
        cover = scenery.landcover(track, E0, N0, 2 * SIZE + 1, SIZE + 1)
        planted = scenery.plants(track, ground, int(e[0]), int(n[0]))
        makers, packs, classes = {"road.glb": scenery.road_mesh}, (scenery.PLANTS,), scenery.CLASSES
        if version == "0.3.0":
            cover = landscape.add_forest(track, cover, E0, N0)
            planted += landscape.plants(track, ground, int(e[0]), int(n[0]), cover, E0, N0)
            makers["guardrail.glb"] = landscape.guardrail_mesh
            packs, classes = (*packs, landscape.PLANTS), landscape.CLASSES

    made, manifests = [], []
    try:
        for index, (left, name) in enumerate(tiles):
            folder = folders[name]
            folder.mkdir(parents=True)
            made.append(folder)
            ring = ground[:, left - e[0] - 1 : left - e[0] + SIZE + 2]
            main = ring[1:-1, 1:-1]
            package.write_terrain(folder / "terrain.tif", main, left, N0 + SIZE)
            package.write_terrain(folder / "terrain_ring.tif", ring, left - 1, N0 + SIZE + 1)
            # 起點所在格持有有向邊；格內出現的節點全部附上
            edges = [x for x in forward + backward if tile_id(*position[x["from"]][:2]) == name]
            used = {x[k] for x in edges for k in ("from", "to")}
            package.write_json(folder / "roads.json", {"nodes": [x for x in nodes if x["id"] in used], "edges": edges})
            for file, route_id, ordered in (("route.json", ROUTE, forward), ("route_reverse.json", f"{ROUTE}-reverse", backward)):
                package.write_json(folder / file, {"route_id": route_id, "revision": 1, "ordered_edges": [x["id"] for x in ordered], "loop": False})
            (folder / "axis_marker.glb").write_bytes(glb.axis_marker())
            spots = [(left + 500, N0 + 800, 0), (left + 500, N0 + 200, 90)]
            package.write_json(folder / "instances.json", [
                {"asset": "axis_marker.glb", "enh": [se, sn, float(main[sn - N0, se - left])], "yaw_deg": yaw, "scale": 1}
                for se, sn, yaw in spots
            ])
            corners = {"southwest": (0, 0), "southeast": (SIZE, 0), "northwest": (0, SIZE), "northeast": (SIZE, SIZE), "centre": (SIZE // 2, SIZE // 2)}
            probes = [_probe(k, left + x, N0 + y, main[y, x], left) for k, (x, y) in corners.items()]
            package.write_json(folder / "probes.json", probes + [_probe("crossing", *crossing["enh"], left)])
            if dressed:
                part = cover[:, left - E0 : left - E0 + SIZE + 1]
                meshes = {k: make(track, left, N0, SIZE) for k, make in makers.items()}
                scenery.write(folder, meshes, packs, classes, part, planted, left, N0, SIZE)
            meta = {
                "schema_version": "0.1", "tile_id": name, "version": version, "synthetic": True,
                "origin_enh": [left, N0, 0], "crs": "EPSG:3826", "vertical_datum": "TWVD2001",
                "route_revision": 1, "engine_build": "unverified",
                "neighbors": [{"tile_id": tiles[1 - index][1], "version": version, "edge": ("east", "west")[index]}],
            }
            names = [p.name for p in folder.iterdir()]
            sha = package.write_manifest(folder, meta, dict.fromkeys(names, LICENSE))
            manifests.append({"path": f"{name}/{version}/manifest.json", "sha256": sha})
        package.write_json(release_path, {"release": ROUTE, "version": version, "status": "candidate", "manifests": manifests})
    except BaseException:
        for folder in made:  # 不留下半成品
            shutil.rmtree(folder)
        raise
    return release_path
