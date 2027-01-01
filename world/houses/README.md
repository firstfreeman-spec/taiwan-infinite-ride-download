# 透天厝與鐵皮屋素材 0.1.0

舞鶴沿線聚落的提前項目（MAP-008）。只交素材，沒有擺進任何地圖。

外形為一般臺灣鄉間房屋，**不對應任何真實住戶或地址**，沒有招牌、門牌或文字。模型與貼圖全部由程式產生，沒有使用外部模型或照片。

| 素材 | 內容 | 建物寬 × 深 | 總高 |
|---|---|---|---|
| townhouse_a | 三層樓窄面透天厝，米色面磚，屋頂有樓梯間與水塔 | 4.5 × 12 m | 約 14.8 m（含水塔） |
| townhouse_b | 兩層樓獨棟透天厝，粉色面磚，頂樓鐵皮加蓋 | 7.2 × 10 m | 約 10 m |
| metal_a | 鐵皮廠房，大鐵捲門 | 9 × 13 m | 約 6.1 m |
| metal_b | 農用鐵皮工寮，正面敞開 | 6 × 5 m | 約 3.7 m |

每種有 LOD0、LOD1、LOD2。面數、雜湊、授權與碰撞見 `0.1.0/houses.json`。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在建物地面中心。基礎埋入地面 0.3 m。
- yaw 0 時正面朝北，因此 yaw 等於正面的方位角。不要縮放或鏡像。
- 陽台凸出 1.15–1.3 m，屋簷凸出約 0.45 m，擺放時須另留空間。
- townhouse_a 可以 4.5 m 間距相連成排。左側牆的窗戶與冷氣會伸入鄰棟，相連時看不到。
- 碰撞為方塊，`center_enh` 是相對原點的東、北、高，隨 yaw 旋轉。不含陽台、柱與屋簷。metal_b 只有三面牆，可以進入。
- 全部為不透明材質。玻璃為深色實面，沒有室內。

## 尺寸依據
- 面寬 4.5 m 參考[房產網站的一般說明](https://chinatimes.com/realtimenews/20231014000007-264419?chdtv=)（約 4.2–4.6 m），只讀過搜尋摘要。
- 其餘樓高、深度、門窗與鐵皮屋尺寸都是**估計值**，沒有現場量測。

## 重新產生與檢查
需要 Blender 5.3.1。輸出版本已存在時會拒絕覆寫。工具取自 world/plants。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\houses\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\houses\preview.py -- world\houses\0.1.0 <預覽圖資料夾>
```

檢查不需要 Blender：

```powershell
python world\houses\verify.py world\houses\0.1.0
python -m unittest discover -s world\houses -p "test_*.py"
```

## 限制
- 尚未匯入 UE5，LOD 切換距離、夜間燈光與效能都未測。
- 只有四種外形，大量擺放會看出重複。
