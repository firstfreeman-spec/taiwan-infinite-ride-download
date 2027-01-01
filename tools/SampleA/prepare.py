"""僅接受固定摘要的 Sample A 或舞鶴 0.1.0 候選包。所有檢查先於 UE 暫存檔輸出。"""
import json, struct, hashlib, sys
from pathlib import Path
import numpy as np
import rasterio
from scipy.ndimage import map_coordinates
from tir_gis.verify import verify

PIN = "52171abb0dac508a422ac0dbaaf406360202baa682af9869942fb9bb6a060b2f"

def check(ok, message):
    if not ok:
        raise ValueError(message)

def read(path):
    return json.loads(path.read_bytes())

def glb(path):
    data = path.read_bytes()
    size = struct.unpack_from("<I",data,12)[0]
    doc = json.loads(data[20:20+size])
    def array(index):
        a = doc["accessors"][index]
        view = doc["bufferViews"][a["bufferView"]]
        return np.frombuffer(data, "<f4" if a["componentType"]==5126 else "<u2",
                             count=a["count"]*(3 if a["type"]=="VEC3" else 1),
                             offset=28+size+view["byteOffset"])
    for i,p in enumerate(doc["meshes"][0]["primitives"]):
        xyz=array(p["attributes"]["POSITION"]).reshape(-1,3)
        ue=xyz[:,[2,0,1]]*[-100,100,100]
        check(np.allclose(ue.max(0)[[1,2,0][i]], [300,200,500][i]), "GLB 軸向錯誤")
        yield ue[array(p["indices"])]

def prepare(path, out):
    scene = path.name == "wuhe-0.2.0.json"
    wuhe = scene or path.name == "wuhe-0.1.0.json"
    pin = "4e121b692bc8f109dfe4cf4663cfea0e8e86657aac0b47fcc23481c4f485cfe4" if wuhe else PIN
    if scene:
        pin = "ffdb713c0f722ae0e95e70a555e934f657d8dd2f885fb81d16b7828b9e1a4c11"
    base = np.array([286000,2594000,0] if wuhe else [250000,2650000,0])
    check(hashlib.sha256(path.read_bytes()).hexdigest()==pin, "候選摘要或版本不符")
    report=verify(path)
    nodes,edges,heights,axes,probes={},{},[],[],[]
    u,v=np.meshgrid(np.linspace(0,1000,1009),np.linspace(0,1000,1009))
    for i,entry in enumerate(read(path)["manifests"]):
        folder=(path.parent/entry["path"]).parent
        m=read(folder/"manifest.json")
        origin=base + np.array([0,1000*i,0] if wuhe else [1000*i,0,0])
        check(m["synthetic"] != wuhe and m["schema_version"]=="0.1" and m["engine_build"]=="unverified"
              and m["version"]==("0.2.0" if scene else "0.1.0") and np.array_equal(m["origin_enh"],origin),"非本試驗相容包")
        for p in read(folder/"probes.json"):
            local=(np.array(p["enh"])-origin)[[1,0,2]]*100
            check(np.max(abs(local-p["ue_cm"]))<=0.1,"探針誤差過大")
            probes.append([*p["enh"],*p["ue_cm"],i])
        with rasterio.open(folder/"terrain.tif") as src:
            # UE 記憶體以 X 北為快軸，GeoTIFF 第 0 列為北端
            h=map_coordinates(src.read(1).astype(float),[1000-u,v],order=1)
        q=np.rint((h-150)*128)+32768
        check(np.all((q>=0)&(q<=65535)), "高度溢位")
        heights.append(q.astype("<u2"))
        print(m["tile_id"],"max quantization mm",np.max(abs(h-150-(q-32768)/128))*1000)
        r=read(folder/"roads.json")
        nodes.update({n["id"]:n["enh"] for n in r["nodes"]})
        edges.update({e["id"]:e for e in r["edges"]})
        if scene:
            continue
        for inst in read(folder/"instances.json"):
            a=np.deg2rad(inst["yaw_deg"])
            c,s=np.cos(a),np.sin(a)
            anchor=(np.array(inst["enh"])-[250000,2650000,0])[[1,0,2]]*100
            for k,verts in enumerate(glb(folder/inst["asset"])):
                world=verts@np.array([[c,s,0],[-s,c,0],[0,0,1]])+anchor
                axes.extend([*xyz,k] for xyz in world)
    check(np.array_equal(heights[0][:,-1] if wuhe else heights[0][-1], heights[1][:,0] if wuhe else heights[1][0]),"量化後共邊不一致")
    route=[edges[e] for e in read(folder/"route.json")["ordered_edges"]]
    reverse=[edges[e] for e in read(folder/"route_reverse.json")["ordered_edges"]]
    check([(e["from"],e["to"]) for e in route]==[(e["to"],e["from"]) for e in reversed(reverse)],
          "反向路線未逐邊對應，禁止沿用正向路面")
    check(all(e["width_m"]==7 for e in route),"路寬不符")
    road=np.array([nodes[e["from"]] for e in route]+[nodes[route[-1]["to"]]])
    road=(road-base)[:,[1,0,2]]*100
    if wuhe:
        check(len(road)==2146 and np.array_equal(np.flatnonzero(road[:,0]==100000),[1027]), "舞鶴共邊不符")
    else:
        check(len(road)==1008 and np.array_equal(np.flatnonzero(road[:,1]==100000),[503])
          and np.all(np.diff(road[:,1])>0),"Sample A 跨界點不符")
    print("road",road[::100])
    out.mkdir(exist_ok=True,parents=True)
    for i,h in enumerate(heights):
        h.tofile(out/f"tile{i}.r16")
    for name,data in [("road",road),("axes",axes),("probes",probes)]:
        np.asarray(data,dtype="<f8").tofile(out/(name+".bin"))
    if scene:
        from scene import export_scene
        export_scene(path,out,road)
    print(report)

if __name__=="__main__":
    prepare(Path(sys.argv[1]),Path(sys.argv[2]))
