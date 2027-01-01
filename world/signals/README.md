# 花 61 路口紅綠燈素材 0.1.0

MAP-008 的提前項目，供台 9 線與花 61 路口使用，不含擺放。模型與貼圖全部由程式產生，沒有使用外部模型或照片。

| 素材 | 位置 | 燈具（編號、型式、給誰看） |
|---|---|---|
| signal_a | 台 9 線東側，迦納納三路南方 | A1 橫式北上、A2 橫式南下、A3 直式西南岔路 |
| signal_b | 台 9 線西側，斑馬線旁 | B1 橫式南下、B2 直式迦納納三路 |
| signal_c | 台 9 線西側，掃叭頂二路北角 | C1 橫式南下、C2 橫式北上、C3 橫式掃叭頂二路、C4 直式北上 |
| signal_d | 西南岔路口，261 公里牌旁 | D1 橫式迦納納三路 |

每支有 LOD0、LOD1、LOD2。面數、雜湊、燈面方位角與依據見 `0.1.0/signals.json`。signal_c 含相鄰的路燈桿，因為 C3 與 C4 掛在上面。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在燈桿底部地面中心。基座埋入地面 0.3 m。
- 四支桿都已轉到現場方向，擺放時 yaw 為 0，不要鏡像。
- 每組燈的紅、黃、綠各有獨立材質，名稱為 `M_Signal_<編號>_Red`、`_Yellow`、`_Green`。點亮時改該材質的自發光。
- 交付的模型全部未點亮，不含時相。
- 碰撞為直立膠囊，只含桿身，不含橫臂。

## 尺寸依據
| 項目 | 採用值 | 依據 |
|---|---|---|
| 燈面直徑 | 30 cm | 設置規則第 200 條允許 20、25、30 cm，現場尺寸未量 |
| 橫式燈箱底部 | 離地 5.0 m | 第 220 條為 4.6–5.6 m |
| 直式燈箱底部 | 離地 2.8 m | 第 220 條為 2.4–4.6 m |
| 橫式由左至右、直式由上至下 | 紅、黃、綠 | 第 203 條 |
| 燈箱與罩簷深綠色，鍍鋅桿不漆 | 同左 | 第 199 條 |
| 臂長 | 3.3–4.7 m | 國土測繪中心正射影像判讀，誤差約 1–2 m |
| 桿徑、彎臂半徑、路燈桿、C3 臂長 | 目視估計 | Mapillary 街景，未量測 |
| 燈面方位角 | 見 signals.json | 依道路方向與街景判讀，誤差約 10–20 度。C3 為推定 |

設置規則指《道路交通標誌標線號誌設置規則》。離地高度從燈桿底部起算，燈桿處地面若高於或低於路面，擺放時須修正。

## 重新產生
需要 Blender 5.3.1。輸出版本已存在時會拒絕覆寫。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\signals\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\signals\preview.py -- world\signals\0.1.0 <預覽圖資料夾>
```

## 檢查
不需要 Blender。

```powershell
python world\signals\verify.py world\signals\0.1.0
python -m unittest discover -s world\signals -p "test_*.py"
```

## 限制
- 燈桿坐標不在本素材內。坐標量自正射影像，商用授權未確認，見 coordination 日誌 20261224T135837Z-claude-0177。
- 時相未查明，支線燈的分組為影像研判。D 桿是否另有直式燈未確認。
- 不含行人專用號誌、倒數計時器與桿上的標誌牌。
- 尚未匯入 UE5，LOD 切換距離、燈號變換與效能都未測。
