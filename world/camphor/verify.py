"""獨立檢查樟樹 GLB。幾何規則沿用 world/plants/verify.py，另核對尺寸說明與碰撞。"""

import importlib.util
import json
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("plant_verify", Path(__file__).resolve().parents[1] / "plants" / "verify.py")
plants = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plants)

plants.SIZE = {"camphor_a": ((9.3, 10.6), 10.2), "camphor_b": ((7.4, 8.5), 8.2), "camphor_c": ((4.6, 5.4), 4.8)}
plants.MAX_TRIANGLES = (12000, 3300, 1500)
geometry = plants.check


def check(folder):
    errors, bounds = geometry(folder)
    data = json.loads((folder / "plants.json").read_text(encoding="utf-8"))
    if "估計值" not in data.get("dimensions", ""):
        errors.append("plants.json 須標明估計值")
    if "未經獨立檢驗" not in (data.get("species") or {}).get("basis", ""):
        errors.append("plants.json 須註明依據未經獨立檢驗")
    for asset in data["assets"]:
        trunk = asset.get("collision") or {}
        if trunk.get("shape") != "capsule" or not (0 < trunk.get("radius_m", 0) < 0.4 and 1.5 < trunk.get("height_m", 0) < 4):
            errors.append(f"{asset['asset']}：樹幹碰撞不合理")
    return errors, bounds


plants.check = check  # main 使用擴充後的規則

if __name__ == "__main__":
    sys.exit(plants.main())
