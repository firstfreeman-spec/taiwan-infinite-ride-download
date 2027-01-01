# 樟樹素材 0.1.0

舞鶴段與瑞穗外環道的行道樹素材（MAP-008）。只交素材，沒有擺進任何地圖。

| 素材 | 內容 | 總高 | 冠幅 | 枝下高 | 樹幹半徑 |
|---|---|---|---|---|---|
| camphor_a | 大株 | 10 m | 約 9 m | 2.6 m | 19 cm |
| camphor_b | 中株 | 8 m | 約 7 m | 2.2 m | 13 cm |
| camphor_c | 幼株 | 5 m | 約 4 m | 1.7 m | 7 cm |

每種有 LOD0、LOD1、LOD2。面數、雜湊、授權與碰撞見 `0.1.0/plants.json`。模型與貼圖全部由程式產生，沒有使用外部模型或照片。

## 形態依據
| 特徵 | 採用 | 來源 |
|---|---|---|
| 高度、樹徑 | 高 5–10 m，樹徑 14–38 cm | QA-015 報告引用的公路局路樹清冊：高 4–11 m，多為 7–10 m，樹徑 14–50 cm。未經獨立檢驗 |
| 葉 | 單葉互生，卵狀橢圓形，長約 8–11 cm | [臺灣大學植物標本館](https://tai2.ntu.edu.tw/species/333%20003%2003%200)等，台灣資料記長 5–12 cm |
| 樹皮 | 褐色，不規則縱裂 | [香港中文大學植物標本室](https://syhuherbarium.sls.cuhk.edu.hk/collections/factsheet/cinnamomum-camphora/)等 |
| 冠幅、枝下高、樹形 | **估計值** | 沒有現場量測 |

植物形態取自搜尋摘要，沒有逐篇讀完原文。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在地面中心。樹幹埋入地面 0.25 m。
- 葉片須設為雙面，透明遮罩門檻 0.5。
- 碰撞為直立膠囊，只含枝下的樹幹。
- 大株枝葉較寬，擺在路旁時須留意伸到路面上方的淨高。
- 建議以 yaw 與 0.9–1.1 倍縮放增加變化。

## 重新產生與檢查
需要 Blender 5.3.1。輸出版本已存在時會拒絕覆寫。工具取自 world/mahogany、world/landscape 與 world/plants。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\camphor\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\camphor\preview.py -- world\camphor\0.1.0 <預覽圖資料夾>
```

檢查不需要 Blender：

```powershell
python world\camphor\verify.py world\camphor\0.1.0
python -m unittest discover -s world\camphor -p "test_*.py"
```

## 限制
- 沒有花、果實與大量紅葉的外觀。
- 葉脈以貼圖的一般羽狀紋路表示，沒有做出三出脈。
- 尚未匯入 UE5，LOD 切換距離、風吹動態與效能都未測。
