# 草叢、灌木與闊葉樹素材 0.1.0

樣本 A 0.3.0 使用的背景草木。模型與貼圖全部由程式產生，沒有使用外部模型或照片。外形為一般植株，**不代表特定樹種**，也不是舞鶴行道樹的認定結果。

| 素材 | 內容 | 總高 |
|---|---|---|
| grass_low | 低矮雜草，約 1.2 m 寬一叢 | 0.3 m |
| grass_tall | 高草叢，帶穗 | 1.6 m |
| shrub_a | 雜木灌叢，矮 | 1.5 m |
| shrub_b | 雜木灌叢，高 | 2.8 m |
| tree_a | 闊葉樹，中株 | 8.8 m |
| tree_b | 闊葉樹，高株 | 12.9 m |

每種有 LOD0、LOD1、LOD2。面數、雜湊、授權與碰撞建議見 `0.1.0/plants.json`，格式與 world/plants 相同。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在地面中心。
- 樹有直立膠囊碰撞，只含樹幹。草與灌木沒有碰撞。
- 葉片須設為雙面。葉簇用透明遮罩，門檻 0.5。草葉是實體面，不用遮罩。
- LOD2 只適合遠景，近看樹冠有稜角。

## 重新產生與檢查
需要 Blender 5.3.1。輸出版本已存在時會拒絕覆寫。網格工具取自 world/plants。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\landscape\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\landscape\preview.py -- world\landscape\0.1.0 <預覽圖資料夾>
```

檢查不需要 Blender：

```powershell
python world\landscape\verify.py world\landscape\0.1.0
python -m unittest discover -s world\landscape -p "test_*.py"
```

## 限制
- 尺寸為合理值，沒有現場量測。
- 尚未匯入 UE5，LOD 切換距離、風吹動態與效能都未測。
