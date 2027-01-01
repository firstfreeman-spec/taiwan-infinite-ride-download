"""檢查合成 A 行駛軌跡、影片長度及編輯器計時。"""
from pathlib import Path
import sys
import numpy as np


def check(folder, measure_only=False):
    data = np.genfromtxt(folder / "ride.csv", names=True, delimiter=",")
    road = np.fromfile(folder / "road.bin", dtype="<f8").reshape(-1, 3)
    straight = np.linalg.norm(np.diff(road, axis=0), axis=1).sum() / 100 - 10
    end = 2 * (straight + np.pi * 1.55) + 10
    frames = len(data)
    if not (frames > 300 and np.array_equal(data["frame"], np.arange(frames))
            and np.isfinite(data.view(float)).all()
            and np.all(np.diff(data["m"]) > 0)
            and 0 < end - data["m"][-1] <= .464
            and min(data["speed_kmh"]) > 0
            and 49.999 <= max(data["speed_kmh"]) <= 50.0
            and data["deck"][0] == 0 and data["deck"][-1] == 0
            and np.count_nonzero(np.diff(data["deck"])) == 2):
        raise ValueError("行程、跨界或持續行駛驗證失敗")
    if not measure_only and (folder / "ride.bgra").stat().st_size != frames * 1280 * 720 * 4:
        raise ValueError("影格數不符")
    print("frames, seconds, seam_s, peak_kmh, peak_ram_mib", frames, frames/30,
          np.argmax(data["deck"])/30, max(data["speed_kmh"]), max(data["ram_mib"]))
    warm = data[90:]
    cpu_key = "ride_cpu_ms" if "ride_cpu_ms" in data.dtype.names else "game_ms"
    for key in ("interval_ms", cpu_key, "render_ms", "gpu_ms"):
        if key == cpu_key and (np.ptp(warm[key]) == 0 or np.median(warm[key]) > np.median(warm["interval_ms"])*2):
            print(key, "invalid")
            continue
        print(key, "p50 p95 p99 max", np.percentile(warm[key], [50,95,99,100]))
    print("over_budget, samples", sum(warm["interval_ms"] > 1000/30), len(warm))


if __name__ == "__main__":
    check(Path(sys.argv[1]), sys.argv[2:] == ["True"])
