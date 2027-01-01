# 文旦樹素材 0.1.0

瑞穗沿線果園用的素材（MAP-008）。只交素材，沒有擺進任何地圖。

| 素材 | 內容 | 總高 | 冠幅 | 枝下高 |
|---|---|---|---|---|
| pomelo_a | 老欉 | 4.8 m | 約 6.1 m | 0.75 m |
| pomelo_a_fruit | 同上，結果期 | 4.8 m | 約 6.1 m | 0.75 m |
| pomelo_b | 成株 | 3.6 m | 約 4.6 m | 0.6 m |
| pomelo_b_fruit | 同上，結果期 | 3.6 m | 約 4.6 m | 0.6 m |
| pomelo_c | 幼株，無果 | 2.0 m | 約 2.4 m | 0.42 m |

每種有 LOD0、LOD1、LOD2。面數、雜湊、授權與碰撞見 `0.1.0/plants.json`。模型與貼圖全部由程式產生，沒有使用外部模型或照片。

## 形態依據
| 特徵 | 採用 | 來源 |
|---|---|---|
| 樹形 | 樹幹短，低處分枝後向外開展，圓寬樹冠 | [Agroforestree](https://apps.worldagroforestry.org/treedb/AFTPDFS/Citrus_maxima.PDF) 記分枝低而開展 |
| 葉 | 單葉互生，寬橢圓，長約 11–14 cm，葉柄有小翼 | [PROSEA](https://prosea.prota4u.org/view.aspx?id=1491) 記長 5–10（–20）cm，葉柄有寬翼 |
| 果 | 洋梨形，寬約 13–16 cm，黃綠色 | 同上，記近球形至洋梨形，直徑 10–20 cm |
| 樹高、冠幅、枝下高、樹幹粗細、結果數 | **估計值** | 果園修剪高度查無官方標準，沒有現場量測 |

以上取自搜尋摘要，沒有逐篇讀完原文。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在地面中心。樹幹埋入地面 0.25 m。
- 葉片須設為雙面，透明遮罩門檻 0.5。
- 碰撞為直立膠囊，只含枝下的樹幹。枝葉低垂，沒有碰撞。
- 有果與無果版本外形相同，換季時可直接替換。採收期約在 8 月下旬到 9 月。
- 株行距依 QA-005 報告，平地 8–9 m，坡地 6–7 m。
- 建議以 yaw 與 0.9–1.1 倍縮放增加變化。

## 重新產生與檢查
需要 Blender 5.3.1。輸出版本已存在時會拒絕覆寫。工具取自 world/mahogany、world/landscape 與 world/plants。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\pomelo\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\pomelo\preview.py -- world\pomelo\0.1.0 <預覽圖資料夾>
```

檢查不需要 Blender：

```powershell
python world\pomelo\verify.py world\pomelo\0.1.0
python -m unittest discover -s world\pomelo -p "test_*.py"
```

## 限制
- 沒有開花、套袋、支架與落果。
- 尚未匯入 UE5，LOD 切換距離、風吹動態與效能都未測。
