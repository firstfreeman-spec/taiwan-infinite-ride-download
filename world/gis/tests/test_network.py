"""道路網切格：雙向分隔、岔路與橋梁。來源全部是測試時合成的假資料，位置在海上，不含任何真實圖資。"""

import json
import math

import numpy as np
import pytest
import test_tiler as fake
from test_tiler import E0, N0, TILES, Case, contents, load, write_road

from tir_gis import glb, network, package, scene
from tir_gis.road_source import RoadError
from tir_gis.tiler import TileError
from tir_gis.verify import VerifyError, verify

BRIDGE = {"ROADCLASS2": "9440202", "BRITUNNAME": "假溪橋"}
SPAN = (880, 1120)  # 假橋南北端，跨越共用邊 1000


def valley(e, n):
    """緩坡加一條東西向河谷，谷底低 12 m。"""
    return 180 + 5 * np.sin((e - E0) / 400) + 0.015 * (n - N0) - 12 * np.exp(-(((n - N0 - 1000) / 55) ** 2))


def middle(n):
    return 480 + 40 * np.sin(n / 300)


def spread(n):
    """兩車道各離中心的距離：單線 0，分隔 8 m。"""
    t = np.clip(np.minimum((n - 500) / 150, (1750 - n) / 150), 0, 1)
    return 8 * t * t * (3 - 2 * t)


def main_road(cuts=(-400, 500, 880, 1120, 1750, 2400)):
    """單線、分隔、單線。北上在東、南下在西，各依行車方向數化。880–1120 為橋。"""
    out = []
    for a, b in zip(cuts, cuts[1:]):
        n = np.linspace(a, b, round((b - a) / 10) + 1)
        change = BRIDGE if (a, b) == SPAN else {}
        for side in (1, -1) if 500 <= a < 1750 else (0,):
            line = np.stack([E0 + middle(n) + side * spread(n), N0 + n], axis=1)
            out.append((dict(change), line[::-1] if side < 0 else line))
    return out


def side_road():
    """在 N=200 緩緩向東分出，由東側離開。半徑 400 m，轉 60 度後直行。"""
    start = np.array([E0 + middle(200), N0 + 200.0])
    turn = math.atan(40 / 300 * math.cos(200 / 300))
    a = np.linspace(0, math.radians(60) - turn, 41)
    arc = 400 * np.stack([np.cos(turn) - np.cos(turn + a), np.sin(turn + a) - np.sin(turn)], axis=1)
    way = np.array([math.sin(math.radians(60)), math.cos(math.radians(60))])
    return start + np.concatenate([arc, arc[-1] + np.linspace(10, 900, 90)[:, None] * way])


def route(name, start, stop, via=()):
    return {"id": name, "from": list(start), "to": list(stop), "via": [list(x) for x in via]}


SOUTH = (E0 + 460, N0 - 160)
NORTH = (E0 + 510, N0 + 2160)


class NetCase(Case):
    def __init__(self, folder):
        before, fake.height = fake.height, valley
        try:
            super().__init__(folder)
        finally:
            fake.height = before
        self.branch = side_road()
        east = self.branch[np.abs(self.branch[:, 0] - E0 - 1160).argmin()]
        self.parts = [*main_road(), ({}, self.branch)]
        self.recipe["network"] = {
            "snap_m": 40, "bridge_anchor_m": 30, "deck_thickness_m": 1.5,
            "routes": [route("main", SOUTH, NORTH), route("side", SOUTH, east.tolist())],
        }

    def build(self, sign=True):
        write_road(self.road, self.parts)
        return super().build(sign)


@pytest.fixture
def case(tmp_path):
    return NetCase(tmp_path)


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    case = NetCase(tmp_path_factory.mktemp("net"))
    case.release, case.report = case.build()
    return case


def graph(case):
    nodes, edges = {}, {}
    for tile in TILES:
        data = load(case, tile, "roads.json")
        nodes |= {x["id"]: x["enh"] for x in data["nodes"]}
        edges |= {x["id"]: x for x in data["edges"]}
    return nodes, edges


def follow(case, file):
    nodes, edges = graph(case)
    way = [edges[k] for k in load(case, TILES[0], file)["ordered_edges"]]
    return np.array([nodes[way[0]["from"]], *(nodes[x["to"]] for x in way)]), way


def test_network_passes_every_check(made):
    report = made.report
    assert report["seam_height_m"] == 0 and report["seam_normal_deg"] == 0
    assert report["road_surface_m"] <= 0.02
    assert {k: v["crossings"] for k, v in report["routes"].items()} == {
        "fake-road": 1, "fake-road-reverse": 1, "fake-road-side": 0, "fake-road-side-reverse": 0}
    assert max(v["max_tangent_deg"] for v in report["routes"].values()) <= 1
    assert verify(made.release) == report


def test_each_direction_has_its_own_carriageway(made):
    ahead, _ = follow(made, "route.json")
    back, _ = follow(made, "route_reverse.json")
    for line, side in ((ahead, 1), (back, -1)):
        n = line[:, 1] - N0
        assert np.abs(line[:, 0] - E0 - middle(n) - side * spread(n)).max() < 0.4
    a, b = ({tuple(p) for p in x if 700 < p[1] - N0 < 1500} for x in (ahead, back))
    assert a and b and not a & b


def test_single_sections_share_nodes(made):
    ahead, _ = follow(made, "route.json")
    back, _ = follow(made, "route_reverse.json")
    for low, high in ((0, 430), (1820, 2000)):
        a, b = ({tuple(p) for p in x if low < p[1] - N0 < high} for x in (ahead, back))
        assert a == b and len(a) > 50


def test_branch_shares_the_main_road_until_the_fork(made):
    main, _ = follow(made, "route.json")
    side, _ = follow(made, "route_side.json")
    shared = {tuple(p) for p in main} & {tuple(p) for p in side}
    assert max(p[1] for p in shared) - N0 == pytest.approx(200, abs=30)
    assert side[-1, 0] > E0 + 990
    nodes, edges = graph(made)
    out = {}
    for x in edges.values():
        out.setdefault(x["from"], []).append(x["to"])
    assert max(len(set(x)) for x in out.values()) == 3  # 岔點：直行、岔路、回頭方向


def test_bridge_stays_level_over_the_valley(made):
    for file in ("route.json", "route_reverse.json"):
        line, way = follow(made, file)
        deck = np.array(["bridge" in x for x in way])
        n = line[:, 1] - N0
        on = np.concatenate([line[:-1][deck], line[1:][deck]])
        assert on[:, 1].min() - N0 == pytest.approx(SPAN[0], abs=4) and on[:, 1].max() - N0 == pytest.approx(SPAN[1], abs=4)
        straight = np.interp(n, [850, 1150], np.interp([850, 1150], np.sort(n), line[np.argsort(n), 2]))
        pick = (n > 850) & (n < 1150)
        assert np.abs(line[pick, 2] - straight[pick]).max() < 0.5
    bridges = made.report["bridges"]
    assert bridges["names"] == ["假溪橋"] and 10 < bridges["above_ground_m"][1] < 14
    assert bridges["deck_error_m"] < 0.01


def test_parallel_decks_can_be_levelled(tmp_path, monkeypatch):
    flat = valley
    monkeypatch.setitem(globals(), "valley", lambda e, n: flat(e, n) + 0.08 * (e - E0 - 480))  # 東側較高
    off = {}
    for name, decks in (("plain", []), ("level", ["假溪橋"])):
        (tmp_path / name).mkdir()
        case = NetCase(tmp_path / name)
        case.recipe["network"]["level_decks"] = decks
        case.release, _ = case.build()
        east, west = (follow(case, x)[0] for x in ("route.json", "route_reverse.json"))
        n = np.arange(900, 1100, 5)
        east, west = (np.interp(n, np.sort(x[:, 1]) - N0, x[np.argsort(x[:, 1]), 2]) for x in (east, west))
        off[name] = np.abs(east - west).max()
        assert load(case, TILES[0], "manifest.json")["derivation"].get("level_decks", []) == decks
    assert off["plain"] > 0.5 and off["level"] < 0.05


@pytest.mark.parametrize("decks", [["沒有這座橋"], ["假溪橋", "假溪橋"], [3]])
def test_bad_level_decks_are_rejected(case, decks):
    case.recipe["network"]["level_decks"] = decks
    with pytest.raises((RoadError, TileError), match="level_decks"):
        case.build()


def test_river_keeps_its_depth(made):
    west, south = E0, N0
    read = verify.__globals__["_terrain"]
    grid = read(made.out / TILES[0] / "0.1.0/terrain.tif", west, south + 1000, 1001)
    x = round(middle(995))
    assert grid[995, x] == pytest.approx(valley(E0 + x, N0 + 995), abs=0.3)


def test_deck_model_meets_at_the_border(made):
    rows = []
    for tile, south in zip(TILES, (N0, N0 + 1000)):
        data = load(made, tile, "assets.json")["assets"]
        assert [x["asset"] for x in data] == ["bridge.glb"] and data[0]["collision"] == {"shape": "mesh"}
        parts = glb.read((made.out / tile / "0.1.0/bridge.glb").read_bytes())
        p = np.concatenate([x.positions for x in parts]).astype(float)
        p = np.round(np.stack([p[:, 0], south - p[:, 2], p[:, 1]], axis=1), 2)
        rows.append({tuple(x) for x in p if abs(x[1] - N0 - 1000) < 1.5})
    assert len(rows[0] & rows[1]) >= 16  # 兩座橋、每個斷面 8 點


def test_manifest_lists_bridges_and_estimates(made):
    data = load(made, TILES[0], "manifest.json")
    assert any("橋面" in x for x in data["estimated"])
    routes = {x["route_id"]: x for x in data["derivation"]["routes"]}
    span = routes["fake-road"]["bridges"]
    assert [x["name"] for x in span] == ["假溪橋"] and span[0]["to_m"] - span[0]["from_m"] == pytest.approx(240, abs=8)
    assert not routes["fake-road-side"]["bridges"] and data["derivation"]["left_out"] == []


def test_unlisted_fork_is_reported(case):
    case.recipe["network"]["routes"].pop()
    _, report = case.build()
    assert set(report["routes"]) == {"fake-road", "fake-road-reverse"}
    left = load(case, TILES[0], "manifest.json")["derivation"]["left_out"]
    assert len(left) == 1 and left[0]["at_en"][0] == pytest.approx([E0 + middle(200), N0 + 200], abs=0.1)
    assert left[0]["length_m"] > 700


def test_rebuild_is_identical(case, made):
    case.dtm, case.road = made.dtm, made.road
    Case.build(case)
    assert contents(case.out) == contents(made.out)


def bends():
    """假的連續髮夾彎：半徑 45 m 左右各轉 180 度，坡度約 8%，出彎後隨即分隔並上橋。"""
    turn = [(500, 0), (math.pi * 45, 1), (150, 0), (math.pi * 45, -1), (2400, 0)]
    way = np.concatenate([np.full(round(length), side / 45) for length, side in turn])
    angle = np.pi / 2 + np.cumsum(way)
    line = np.array([E0 + 500.0, N0 - 200.0]) + np.cumsum(np.stack([np.cos(angle), np.sin(angle)], axis=1), axis=0)
    left = np.stack([-np.sin(angle), np.cos(angle)], axis=1)
    out = 500 + round(math.pi * 45) * 2 + 150 + 20  # 出彎 20 m 起分隔
    t = np.clip(np.minimum(np.arange(len(line)) - out, 2100 + out - 500 - np.arange(len(line))) / 60, 0, 1)
    gap = (8 * t * t * (3 - 2 * t))[:, None]
    stop = int(np.flatnonzero(gap[:, 0] > 0)[-1]) + 1
    parts = [({}, np.concatenate([line[:out:5], line[out : out + 1]]))]
    for side in (-1, 1):
        lane = line + side * gap * left
        lane = np.concatenate([lane[out:stop:5], lane[stop : stop + 1]])
        high = [int(np.argmax(lane[:, 1] >= N0 + v)) for v in SPAN]
        for a, b, change in ((0, high[0], {}), (*high, BRIDGE), (high[1], len(lane) - 1, {})):
            piece = lane[a : b + 1]
            parts.append((dict(change), piece if side < 0 else piece[::-1]))
    return [*parts, ({}, line[stop:])]


def test_tight_bends_on_a_steep_slope(tmp_path, monkeypatch):
    monkeypatch.setattr("test_network.valley", lambda e, n: 180 - 0.08 * (e - E0 - 500) + 0.02 * (n - N0) - 12 * np.exp(-(((n - N0 - 1000) / 55) ** 2)))
    case = NetCase(tmp_path)
    case.parts = bends()
    case.recipe["road"] |= {"spacing_m": 0.5}
    case.recipe["network"]["routes"] = [route("main", (E0 + 500, N0 - 160), (E0 + 320, N0 + 2160))]
    _, report = case.build()
    assert max(v["max_tangent_deg"] for v in report["routes"].values()) <= 1
    assert report["road_surface_m"] <= 0.02


def test_plain_road_gives_the_same_shape_as_the_old_tool(case):
    """沒有橋、岔路與分隔時，路線與原本的單線工具相同。"""
    case.parts = fake.pieces()
    case.recipe["network"]["routes"] = [route("main", (fake.curve(N0 - 160), N0 - 160), (fake.curve(N0 + 2160), N0 + 2160))]
    _, report = case.build()
    line, _ = follow(case, "route.json")
    back, _ = follow(case, "route_reverse.json")
    assert np.array_equal(line, back[::-1])
    assert np.abs(line[:, 0] - fake.curve(line[:, 1])).max() < 0.6
    assert "bridges" not in report


def test_walk_uses_the_right_carriageway_and_via():
    record = {"ROADCLASS1": "1U", "ROADCLASS2": "9420201", "BRITUNNAME": "", "UPD_YYYYMM": "202211"}
    lines = [[[0, 0], [0, 100]], [[0, 100], [10, 200], [0, 300]], [[0, 300], [-10, 200], [0, 100]], [[0, 300], [0, 400]],
             [[0, 100], [80, 200], [0, 300]]]
    source = network.read([(record, np.array(x, float)) for x in lines], (-200, 0, 200, 400))
    at = lambda stops: [source.places[k].tolist() for k in network.walk(source, stops, 20, "測試")]
    assert [10, 200] in at([(0, 0), (0, 400)]) and [-10, 200] in at([(0, 400), (0, 0)])
    assert [80, 200] in at([(0, 0), (80, 200), (0, 400)]) and [80, 200] in at([(0, 400), (80, 200), (0, 0)])
    with pytest.raises(RoadError, match="20 m 內沒有道路"):
        at([(0, 0), (150, 50), (0, 400)])


def test_scene_tool_refuses_networks(made):
    with pytest.raises(scene.SceneError, match="道路網"):
        scene.Site({TILES[0]: made.out / TILES[0] / "0.1.0"}, 7.0)


def change(k, **values):
    return lambda c: c.parts[k][0].update(values)


def swap_sides(c):
    """把兩條車道的數化方向都反過來，等同靠左行駛。"""
    c.parts = [(r, x[::-1] if len(c.parts) > 0 and 500 <= x[:, 1].min() - N0 < 1750 else x) for r, x in c.parts]


def one_way_only(c):
    c.parts = [(r, x) for r, x in c.parts if not (500 <= x[:, 1].min() - N0 < 1750 and x[0, 1] > x[-1, 1])]


def net(**values):
    return lambda c: c.recipe["network"].update(values)


def sharp_fork(c):
    """直角岔路。"""
    a = np.array([E0 + middle(200), N0 + 200.0])
    c.parts[-1] = ({}, np.array([a, a + [800, 0]]))
    c.recipe["network"]["routes"][1]["to"] = [E0 + 1160, N0 + 200]


REJECTED = {
    "tunnel": (change(2, ROADCLASS2="9440102", BRITUNNAME="假隧道"), RoadError, "隧道"),
    "odd-name": (change(0, BRITUNNAME="假橋"), RoadError, "名稱與類別不符"),
    "expressway": (change(0, ROADCLASS1="HU"), RoadError, "快速公路"),
    "wrong-side": (swap_sides, RoadError, "不在左側"),
    "gap": (lambda c: c.parts.pop(0), RoadError, "沒有道路|中斷"),
    "far-start": (net(routes=[route("main", (E0 + 100, N0 - 160), NORTH)]), RoadError, "沒有道路"),
    "sharp-fork": (sharp_fork, (TileError, VerifyError), "偏離原中線|切線差"),
    "thin-deck": (net(deck_thickness_m=0.1), TileError, "deck_thickness_m"),
    "same-id": (lambda c: c.recipe["network"]["routes"][1].update(id="main"), TileError, "代號重複"),
    "bad-id": (lambda c: c.recipe["network"]["routes"][1].update(id="../x"), TileError, "代號無效"),
    "bad-point": (lambda c: c.recipe["network"]["routes"][1].update(to=[1]), TileError, r"\[E, N\]"),
    "backwards": (lambda c: c.recipe["road"].update(heading="south"), TileError, "heading"),
}


@pytest.mark.parametrize("name", REJECTED)
def test_bad_network_is_rejected_and_leaves_nothing(case, name):
    damage, error, message = REJECTED[name]
    damage(case)
    with pytest.raises(error, match=message):
        case.build()
    assert not case.out.exists() or not list(case.out.iterdir())


def test_missing_opposite_lane_becomes_two_way(case):
    """只有一條車道時視為雙向共用，不會憑空產生對向車道。"""
    one_way_only(case)
    case.build()
    ahead, _ = follow(case, "route.json")
    back, _ = follow(case, "route_reverse.json")
    assert np.array_equal(ahead, back[::-1])


def resign(case, release, tile):
    path = case.out / tile / "0.1.0/manifest.json"
    data = json.loads(path.read_text("utf-8"))
    for item in data["files"]:
        file = path.parent / item["path"]
        item |= {"bytes": file.stat().st_size, "sha256": package.digest(file)}
    package.write_json(path, data)
    top = json.loads(release.read_text("utf-8"))
    for item in top["manifests"]:
        item["sha256"] = package.digest(case.out / item["path"])
    package.write_json(release, top)


@pytest.fixture(scope="module")
def spare(made):
    """供竄改的原始內容，測完還原。"""
    return contents(made.out)


@pytest.mark.parametrize("name", ["deck-low", "deck-missing", "unmarked-bridge", "ground-through-deck"])
def test_verify_rejects_damaged_bridge(made, spare, name):
    folder = made.out / TILES[0] / "0.1.0"
    try:
        roads = json.loads((folder / "roads.json").read_text("utf-8"))
        if name == "deck-low":
            parts = glb.read((folder / "bridge.glb").read_bytes())
            for part in parts:
                object.__setattr__(part, "positions", (part.positions - [0, 0.05, 0]).astype("<f4"))
            (folder / "bridge.glb").write_bytes(glb.pack("bridge", parts))
            message = "橋面模型與路面高差"
        elif name == "deck-missing":
            for edge in roads["edges"]:
                edge.pop("bridge", None)
            for edge in roads["edges"][:3]:
                edge["bridge"] = "假溪橋"
            message = "路面與剖面高差|沒有蓋住路面"
        elif name == "unmarked-bridge":
            for edge in roads["edges"]:
                edge.pop("bridge", None)
            message = "路面與剖面高差"
        else:
            read = verify.__globals__["_terrain"]
            ring = read(folder / "terrain_ring.tif", E0 - 1, N0 + 1001, 1003)
            x = round(middle(930) + spread(930))
            ring[929:933, x - 1 : x + 3] += 20
            package.write_terrain(folder / "terrain.tif", ring[1:-1, 1:-1], E0, N0 + 1000)
            package.write_terrain(folder / "terrain_ring.tif", ring, E0 - 1, N0 + 1001)
            message = "地形穿出橋面"
        package.write_json(folder / "roads.json", roads)
        resign(made, made.release, TILES[0])
        with pytest.raises(VerifyError, match=message):
            verify(made.release)
    finally:
        for path, data in spare.items():
            (made.out / path).write_bytes(data)
