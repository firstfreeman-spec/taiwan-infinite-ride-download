# 血桐、構樹、銀合歡素材 0.1.0

小琉球環島公路旁次生林常見的三種樹（MAP-012），用來取代島上原本種的桃花心木。

| 素材 | 內容 | 總高 | 枝下高 | 樹幹半徑 |
|---|---|---|---|---|
| macaranga_a | 血桐，成株 | 約 6.2 m | 1.2 m | 13 cm |
| macaranga_b | 血桐，幼株 | 約 3.2 m | 0.5 m | 5.5 cm |
| mulberry_a | 構樹，成株 | 約 8 m | 1.4 m | 14 cm |
| mulberry_b | 構樹，幼株 | 約 3.4 m | 0.5 m | 4.5 cm |
| leucaena_a | 銀合歡，成株 | 約 7.4 m | 1.7 m | 7.5 cm |
| leucaena_b | 銀合歡，幼株 | 約 4 m | 0.9 m | 3.5 cm |

每種有 LOD0、LOD1、LOD2。面數、雜湊與授權見 `0.1.0/plants.json`。模型與貼圖全部由程式產生，沒有使用外部模型或照片。

## 形態依據
| 樹種 | 採用 | 來源 |
|---|---|---|
| 血桐 | 葉柄接在葉面內側（盾狀），闊卵形，葉長 8–32 cm、葉柄 6–27 cm；主幹短、分枝低 | [Agroforestree](https://apps.worldagroforestry.org/treedb2/speciesprofile.php?Spid=1092)、[臺灣植物資訊整合查詢系統](https://tai2.ntu.edu.tw/species/415%20025%2002%200)、[香港浸會大學](https://eo.hkbu.edu.hk/eo-services/services-facilities/Landscape-Maintenance/List-of-Trees-on-Campus/Macaranga-tanarius-var--tomentosa.html) |
| 構樹 | 葉心形、粗鋸齒，長 6–18 cm，幼枝葉常 3–5 裂；樹皮灰而平滑 | [Trees and Shrubs Online](https://www.treesandshrubsonline.org/articles/broussonetia/broussonetia-papyrifera) |
| 銀合歡 | 二回羽狀複葉，羽片 6–8 對；樹冠窄而疏；樹皮深灰褐、縱裂 | [Trees and Shrubs Online](https://www.treesandshrubsonline.org/articles/leucaena/leucaena-leucocephala/) |
| 樹高、冠幅、枝下高、樹幹粗細 | **估計值** | 沒有現場量測 |

銀合歡的小葉畫得比實際寬、數量較少，遠看才不會破碎。

## 為什麼不用引擎內建的工具
UE 5.9 的 [Procedural Vegetation Editor](https://dev.epicgames.com/documentation/unreal-engine/procedural-vegetation-editor-in-unreal-engine) 可以從種子長出枝幹，但仍是實驗版，葉片模型與貼圖要自備。它是為 Nanite 植物設計，專案的植物沒有用 Nanite。5.7 版有使用者回報[關掉 Nanite 匯出時葉子會壞掉](https://forums.unrealengine.com/t/procedural-vegetation-editor-cannot-export-non-nanite-foliage/2718593)，5.9 是否修好沒有測。日後改用時，這裡的葉片貼圖可以直接沿用。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在地面中心。樹幹埋入地面 0.25 m。
- 葉片須設為雙面，透明遮罩門檻 0.5。
- 成株冠幅最寬約 10 m，擺放時須留意枝葉伸到路面上方的淨高。

## 重新產生與檢查
需要 Blender 5.0 以上（0.1.0 以 5.0.1 產生）。輸出版本已存在時會拒絕覆寫。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\thicket\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\thicket\preview.py -- world\thicket\0.1.0 <預覽圖資料夾>
```

檢查不需要 Blender：

```powershell
python world\thicket\verify.py world\thicket\0.1.0
python -m unittest discover -s world\thicket -p "test_*.py"
```

## 限制
- 還沒匯入 UE5，LOD 切換距離、風吹動態與效能都未測。
- 血桐與構樹沒有花果，銀合歡只有豆莢。
