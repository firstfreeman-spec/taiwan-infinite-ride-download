"""獨立檢查文旦樹 GLB。幾何規則沿用 world/plants/verify.py，另核對結果期與碰撞。"""

import importlib.util
import json
import struct
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("plant_verify", Path(__file__).resolve().parents[1] / "plants" / "verify.py")
plants = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plants)

OLD, MID, NEW = ((4.4, 5.2), 7.6), ((3.3, 4.0), 5.8), ((1.8, 2.3), 3.2)
plants.SIZE = {"pomelo_a": OLD, "pomelo_a_fruit": OLD, "pomelo_b": MID, "pomelo_b_fruit": MID, "pomelo_c": NEW}
plants.MAX_TRIANGLES = (14500, 4500, 1800)
FRUIT = "M_PomeloFruit"
geometry = plants.check


def check(folder):
    errors, bounds = geometry(folder)
    data = json.loads((folder / "plants.json").read_text(encoding="utf-8"))
    if "估計值" not in data.get("dimensions", ""):
        errors.append("plants.json 須標明尺寸為估計值")
    for asset in data["assets"]:
        name, expected = asset["asset"], asset["asset"].endswith("_fruit")
        if asset.get("fruit") is not expected or ("結果期" in asset["label"]) != expected:
            errors.append(f"{name}：結果期標示不符")
        for item in asset["lods"]:
            try:
                doc, _ = plants.read_glb(folder / item["path"])
            except (OSError, ValueError, struct.error):
                continue  # 幾何檢查已回報
            if any(m["name"] == FRUIT for m in doc["materials"]) != expected:
                errors.append(f"{item['path']}：果實與結果期標示不符")
        trunk = asset.get("collision") or {}
        if trunk.get("shape") != "capsule" or not (0.02 < trunk.get("radius_m", 0) < 0.3 and 0.3 < trunk.get("height_m", 0) < 1.5):
            errors.append(f"{name}：樹幹碰撞不合理")
    return errors, bounds


plants.check = check  # main 使用擴充後的規則

if __name__ == "__main__":
    sys.exit(plants.main())
