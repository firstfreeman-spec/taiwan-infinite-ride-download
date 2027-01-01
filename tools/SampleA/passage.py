"""核對 1C 的實機證據。只適用固定的 Sample A 與舞鶴 相機、配色與路徑。"""
import hashlib
import re
import sys
import warnings
from pathlib import Path

import numpy as np
import rasterio

root = Path(sys.argv[1])

def require(ok, message):
    if not ok:
        raise ValueError(message)

def inspect(name):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(root / f"{name}.png") as src:
            r,g,b = src.read([1,2,3]).astype(int)
    require(r.shape == (1440,2560), name)
    asphalt = (r>40)&(r<=(110 if wuhe else 109))&(abs(g-r)<25)&(b>g)&(b-r<35)
    gaps = int(np.sum(~asphalt.any(axis=0)))
    black = int(np.sum((r<10)&(g<10)&(b<10)))
    print(name, "no_asphalt_columns",gaps,"black_pixels",black)
    if name != "control":
        require(black==0 and gaps==0,name+" 地形或道路出現空缺")
    return hashlib.sha256((root/f"{name}.png").read_bytes()).digest()

wuhe=(root/"north.png").exists()
rows = (root/"passes.txt").read_text(encoding="utf-8-sig").splitlines()
require(len(rows)==6,"趟數不足")
for i,line in enumerate(rows):
    v = {k:float(val) for k,val in re.findall(r"(\w+)=([0-9.]+)",line)}
    require(v["pass"]==i+1 and v["reverse"]==i%2 and v["samples"]==(8581 if wuhe else 8057) and v["changes"]==1,line)
    require(v["miss"]==v["obstructions"]==0 and max(v[k] for k in ("endpoint_cm","jump_cm","max_cm"))<=2,line)
images={name:inspect(name) for name in ["control","far","near","return"]}
print("near_return_identical", images["near"]==images["return"])
for direction in (["north","south"] if wuhe else ["east","west"]):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", rasterio.errors.NotGeoreferencedWarning)
        with rasterio.open(root / f"{direction}.png") as src:
            r,g,b=src.read([1,2,3])
    require(np.sum((r>210)&(g<175)&(b<100))>5000, direction+" 未見橙色探針")
stats=np.genfromtxt(root/"frames.csv",delimiter=",",names=True,encoding="utf-8-sig")
require(len(stats)==(804 if wuhe else 750) and np.all(np.isfinite(stats.tolist())),"遙測不完整")
for key in stats.dtype.names[2:]:
    print(key,"p50/p95/max", np.percentile(stats[key],[50,95,100]))
print("capture_hz",1000/stats["frame_ms"].mean())
print("steady_hz",1000/stats["frame_ms"][stats["pass"]>1].mean())
