import re
import unittest
from pathlib import Path

import numpy as np

import assets
import export
import overlap
import scenery
import sound
import town
from test_scenery import straight


class LoopTest(unittest.TestCase):
    def test_noise_loops_without_a_jump_in_level(self):
        x = sound.band(np.random.default_rng(1).normal(size=(sound.RATE * 12, 2)), 200, 4000)
        y = sound.loop(x, 3)
        self.assertEqual(len(y), sound.RATE * 9)
        n = sound.RATE // 2
        around = np.vstack([y[-n:], y[:n]])
        self.assertAlmostEqual(float((around**2).mean() / (y**2).mean()), 1, delta=0.15)
        self.assertLess(np.abs(y[0] - y[-1]).max(), np.abs(np.diff(y, axis=0)).max() * 1.5)

    def test_engine_keeps_its_beat_across_the_seam(self):
        beat = 1 / 28.45
        t = np.arange(sound.RATE * 8) / sound.RATE
        x = (np.exp(-(t % beat) * 120) * np.sin(t % beat * 900))[:, None].repeat(2, axis=1)
        y = np.vstack([sound.loop(x, 0.4, True)] * 2)[:, 0]
        a = np.abs(y) > 0.35 * np.abs(y).max()
        start = np.flatnonzero(a & ~np.roll(a, 1))
        start = start[np.append(True, np.diff(start) > sound.RATE * beat * 0.5)]
        self.assertLess(np.abs(np.diff(start) / sound.RATE - beat).max(), beat * 0.05)

    def test_fingerprint_ignores_only_the_tag(self):
        body = b"\xff\xfb\x94\x64" + bytes(range(256))
        tag = b"ID3\x04\x00\x00\x00\x00\x01\x02" + bytes(130)
        self.assertEqual(assets.fingerprint(tag + body), assets.fingerprint(body))
        self.assertNotEqual(assets.fingerprint(tag + body[:-1]), assets.fingerprint(body))

    def test_once_keeps_its_length_and_ends_quietly(self):
        x = np.random.default_rng(3).normal(size=(sound.RATE, 2))
        y = sound.once(x, 0.9)
        self.assertEqual(len(y), len(x))
        self.assertAlmostEqual(float(np.abs(y).max()), 0.9, delta=0.05)
        self.assertLess(np.abs(y[-1]).max(), 0.01)

    def test_hush_lowers_only_the_bursts(self):
        x = np.random.default_rng(4).normal(size=(sound.RATE * 10, 2)) * 0.05
        x[sound.RATE * 5 : sound.RATE * 6] *= 6
        y = sound.hush(x, 1)
        loud = lambda v, a, b: np.sqrt((v[int(a * sound.RATE) : int(b * sound.RATE)] ** 2).mean())
        self.assertAlmostEqual(loud(y, 1, 4) / loud(x, 1, 4), 1, delta=0.05)
        self.assertLess(loud(y, 5.3, 5.7) / loud(y, 1, 4), 1.6)

    def test_level_never_clips(self):
        x = np.random.default_rng(2).normal(size=(sound.RATE, 2))
        x[500] = 90
        y = sound.level(x, -20)
        self.assertLess(np.abs(y).max(), 1)


class AmbienceTest(unittest.TestCase):
    def test_changes_from_fields_to_town_to_sea(self):
        guide = straight(6000)
        line = guide.ways[0]["p"]
        line = np.column_stack([np.interp(np.arange(0, 5900, export.STEP), guide.ways[0]["s"], line[:, k]) for k in range(3)])
        corners = [[200000, 2640000 + 1000 * k] for k in range(6)]
        land, sea = np.zeros((20, 20, 3)), np.zeros((20, 20, 3))
        land[..., 0], sea[..., 2] = 1, 1
        bore = np.zeros(len(guide.ways[0]["p"]) - 1, bool)
        bore[1000:1200] = True  # 里程 2000 至 2400
        out = export.ambience(line, corners, [land] * 4 + [sea] * 2, [((), guide.ways[0]["p"], bore)], guide)
        self.assertEqual(out.shape, (590, 5))
        at = lambda metre: out[metre // 10] / 255
        self.assertGreater(at(250)[0], 0.9)
        self.assertGreater(at(1800)[1], 0.9)
        self.assertGreater(at(2200)[4], 0.9)
        self.assertLess(at(1800)[4], 0.1)
        self.assertGreater(at(5000)[3], 0.9)
        self.assertLess(at(1800)[3], 0.1)


class OverlapTest(unittest.TestCase):
    def test_own_buildings_have_no_overlapping_faces(self):
        for name, lods in town.build().items():
            for data in lods:
                self.assertEqual(overlap.pairs(overlap.parts_of(data)), {}, name)

    def test_overlapping_faces_are_moved_apart(self):
        slab = np.array([[0, 0, 0], [4, 0, 0], [4, 0, 4], [0, 0, 4]], float)
        up, down = np.array([[0, 2, 1], [0, 3, 2]]), np.array([[0, 1, 2], [0, 2, 3]])
        small = slab * 0.5 + [1, 0, 1]
        for other, turn in ((small, up), (small, down)):
            parts = [(slab, up), (other, turn)]
            self.assertTrue(overlap.pairs(parts))
            done, moved = overlap.separate(parts)
            self.assertGreater(moved, 0)
            self.assertEqual(overlap.pairs(done), {})
        self.assertGreater(done[0][0][0, 1], done[1][0][0, 1])  # 朝上的面仍在上面

    def test_faces_that_stay_overlapped_are_rejected(self):
        slab = np.array([[0, 0, 0], [4, 0, 0], [4, 0, 4], [0, 0, 4]], float)
        up = np.array([[0, 2, 1], [0, 3, 2]])
        with self.assertRaises(ValueError):
            overlap.separate([(slab, up), (slab * 0.5, up)], passes=0)

    def test_sounds_match_the_game(self):
        code = (Path(__file__).parents[2] / "game/Source/TaiwanInfiniteRide/TirSound.cpp").read_text(encoding="utf-8")
        played = re.findall(r'TEXT\("(\w+)"\)', re.search(r"Names\[Count\] = \{(.*?)\};", code)[1])
        self.assertEqual(played, list(export.SOUNDS))
        once = re.findall(r'TEXT\("(\w+)"\)', re.search(r"Shorts\[OnceCount\] = \{(.*?)\};", code)[1])
        self.assertEqual(once, list(export.ONCE))


if __name__ == "__main__":
    unittest.main()
