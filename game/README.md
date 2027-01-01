# 遊戲

可直接開啟的 Windows 遊戲，第一人稱自動騎行。現在的地圖是小琉球，一圈約 12.0 公里；同一個程式也能載入本島環島。

| 位置 | 內容 |
|---|---|
| `Source/TaiwanInfiniteRide` | 遊戲本體 |
| `TirRider` | 騎乘、地圖載入與卸載、直播中更新 |
| `TirRoute` | 行駛線與路線切換 |
| `TirSky`、`TirLook`、`TirBeam` | 日夜與天氣、鏡頭效果、車燈 |
| `TirTraffic`、`TirCrash` | 對向車、車禍 |
| `TirSound`、`TirPanel` | 聲音、控制面板 |
| `TirSpout`、`TirWindow` | 送畫面給 OBS、無框視窗 |
| `Source/TirImport` | 只在編輯器使用，把匯出資料變成每格一張關卡 |

- 地圖格的載入距離寫在 `TirRider.cpp` 開頭，約 1.2 公里內開始載入。
- `Content/Map`、`Content/Ride` 由工具產生，不提交。
- 已停用 AndroidFileServer 外掛，編輯器不會再把 SecurityToken 寫進 DefaultEngine.ini。

製作、檢查方式與實測數字見 [tools/Game](../tools/Game/README.md)，整體架構見 [ARCHITECTURE.md](../docs/ARCHITECTURE.md)。
