"""獨立檢查桃花心木 GLB。幾何規則沿用 world/plants/verify.py，另要求標明樹種未確認。"""

import importlib.util
import json
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("plant_verify", Path(__file__).resolve().parents[1] / "plants" / "verify.py")
plants = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plants)

plants.SIZE = {"mahogany_a": ((12, 13.6), 11.5), "mahogany_b": ((9.7, 11), 9), "mahogany_c": ((5.9, 6.9), 5.5)}
plants.MAX_TRIANGLES = (12000, 3000, 1300)
geometry = plants.check


def check(folder):
    errors, bounds = geometry(folder)
    data = json.loads((folder / "plants.json").read_text(encoding="utf-8"))
    species = data.get("species") or {}
    if species.get("confirmed") is not False or not species.get("basis"):
        errors.append("plants.json 須標明樹種未確認並附依據")
    for asset in data["assets"]:
        if "未確認" not in asset["label"]:
            errors.append(f"{asset['asset']}：名稱須標明樹種未確認")
        trunk = asset.get("collision") or {}
        if trunk.get("shape") != "capsule" or not (0 < trunk.get("radius_m", 0) < 0.5 and 1.5 < trunk.get("height_m", 0) < 5):
            errors.append(f"{asset['asset']}：樹幹碰撞不合理")
    return errors, bounds


plants.check = check  # main 使用擴充後的規則

if __name__ == "__main__":
    sys.exit(plants.main())
