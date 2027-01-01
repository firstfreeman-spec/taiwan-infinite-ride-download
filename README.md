# 無限環島｜小琉球

騎機車沿著小琉球的海岸，一圈接一圈。遊戲會自己騎，你只要看風景。一圈約 12 公里，大約 15 分鐘。

## 下載

| 給誰 | 檔案 | 說明 |
|---|---|---|
| 想玩的人 | [玩家版](https://github.com/firstfreeman-spec/taiwan-infinite-ride-download/releases/latest/download/TaiwanInfiniteRide-Player.zip) | 解壓縮後點兩下「開始.bat」 |
| 想用素材的人 | [素材包](https://github.com/firstfreeman-spec/taiwan-infinite-ride-download/releases/latest/download/TaiwanInfiniteRide-Assets.zip)（約 1 GB） | 地圖、地形、模型、材質和錄音 |

請用上面的連結下載。GitHub 自動產生的「Source code」是程式碼，沒有可以直接玩的遊戲。

## 玩之前

- 需要 Windows 10 或 11 的 64 位元電腦，顯示卡要支援 DirectX 12。目前只在 RTX 4070 上試過，其他顯示卡能不能順跑還不知道。
- 要先把整個壓縮檔解壓縮，不要直接在壓縮檔裡執行。
- 第一次開啟可能要等 3 到 10 分鐘準備畫面，之後會快很多。
- 遊戲檔案沒有數位簽章，Windows 可能會跳出警告。請確認是從這一頁下載的，再決定要不要執行。
- 遊戲裡有車禍，沒有流血，但有撞擊聲和痛叫聲。聲音可以在控制面板關掉。

| 按鍵 | 功能 |
|---|---|
| P 或滑鼠右鍵 | 打開或收起控制面板 |
| V | 換成汽車或機車 |
| R | 切換路線 |
| C | 摔車（騎機車時） |
| X | 和對向來車相撞（騎機車時） |
| Alt + F4 | 結束遊戲 |

## 素材包能做什麼

素材包是遊戲用到的地圖、模型、材質和錄音，可以用 Blender、Unreal Engine 或地圖軟體打開。它不含遊戲的程式和製作工具，那些在這個程式庫，見「一起開發」。詳細內容見壓縮檔裡的「素材包說明.txt」。

## 一起開發

程式碼、地圖工具和自製模型都在這個程式庫。想修改的人可以先 Fork，再開 Pull Request。

**程式碼可以看，但還沒有選定開放原始碼授權**，著作權保留。要用在其他作品，請先在 Issues 詢問。素材各自的授權見下方。

| 資料夾 | 內容 |
|---|---|
| `game/` | Unreal Engine 5.9 專案與 C++ 程式 |
| `tools/Game/` | [地圖匯出、素材轉檔、打包與更新](tools/Game/README.md) |
| `tools/Live/` | [觀眾觸發遊戲事件](tools/Live/README.md) |
| `world/` | [地圖管線](world/gis/README.md)與自製的植物、礁岩、房屋 |
| `docs/` | [架構](docs/ARCHITECTURE.md)、[地圖介面](docs/MAP_INTERFACE.md)、[素材與授權](docs/CREDITS.md) |

### 地圖與素材要另外下載

| 檔案 | 在哪裡 | 放到哪裡 |
|---|---|---|
| 本島整圈地圖，15 個 zip | [地圖下載](https://github.com/firstfreeman-spec/taiwan-infinite-ride-download/releases/tag/maps-v1.0) | 全部解壓到 `world/tiles` |
| 地形、道路等來源圖資，5 個 zip 和 2 個 tif | 同上 | 任意資料夾，匯出時指定。小島用 `island/dtmw` |
| 小琉球地圖、轉好的模型與材質 | 上方的素材包 | 對應的參數寫在「素材包說明.txt」 |
| Epic 汽車 | [Fab](https://www.fab.com/listings/2909157b-ddfa-4cef-a925-69dc2467021f) | 用 `tools/Game/cars.py` 轉檔 |
| 騎士與雙手 | 隨 Unreal Engine 5.9 安裝 | 用 `tools/Game/hero.py`、`arms.py` 產生 |
| 小森平的音效 | [原網站](https://taira-komori.net/freesoundtw.html) | 檔名見 `tools/Game/assets.json` |
| 其他現成素材 | 網址在 `tools/Game/assets.json` | 同上 |

需要 Windows、Unreal Engine 5.9、Visual Studio 的 C++ 工具、PowerShell 7 和 [uv](https://docs.astral.sh/uv/)。Unreal 不是裝在 `C:/Program Files/Epic Games/UE_5.9` 時，把環境變數 `UE_ROOT` 設成它的位置。

文件是從內部程式庫整理來的，少數地方還會提到這裡沒有的檔案。還沒有人在另一台電腦從頭做過一次，遇到缺漏請開 Issue。

## 授權

這裡的檔案**沒有共用一個授權**，每一項各自適用自己的條款：

- 遊戲：見[使用條款](使用條款.txt)。
- 小琉球地圖資料：Open Database License (ODbL) 1.0，© OpenStreetMap contributors。
- 其他模型、材質、錄音和圖資：見[素材署名](素材署名.md)。使用 CC BY 的素材時，要附上原作者的署名。
- **機車模型沒有開放授權**，不是 CC0，也不是 CC BY。模型以 AI 工具用三陽官方網站的圖片生成，外形參考三陽迪爵，沒有取得三陽的授權。車款與商標屬於三陽，請不要拿去其他用途。

本專案與三陽、Epic Games 及各素材的作者沒有合作、贊助或背書關係。道路依照真實地圖製作；房屋外觀、招牌與店名為虛構，與實際店家無關。

權利人如果認為內容有問題，請在這個程式庫的 Issues 留言，會盡快處理。

Taiwan Infinite Ride uses Unreal® Engine. Unreal® is a trademark or registered trademark of Epic Games, Inc. in the United States of America and elsewhere. Unreal® Engine, Copyright 1998 – 2026, Epic Games, Inc. All rights reserved.
