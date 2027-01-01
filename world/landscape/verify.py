"""獨立檢查草木 GLB。規則沿用 world/plants/verify.py，只換尺寸與面數上限。"""

import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("plant_verify", Path(__file__).resolve().parents[1] / "plants" / "verify.py")
plants = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plants)

plants.SIZE = {
    "grass_low": ((0.18, 0.55), 2.2), "grass_tall": ((1.2, 1.9), 3.0),
    "shrub_a": ((1.2, 2.0), 3.2), "shrub_b": ((2.3, 3.3), 4.2),
    "tree_a": ((7.8, 9.8), 9.5), "tree_b": ((11.5, 14), 11.5),
}
plants.MAX_TRIANGLES = (6000, 2000, 650)
check = plants.check

if __name__ == "__main__":
    sys.exit(plants.main())
