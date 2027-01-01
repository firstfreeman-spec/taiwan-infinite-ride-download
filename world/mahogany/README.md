# 大葉桃花心木素材 0.1.0

舞鶴主要行道樹的提前項目（MAP-008）。只交素材，沒有擺進任何地圖。

**樹種未確認。** 大葉桃花心木（Swietenia macrophylla）是依影像研判與鄰近路段資料暫定，沒有官方樹種清冊。若查明為其他樹種，另做新素材，不改本版本。

| 素材 | 內容 | 總高 | 枝下高 | 樹幹半徑 |
|---|---|---|---|---|
| mahogany_a | 成株 | 約 13 m | 3.8 m | 21 cm |
| mahogany_b | 中株，樹冠較窄 | 約 10.5 m | 3.3 m | 16 cm |
| mahogany_c | 幼株 | 約 6.5 m | 2.2 m | 7.5 cm |

每種有 LOD0、LOD1、LOD2。面數、雜湊、授權與碰撞見 `0.1.0/plants.json`。模型與貼圖全部由程式產生，沒有使用外部模型或照片。

## 形態依據
| 特徵 | 採用 | 來源 |
|---|---|---|
| 葉 | 偶數羽狀複葉，小葉 4–6 對，長約 11–16 cm | [植物智](https://www.iplant.cn/bk/C98EF4BFEF5C10D3)記 3–7 對、6–21 cm |
| 樹冠 | 圓頂，少數粗枝斜上 | [Agroforestree](https://apps.worldagroforestry.org/treedb/AFTPDFS/Swietenia_macrophylla.PDF)、[PROTA](https://plantuse.plantnet.org/en/Swietenia_macrophylla_(PROTA)) 等 |
| 樹皮 | 褐色，縱裂並成片剝落，新剝處偏紅褐 | [農業知識入口網](https://kmweb.moa.gov.tw/theme_data.php?theme=plant_illustration&id=423) |
| 樹高、冠幅、枝下高、樹幹粗細 | **估計值** | 沒有現場量測 |

以上取自搜尋摘要，沒有逐篇讀完原文。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在地面中心。樹幹埋入地面 0.25 m。
- 葉片須設為雙面，透明遮罩門檻 0.5。
- 碰撞為直立膠囊，只含枝下的樹幹。
- 成株冠幅約 11 m、中株約 8.5 m，擺放時須留意枝葉伸到路面上方的淨高。
- 建議以 yaw 與 0.9–1.1 倍縮放增加變化。

## 重新產生與檢查
需要 Blender 5.3.1。輸出版本已存在時會拒絕覆寫。工具取自 world/plants 與 world/landscape。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\mahogany\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\mahogany\preview.py -- world\mahogany\0.1.0 <預覽圖資料夾>
```

檢查不需要 Blender：

```powershell
python world\mahogany\verify.py world\mahogany\0.1.0
python -m unittest discover -s world\mahogany -p "test_*.py"
```

## 限制
- 只有展葉期外觀。沒有春季落葉、新葉、花與果實。
- 尚未匯入 UE5，LOD 切換距離、風吹動態與效能都未測。
