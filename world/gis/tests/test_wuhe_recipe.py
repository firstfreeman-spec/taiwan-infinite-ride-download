"""舞鶴設定檔與交付套件。不需要真實圖資。"""

import json
from pathlib import Path

from tir_gis import tiler
from tir_gis.verify import verify

RECIPE = tiler.read_recipe(Path(__file__).resolve().parents[1] / "recipes" / "wuhe.json")
TILES = Path(__file__).resolve().parents[2] / "tiles"


def test_place_and_year_follow_the_decisions():
    assert RECIPE["tiles"] == ["tw121_286_2594", "tw121_286_2595"]
    assert RECIPE["source_year"] == 2023 and RECIPE["road"]["number"] == "台9"


def test_unverified_sections_stay_marked():
    assert [(x["from_m"], x["to_m"]) for x in RECIPE["unverified"]][:2] == [(44, 148), (250, 500)]
    reasons = "\n".join(x["reason"] for x in RECIPE["unverified"])
    for word in ("機車通行", "路邊標誌", "官方里程", "671", "1121", "1628"):
        assert word in reasons


def test_buffer_stays_clear_of_the_southern_bend():
    """160 m 以上會讀到台 9 線在南側折回的另一段，道路變成兩截。"""
    assert RECIPE["buffer_m"] <= 140


def test_every_sheet_has_digests():
    names = {f"{s}dem{x}" for s in RECIPE["dtm"]["sheets"] for x in (".hdr", ".grd")}
    assert RECIPE["dtm"]["sha256"].keys() == names
    assert all(len(x) == 64 for x in [*RECIPE["dtm"]["sha256"].values(), RECIPE["road"]["sha256"]])


def test_delivered_tiles_pass_and_match_the_recipe():
    report = verify(TILES / "wuhe-0.1.0.json")
    assert report["seam_height_m"] <= 0.02 and report["seam_normal_deg"] <= 0.1
    assert all(x["crossings"] == 1 and x["max_tangent_deg"] < 1 for x in report["routes"].values())
    for tile in RECIPE["tiles"]:
        folder = TILES / tile / RECIPE["version"]
        data = json.loads((folder / "manifest.json").read_text("utf-8"))
        assert data["synthetic"] is False and data["unverified"] == RECIPE["unverified"]
        for source, wanted in zip(data["sources"], (RECIPE["dtm"], RECIPE["road"]), strict=True):
            assert source["license"] == wanted["license"] and source["attribution"] == wanted["attribution"]
        assert json.loads((folder / "instances.json").read_text("utf-8")) == []
