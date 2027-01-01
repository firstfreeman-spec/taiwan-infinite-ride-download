"""對向來車：製作程式寫出的車款資料，遊戲程式要讀得懂。"""

import re
import unittest
from pathlib import Path

import cars
import traffic

CODE = (Path(__file__).parents[2] / "game/Source/TaiwanInfiniteRide/TirTraffic.cpp").read_text(encoding="utf-8")


class Same(unittest.TestCase):
    def test_fields(self):
        known = set(re.findall(r'TEXT\("([a-z_]+)"\)', CODE))
        self.assertLessEqual(set(traffic.KIND), known)
        for wheel in traffic.KIND["wheels"]:
            self.assertLessEqual(set(wheel), known)

    def test_meshes(self):
        kind = traffic.KIND
        self.assertEqual({kind["mesh"], kind["rider"], *(x["mesh"] for x in kind["wheels"])}, set(traffic.FACES))

    def test_wheels_touch_the_road(self):
        for wheel in traffic.KIND["wheels"]:
            self.assertLess(abs(wheel["at_cm"][2] - wheel["radius_cm"]), 1)

    def test_changing_colours(self):
        for name in re.findall(r'TEXT\("M_((?:Paint|Cloth)_\w+)"\)', CODE):
            self.assertIn(name, traffic.LOOKS | cars.LOOKS)

    def test_cars(self):
        info = {f"01_{x}.glb": {"low": [-200, -100, 18], "high": [220, 100, 170]} for x in ("body",)}
        for name, (ahead, side) in {"Front_L": (150, -75), "Front_R": (150, 75), "Rear_L": (-120, -75), "Rear_R": (-120, 75)}.items():
            info[f"01_{name}.glb"] = {"low": [ahead - 35, side - 12, -2], "high": [ahead + 35, side + 12, 68]}
        kind, middle = cars.kind("01", info)
        self.assertLessEqual({*kind, *kind["wheels"][0]}, set(re.findall(r'TEXT\("([a-z_]+)"\)', CODE)))
        self.assertEqual((middle, kind["base_cm"], kind["length_cm"]), (15, 270, 420))
        self.assertEqual([x["at_cm"] for x in kind["wheels"]], [[135, -75, 35], [135, 75, 35], [-135, -75, 35], [-135, 75, 35]])
        self.assertEqual([(x["steer"], x["flip"]) for x in kind["wheels"]], [(True, True), (True, False), (False, True), (False, False)])
        self.assertLessEqual({x for x in cars.SLOTS.values() if x}, set(cars.LOOKS))

    def test_fall(self):
        """摔倒用的骨架要接得起來，而且每個關節在匯入程式裡都有活動範圍。"""
        bones = traffic.FALL
        self.assertEqual([k for k, v in bones.items() if v is None], ["pelvis"])
        order = list(bones)
        for name, parent in bones.items():
            if parent:
                self.assertLess(order.index(parent), order.index(name))
        code = (Path(__file__).parents[2] / "game/Source/TirImport/TirImportCommandlet.cpp").read_text(encoding="utf-8")
        table = code[code.index("const FJoint Joints[]"):code.index("int32 Set = 0;")]
        known = set(re.findall(r'\{TEXT\("(\w+)"\)', table))
        self.assertEqual({re.sub(r"_[lr]$", "", x) for x in bones} - {"pelvis"}, known)
        self.assertIn(f"Set == {len(bones) - 1} && Bones->SkeletalBodySetups.Num() == {len(bones)}", code)

    def test_seeds(self):
        self.assertLessEqual(set(traffic.SEEDS), set(traffic.LOOKS))


if __name__ == "__main__":
    unittest.main()
