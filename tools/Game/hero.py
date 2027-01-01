"""主角的身體：男性、172 公分、86 公斤、體脂偏高、有大肚腩，輸出 hero.fbx。

用引擎內建的 MetaHuman 參數化人體調整，不需要下載。模型是 Epic 的授權素材，不放進儲存庫。

    python tools/Game/hero.py --engine <UE_5.9> --blender <blender.exe> --work <暫存資料夾>

引擎可以指定身高、腰圍與胖瘦，但沒有體重，所以做出幾種胖瘦，再由 Blender 算體積、選最接近的一個。
hero.json 記下選了哪一個與實際的尺寸。hero.fbx 給 arms.py（雙手）與 traffic.py（車禍的騎士）使用。
"""

import json
import os
import subprocess
import sys
from pathlib import Path

HEIGHT, WAIST, WEIGHT = 172, 110, 86  # 公分、公分、公斤。大肚腩，所以腰圍取得比同體重的人粗
FATS = 0.36, 0.38, 0.395, 0.41, 0.43  # 引擎的胖瘦範圍內取幾種
MALE = 0.9  # 往男性那一端走多少
DENSITY = 1025  # 體脂約三成的人體，每立方公尺幾公斤
HEAD = 6.5  # 引擎匯出的身體沒有頭和脖子，補上幾公斤


def run(engine: Path, blender: Path, work: Path):
    (work / "project" / "Content").mkdir(parents=True, exist_ok=True)
    project = work / "project" / "Hero.uproject"
    project.write_text(json.dumps({"FileVersion": 3, "EngineAssociation": "5.9", "Plugins": [{"Name": name, "Enabled": True} for name in ("MetaHumanCharacter", "PythonScriptPlugin")]}))
    env = os.environ | {"TIR_HERO": str(work.resolve())}
    here = Path(__file__).resolve().as_posix()
    editor = engine / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
    for old in work.glob("hero*.*"):
        old.unlink()
    # 匯出人體的功能會用到內容瀏覽器，-run=pythonscript 沒有它會當掉
    subprocess.run([editor, project.resolve(), f"-ExecutePythonScript={here}", "-unattended", "-nosplash", "-nullrhi"], env=env, stdout=subprocess.DEVNULL)
    if not (work / "hero_sizes.json").exists():
        sys.exit(f"引擎沒有做出身體，原因見 {work / 'project/Saved/Logs/Hero.log'}")
    subprocess.run([blender, "-b", "--factory-startup", "--python-exit-code", "1", "-P", here], env=env, check=True, stdout=subprocess.DEVNULL)
    print((work / "hero.json").read_text(encoding="utf-8"))


def shape(work: Path):
    """在 Unreal 內執行：用引擎的人體參數做出幾種胖瘦並匯出。"""
    import unreal

    system = unreal.get_editor_subsystem(unreal.MetaHumanCharacterEditorSubsystem)
    options = unreal.FbxExportOption()
    options.level_of_detail = options.collision = False

    def build(name, fat=None, male=None):
        """fat 與 male 是 0 到 1，換算成引擎的範圍。傳回各部位尺寸。"""
        who = unreal.AssetToolsHelpers.get_asset_tools().create_asset(name, "/Game", unreal.MetaHumanCharacter, unreal.new_object(type=unreal.MetaHumanCharacterFactoryNew))
        if not system.try_add_object_to_edit(who):
            raise RuntimeError("引擎打不開新的人體")
        try:
            parts = list(system.get_body_constraints(who))  # 不轉成清單的話，下面改到的只是副本
            for part in parts:
                low, high = part.min_measurement, part.max_measurement
                want = {"Height": HEIGHT, "Waist": WAIST if fat is not None else None, "Fat": low + (high - low) * fat if fat is not None else None, "Masculine/Feminine": low + (high - low) * male}.get(str(part.name))
                if want is not None:
                    part.is_active, part.target_measurement = True, want
            system.set_body_constraints(who, parts)
            system.commit_body_state(who)
            sizes = {str(part.name): [round(part.target_measurement, 2), round(part.min_measurement, 2), round(part.max_measurement, 2)] for part in system.get_body_constraints(who)}
            if fat is not None:
                params = unreal.MetaHumanGeometryExportParams()
                params.project_path = "/Game"
                params.head_skeletal_mesh, params.full_body_skeletal_mesh, params.body_skeletal_mesh = False, False, True
                unreal.MetaHumanCharacterExportBlueprintLibrary.export_geometry(who, params)
                task = unreal.AssetExportTask()
                task.object, task.filename, task.exporter, task.options = unreal.load_asset(f"/Game/{name}_Body"), str(work / f"{name}.fbx"), unreal.SkeletalMeshExporterFBX(), options
                task.automated, task.prompt, task.replace_identical = True, False, True
                unreal.Exporter.run_asset_export_task(task)
            return sizes
        finally:
            system.remove_object_to_edit(who)

    # 哪一端是男性：肩寬對臀圍的比例較大的那一端
    ends = [build(f"end_{k}", male=k) for k in (0, 1)]
    ratio = [size["Across Shoulder"][0] / size["Hip"][0] for size in ends]
    male = MALE if ratio[1] > ratio[0] else 1 - MALE
    made = {f"hero_{k}": build(f"hero_{k}", fat, male) for k, fat in enumerate(FATS)}
    (work / "hero_sizes.json").write_text(json.dumps({"shoulder_to_hip": ratio, "male": male, "made": made}, ensure_ascii=False, indent=1), encoding="utf-8")


def volume(points, faces, at):
    """封閉表面的體積。at 放在頸部開口的中心時，開口不必補面。"""
    import numpy as np

    a, b, c = (points[faces[:, k]] - at for k in range(3))
    return abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum()) / 6)


def choose(work: Path):
    """在 Blender 內執行：由體積算體重，選最接近的一個。"""
    import bpy
    import numpy as np

    sizes, found = json.loads((work / "hero_sizes.json").read_text(encoding="utf-8")), {}
    for name in sizes["made"]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=str(work / f"{name}.fbx"))
        skin = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
        mesh = skin.data
        mesh.calc_loop_triangles()
        p = np.array([skin.matrix_world @ v.co for v in mesh.vertices])
        f = np.array([t.vertices for t in mesh.loop_triangles])
        # 引擎的面在接縫處把點拆開，合併同一處的點才找得到真正的開口
        p, same = np.unique(p.round(5), axis=0, return_inverse=True)
        f = same.reshape(-1)[f]
        edges, times = np.unique(np.sort(f[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1), axis=0, return_counts=True)
        rim = p[np.unique(edges[times == 1])]
        neck = rim[rim[:, 2] > p[:, 2].max() - 0.12].mean(axis=0)
        middle = p[(p[:, 2] > 0.95) & (p[:, 2] < 1.15) & (np.abs(p[:, 0]) < 0.12)]
        found[name] = {"kg": round(volume(p, f, neck) * DENSITY + HEAD, 1), "neck_cm": round(float(neck[2]) * 100, 1), "belly_depth_cm": round(float(np.ptp(middle[:, 1])) * 100, 1)}
    best = min(found, key=lambda name: abs(found[name]["kg"] - WEIGHT))
    (work / "hero.fbx").write_bytes((work / f"{best}.fbx").read_bytes())
    report = {"chosen": best, "all": found, "sizes_cm": {k: v[0] for k, v in sizes["made"][best].items()}}
    (work / "hero.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    if "TIR_HERO" in os.environ:
        (shape if "unreal" in sys.modules or "Unreal" in sys.executable else choose)(Path(os.environ["TIR_HERO"]))
    else:
        import argparse

        parser = argparse.ArgumentParser()
        for name in ("--engine", "--blender", "--work"):
            parser.add_argument(name, type=Path, required=True)
        x = parser.parse_args()
        run(x.engine, x.blender, x.work)
