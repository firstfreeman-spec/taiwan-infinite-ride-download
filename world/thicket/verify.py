"""獨立檢查血桐、構樹、銀合歡 GLB。幾何規則沿用 world/plants/verify.py，另檢查樹種與樹幹碰撞。"""

import importlib.util
import json
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("plant_verify", Path(__file__).resolve().parents[1] / "plants" / "verify.py")
plants = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plants)

plants.SIZE = {"macaranga_a": ((5.7, 6.6), 10), "macaranga_b": ((2.9, 3.5), 5.2), "mulberry_a": ((7.5, 8.4), 8.5),
               "mulberry_b": ((3.1, 3.7), 4.6), "leucaena_a": ((6.9, 7.8), 6.2), "leucaena_b": ((3.7, 4.3), 4.1)}
plants.MAX_TRIANGLES = (9000, 2600, 1200)
LATIN = {"macaranga": "Macaranga tanarius", "mulberry": "Broussonetia papyrifera", "leucaena": "Leucaena leucocephala"}
geometry = plants.check


def check(folder):
    errors, bounds = geometry(folder)
    data = json.loads((folder / "plants.json").read_text(encoding="utf-8"))
    for asset in data["assets"]:
        if (asset.get("species") or {}).get("scientific") != LATIN.get(asset["asset"].rsplit("_", 1)[0]):
            errors.append(f"{asset['asset']}：樹種標示不符")
        trunk = asset.get("collision") or {}
        if trunk.get("shape") != "capsule" or not (0 < trunk.get("radius_m", 0) < 0.3 and 0.3 < trunk.get("height_m", 0) < 3):
            errors.append(f"{asset['asset']}：樹幹碰撞不合理")
    return errors, bounds


plants.check = check  # main 使用擴充後的規則

if __name__ == "__main__":
    sys.exit(plants.main())
