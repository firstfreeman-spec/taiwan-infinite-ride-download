"""接上既有區塊、補標橋段與局部緩和。來源全部是測試時合成的假資料。"""

import json

import numpy as np
import pytest
import test_tiler as fake
from test_network import NORTH, SOUTH, SPAN, NetCase, contents, follow, middle, net, route
from test_tiler import E0, N0, TILES

from tir_gis import network, package, tiler
from tir_gis.road_source import RoadError
from tir_gis.tiler import TileError
from tir_gis.verify import verify

EDGE = N0 + 1000


def build(case, tiles, name, start, stop, joins=False, sign=True):
    """只切 tiles，joins 時接上先前切好的南格。"""
    case.recipe |= {"tiles": tiles, "release": name}
    case.recipe["network"]["routes"] = [route("main", start, stop)]
    case.recipe["network"].pop("joins", None)
    if joins:
        old = case.out / TILES[0] / "0.1.0/manifest.json"
        case.recipe["network"]["joins"] = [{"tile": TILES[0], "version": "0.1.0", "sha256": package.digest(old)}]
    fake.write_road(case.road, case.parts)
    case.sign()
    case.path.write_text(json.dumps(case.recipe), "utf-8")
    return tiler.build(case.path, case.dtm, case.road, case.out, case.out if joins else None)


def south_then(case, joins=True):
    first = lambda n: (float(fake.curve(n)), n)
    build(case, TILES[:1], "fake-south", first(N0 - 160), first(EDGE + 160))
    before = contents(case.out)
    return before, lambda **k: build(case, TILES[1:], "fake-north", first(EDGE - 160), first(N0 + 2160), joins, **k)


@pytest.fixture
def plain(tmp_path):
    case = NetCase(tmp_path)
    case.parts = fake.pieces()
    return case


def test_new_tile_continues_the_old_one(plain):
    before, more = south_then(plain)
    release, _ = more()
    after = contents(plain.out)
    assert {k: after[k] for k in before} == before  # 既有區塊一個位元組都沒動
    assert verify(release)["tiles"] == TILES[1:]
    seam = fake.load(plain, TILES[1], "manifest.json")["adjoins"]
    assert len(seam) == 1 and seam[0]["edge"] == "south" and seam[0]["height_m"] == 0 and seam[0]["normal_deg"] == 0
    assert len(seam[0]["road_nodes"]) == 1 and seam[0]["road_nodes"][0][1] == EDGE and seam[0]["road_gap_m"][0] < 8
    old = np.array([x["enh"] for x in fake.load(plain, TILES[0], "roads.json")["nodes"]])
    new = np.array([x["enh"] for x in fake.load(plain, TILES[1], "roads.json")["nodes"]])
    a, b = old[old[:, 1].argsort()][-2:], new[new[:, 1].argsort()][:2]
    turn = lambda p, q: np.degrees(np.arctan2(*(q - p)[:2]))
    assert turn(*a) == pytest.approx(turn(*b), abs=2)
    grade = lambda p, q: (q - p)[2] / np.hypot(*(q - p)[:2])
    slopes = [grade(*a), grade(a[1], b[0]), grade(*b)]
    assert slopes == sorted(slopes) and slopes[2] - slopes[0] < 0.03  # 坡度在接縫處平順變化，不忽高忽低


def test_join_needs_the_folder_and_the_exact_version(plain):
    _, more = south_then(plain)
    plain_build = tiler.build
    more()
    with pytest.raises(TileError, match="--tiles"):
        plain_build(plain.path, plain.dtm, plain.road, plain.folder / "again")
    plain.recipe["network"]["joins"][0]["sha256"] = "0" * 64
    plain.path.write_text(json.dumps(plain.recipe), "utf-8")
    with pytest.raises(TileError, match="摘要不符"):
        plain_build(plain.path, plain.dtm, plain.road, plain.folder / "again", plain.out)


def test_join_on_a_bridge_is_refused(tmp_path):
    case = NetCase(tmp_path)
    build(case, TILES[:1], "fake-south", SOUTH, (E0 + middle(1160), EDGE + 160))
    with pytest.raises(TileError, match="接縫落在橋上"):
        build(case, TILES[1:], "fake-north", (E0 + middle(840), EDGE - 160), NORTH, joins=True)


def spans(name="假溪橋", x=0.0):
    ends = [[E0 + float(middle(n)) + x, N0 + n] for n in SPAN]
    return net(spans=[{"name": name, "from": ends[0], "to": ends[1], "reason": "測試"}])


def test_unmarked_bridge_can_be_added(tmp_path):
    case = NetCase(tmp_path)
    case.recipe["network"]["routes"].pop()
    for record, _ in case.parts:
        record.clear()
    spans()(case)
    _, report = case.build()
    assert report["bridges"]["names"] == ["假溪橋"] and report["bridges"]["above_ground_m"][1] > 10
    for file in ("route.json", "route_reverse.json"):
        line, way = follow(case, file)
        n = line[1:][["bridge" in x for x in way], 1] - N0
        assert n.min() == pytest.approx(SPAN[0], abs=5) and n.max() == pytest.approx(SPAN[1], abs=5)
    facts = fake.load(case, TILES[0], "manifest.json")["derivation"]
    assert facts["added_bridge_spans"][0]["reason"] == "測試"


@pytest.mark.parametrize("damage, message", [(spans("別座橋"), "橋名衝突"), (spans(x=200.0), "不在任何路線上")])
def test_bad_span_is_refused(tmp_path, damage, message):
    case = NetCase(tmp_path)
    damage(case)
    with pytest.raises(RoadError, match=message):
        case.build()
    assert not list(case.out.iterdir())


def test_bank_beside_a_bridge_is_cut_back():
    """橋旁的土坡不可高過橋面，遠處地形不變。"""
    links = {(k, k + 1): {"strand": 0, "way": (k, k + 1), "bridge": "假橋" if 20 <= k < 40 else None} for k in range(60)}
    points = np.stack([np.full(61, 50.0), np.arange(61) * 2.0], axis=1)
    out = network.grade(np.full((121, 101), 12.0), 0, 0, network.Net(points, links), np.full(61, 10.0), 7, 1.5, 1.5)
    assert out[60, 56:62].max() <= 11.4 and out[60, 50] == 8.3  # 橋中央：橋下 1.7 m，兩側 1:2
    assert (out[:, :20] == 12).all() and np.abs(out[10, 46:55] - 10).max() < 1e-9


def test_ease_rounds_a_corner_and_leaves_the_rest():
    raw = np.array([[0, 0], [0, 200], [60, 380]], float)
    before = network.smooth(raw, 10, 0.5)
    after = network.ease(raw, before, 0.5, [{"at": [0, 200], "radius_m": 80, "half_m": 20}])
    far = np.hypot(*(before - [0, 200]).T) >= 80
    assert np.array_equal(before[far], after[far])

    def sharpest(p):
        d = np.diff(p, axis=0)
        return np.abs(np.diff(np.unwrap(np.arctan2(d[:, 1], d[:, 0])))).max()

    assert sharpest(after) < 0.7 * sharpest(before)
