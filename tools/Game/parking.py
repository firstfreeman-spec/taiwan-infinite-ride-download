"""路邊停車：把來車的模型組成停著的車，並決定停在哪裡。

    python tools/Game/parking.py <轉好的素材>

先執行 traffic.py 與 cars.py。輸出 parked_scooter_a 到 _f 各兩級與 parked_car_a 到 _f 各三級，車頭朝 −Z。
位置由 export.py 呼叫 place 決定：港口最多，其次是街屋與路旁房屋前，海岸路段很少。同樣的地圖每次排出來都一樣。
"""

import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

import clutter
from tir_gis import glb

SCOOTERS = {"a": (0.72, 0.72, 0.72), "b": (0.02, 0.02, 0.022), "c": (0.40, 0.012, 0.012), "d": (0.015, 0.06, 0.25), "e": (0.18, 0.19, 0.20), "f": (0.05, 0.28, 0.27)}
AUTOS = {"a": ("car_01", (0.72, 0.72, 0.71)), "b": ("car_02", (0.36, 0.37, 0.38)), "c": ("car_05", (0.015, 0.015, 0.017)), "d": ("car_07", (0.70, 0.70, 0.70)), "e": ("car_07", (0.09, 0.095, 0.10)), "f": ("car_01", (0.36, 0.37, 0.38))}
LAMPS = {"M_Glow_Head": ("M_Bike_Lamp", (0.45, 0.46, 0.47, 1.0)), "M_Glow_Tail": ("M_Bike_Red", (0.28, 0.008, 0.008, 1.0))}  # 停著的車不亮燈
SIZE, HALF = 1000, 3.5  # 一格邊長、路面半寬
SLOT = 9.0  # 每隔幾公尺決定一次要不要停
SCOOTER, AUTO = (1.95, 0.85), (4.9, 2.0)  # 佔地的長與寬
PITCH = 0.92  # 並排停的機車，車身之間的距離
LEANS = {45: (0.5, (45, 28)), 90: (0.3, (90, 45, 28)), 0: (0.2, (0,))}  # 機車和馬路的夾角：各佔多少，以及深度不夠時依序改用的角度
STRETCH = 40.0  # 同一小段路用同一種停法
ROW = 9.0  # 一排最長幾公尺
PORT = 170.0  # 離漁船多近算港口


def build(ready: Path) -> dict[str, list[bytes]]:
    """停著的車，每款由精細到簡單。車身與車輪合成一個模型，才能大量擺放。"""
    kinds = {k["mesh"]: k for k in (json.loads(p.read_text("utf-8")) for p in ready.glob("traffic_*.json"))}
    wanted = {f"parked_scooter_{k}": ("scooter", c) for k, c in SCOOTERS.items()} | {f"parked_car_{k}": v for k, v in AUTOS.items()}
    out = {}
    for name, (mesh, paint) in wanted.items():
        kind = kinds[mesh]
        out[name] = []
        for lod in (1, 2) if mesh == "scooter" else (0, 1, 2):  # 機車常常整排，不必用最精細的一級
            rows: dict = {}
            for part, at, flip in [(mesh, (0, 0, 0), False)] + [(w["mesh"], w["at_cm"], w.get("flip", False)) for w in kind["wheels"]]:
                data = (ready / f"{part}_lod{lod}.glb").read_bytes()
                rough = [m["pbrMetallicRoughness"].get("roughnessFactor", 1.0) for m in json.loads(data[20 : 20 + int.from_bytes(data[12:16], "little")])["materials"]]
                sign = np.array([-1, 1, -1] if flip else [1, 1, 1], "<f4")
                move = np.array([at[1], at[2], -at[0]], "<f4") / 100  # 前、右、上（公分）換成右、上、後（公尺）
                for x, r in zip(glb.read(data), rough, strict=True):
                    material, colour = LAMPS.get(x.material, (x.material, x.colour))
                    colour = (*paint, 1.0) if material.startswith("M_Paint") else colour
                    rows.setdefault((material, colour, r), []).append((x.positions * sign + move, x.normals * sign, x.indices))
            parts = []
            for (material, colour, r), pieces in rows.items():
                base = np.cumsum([0] + [len(p[0]) for p in pieces])
                if base[-1] > 65535:
                    raise ValueError(f"{name} 的 {material} 超過 65535 點")
                parts.append(glb.Part(material, colour, np.vstack([p[0] for p in pieces]).astype("<f4"), np.vstack([p[1] for p in pieces]).astype("<f4"), None,
                                      np.concatenate([p[2].astype(int) + b for p, b in zip(pieces, base)]).astype("<u2"), r))
            out[name].append(glb.pack(f"{name}_lod{len(out[name])}", parts))
    return out


def _spots(middle, ahead, size):
    """一台車佔地上的檢查點。"""
    side = np.array([ahead[1], -ahead[0]])
    return np.array([middle + ahead * u * size[0] / 2 + side * v * size[1] / 2 for u in (-1, -0.5, 0, 0.5, 1) for v in (-1, 0, 1)])


def place(west: int, south: int, h: np.ndarray, roof: np.ndarray, streets: np.ndarray, guide, boats: np.ndarray, objects: dict, rails: list = (), halves: list | None = None) -> dict:
    """一格內停著的車。h、roof 與 streets 以 [北, 東] 排列，每公尺一點。objects 是已經擺好的電桿與路燈，rails 是護欄的位置。halves 為 guide 各條路的半寬，不指定時是環島公路。"""
    out: dict = {}
    corner = np.array([west, south])
    pick = lambda grid, xy: map_coordinates(np.asarray(grid, float), np.clip(xy - corner, 0, SIZE).T[::-1], order=1)
    poles = [x[:2] for k in ("pole", "pole_box", "lamp") for x in objects.get(k, [])]
    poles = cKDTree(np.array(poles) + corner) if poles else None
    fence = cKDTree(np.vstack(rails)) if len(rails) else None
    port = cKDTree(boats) if len(boats) else None
    taken = np.empty((0, 2))

    def fits(middle, ahead, size, road, taken):
        spots = _spots(middle, ahead, size)
        if ((spots < corner) | (spots > corner + SIZE)).any() or pick(roof, spots).max() > 0.05 or pick(streets, spots).max() > 0.25:
            return None
        if guide.tree.query(spots)[0].min() < HALF + 0.05 or (poles and poles.query(spots)[0].min() < 0.45):
            return None
        if fence and fence.query(spots)[0].min() < 0.55:
            return None
        if len(taken) and np.hypot(*(taken[:, None] - spots[None]).reshape(-1, 2).T).min() < 0.28:
            return None
        z = pick(h, spots)
        return None if np.ptp(z) > 0.22 or abs(z.mean() - road) > 0.6 or z.min() < 1.2 else float(z.mean())

    for w, way in enumerate(guide.ways):
        p, right, s = way["p"], way["right"], way["s"]
        wide = halves[w] if halves else HALF
        free = ~way["bridge"] & ~way["tunnel"]
        every = max(1, round(SLOT / 2))
        for t in range(0, len(p) - every, every):
            here = p[t, :2] + right[t] * (wide + 1.2)
            if not free[t] or not ((here >= corner) & (here < corner + SIZE)).all():
                continue
            rng = np.random.default_rng([round(float(p[t, 0]) * 10), round(float(p[t, 1]) * 10), w])  # 用座標當亂數種子，同一處每次結果相同
            roll = rng.random(4)
            beside = pick(roof, np.array([p[t, :2] + right[t] * d for d in (6, 8, 10, 12)])).max() > 0.5
            busy = (port is not None and port.query(here)[0] < PORT) or bool(clutter.inside(here)[0])  # 樣本路段比照港口，停得滿滿的
            rate = 0.80 if busy else max(0.03, 0.42 * float(guide.town(p[t : t + 1, :2])[0]), 0.30 if beside else 0)
            if roll[0] >= rate:
                continue
            along = np.array([-right[t][1], right[t][0]])
            if roll[1] < 0.14:  # 汽車，順著車道停
                name, middle = f"parked_car_{'abcdef'[int(roll[2] * 6)]}", p[t, :2] + right[t] * (wide + 0.2 + AUTO[1] / 2)
                z = fits(middle, along, AUTO, p[t, 2], taken)
                if z is not None:
                    out.setdefault(name, []).append([*(middle - corner).round(3).tolist(), round(z, 3), round(math.degrees(math.atan2(*along)) % 360, 2), 1.0])
                    taken = np.vstack([taken, _spots(middle, along, AUTO)])
                continue
            many = 1 + int(roll[2] ** (0.6 if busy else 1.8) * (9 if busy else 6))
            back = roll[3] < 0.2  # 少數是倒車停進去，斜的方向不變
            cell = np.random.default_rng([int(here[0] // STRETCH), int(here[1] // STRETCH), w])
            leans = LEANS[int(cell.choice(list(LEANS), p=[share for share, _ in LEANS.values()]))][1]  # 第一台決定之後整排相同
            for k in range(many):
                shake = rng.random(3)
                for lean in leans:
                    a = math.radians(lean)
                    step = min(PITCH / max(math.sin(a), 0.01), SCOOTER[0] + 0.3)
                    if step * k > ROW:
                        continue
                    i = min(t + step * k / 2, len(p) - 1.001)  # 路線每 2 m 一點，整排跟著路彎
                    j, f = int(i), i % 1
                    spot, side = p[j] * (1 - f) + p[j + 1] * f, right[j] * (1 - f) + right[j + 1] * f
                    side = side / np.hypot(*side)
                    front = np.array([-side[1], side[0]])
                    deep = (SCOOTER[0] * math.sin(a) + SCOOTER[1] * math.cos(a)) / 2
                    middle = spot[:2] + side * (wide + 0.2 + deep + 0.12 * shake[0])
                    a += math.radians((shake[1] - 0.5) * 7)
                    ahead = (front * math.cos(a) + side * math.sin(a)) * (-1 if back else 1)
                    z = fits(middle, ahead, SCOOTER, spot[2], taken)
                    if z is not None:
                        name = f"parked_scooter_{'aaabbbcdeeff'[int(shake[2] * 12)]}"
                        out.setdefault(name, []).append([*(middle - corner).round(3).tolist(), round(z, 3), round(math.degrees(math.atan2(*ahead)) % 360, 2), 1.0])
                        taken = np.vstack([taken, _spots(middle, ahead, SCOOTER)])
                        leans = (lean,)
                        break
    return out


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    for name, lods in build(folder).items():
        for i, data in enumerate(lods):
            (folder / f"{name}_lod{i}.glb").write_bytes(data)
        print(name, [sum(len(p.indices) // 3 for p in glb.read(x)) for x in lods], "面")
