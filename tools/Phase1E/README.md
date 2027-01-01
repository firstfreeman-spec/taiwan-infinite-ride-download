# CORE-008｜Phase 1E Windows 雙格驗收

此工具另建 Development 驗收包，使用 UE5.9、原生 Win64 工具鏈與專案 GIS 環境。原 game 的 Phase1A 指令仍用 Entry 驗證基本啟動。

## 重現

在乾淨工作樹拉取 Git LFS，依 world/gis/README.md 重建環境。用 PowerShell 7 執行，參數替換為本機路徑。

    ./tools/Phase1E/Package.ps1 -EngineRoot $engine -Python $python
    ./tools/Phase1E/Check.ps1 -Windows $windows -Evidence $folder

Windows 參數採用前一步輸出的 Archive/Windows 路徑。驗證器從封裝內容讀取 A 或 B，逐點比較共邊高度，正反各查一次每個節點的碰撞、2 cm 誤差和單次跨界。預設執行 RideCheck.exe 顯示合成 A，加 -Wuhe 顯示舞鶴 B，加 -CheckExit 自動截圖並退出。驗收時須保留整個 Windows 目錄。

## 範圍與回退

固定樣本 A、舞鶴 B 各 0.1.0。讀取鎖定摘要並通過 verify 後的兩格 1009² 高度碼與路線。封裝驗收用每第四個高度點組成顯示地形，保留全解析度共邊比較，路面採獨立單元碰撞。使用固定相機檢視接縫。完整 Landscape、球體掃掠、LOD 與較新場景的運動學騎乘另見 tools/SampleA。

原始資料、建置暫存與產出分離。失敗時保留日誌，棄用該次 Archive，回到前一驗收版本；程式使用 revert 回退。禁止提交 Saved、衍生設定、套件憑證及本機日誌。
