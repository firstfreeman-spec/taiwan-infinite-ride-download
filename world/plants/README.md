# 檳榔樹與茶樹素材 0.1.0

MAP-008 的提前項目，只含這兩種植物，不含舞鶴實景擺放。模型與貼圖全部由程式產生，沒有使用外部模型或照片。

| 素材 | 內容 | 總高 |
|---|---|---|
| areca_a | 檳榔高株，有果 | 13.6 m |
| areca_b | 檳榔中株，有果，樹幹較彎 | 11.1 m |
| areca_c | 檳榔幼株，無果 | 7.3 m |
| tea_row | 修剪茶行，每段 2 m | 約 0.9 m |
| tea_bush | 單株茶叢 | 約 0.9 m |

每種有 LOD0、LOD1、LOD2。面數、雜湊、授權與碰撞建議見 `0.1.0/plants.json`。

## 使用方式
- GLB 單位為公尺，Y 向上，−Z 為北，原點在地面中心。樹幹埋入地面 0.15 m，緩坡上不露縫。
- `tea_row` 沿南北向每 2 m 放一段。茶行兩端是空的，須各放一株 `tea_bush` 在端點收尾。
- 檳榔碰撞為直立膠囊，不含樹幹彎曲。茶樹沒有碰撞。
- 葉片須設為雙面。茶枝與檳榔 LOD2 的葉片用透明遮罩，門檻 0.5。
- 建議以 yaw 與 0.9–1.1 倍縮放增加變化。

## 重新產生
需要 Blender 5.3.1。輸出版本已存在時會拒絕覆寫。

```powershell
$blender = "$env:ProgramFiles\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup --python-exit-code 3 --python world\plants\build.py -- <輸出資料夾> <貼圖暫存資料夾>
& $blender -b --factory-startup --python-exit-code 3 --python world\plants\preview.py -- world\plants\0.1.0 <預覽圖資料夾>
```

## 檢查
不需要 Blender。

```powershell
python world\plants\verify.py world\plants\0.1.0
python -m unittest discover -s world\plants -p "test_*.py"
```

## 限制
- 尺寸為一般植株的合理值，不是舞鶴現場量測。
- 尚未匯入 UE5，LOD 切換距離、風吹動態與效能都未測。
- 沒有儲存 .blend 原檔，腳本就是原始檔。
