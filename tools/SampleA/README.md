# Sample A｜UE 5.9 編輯器匯入驗證

CORE-006，承接 CORE-003～005，僅限合成樣本 0.1.0。輸入採 PR #3 的 5ffbe5c 與其鎖定環境。主遊戲不依賴本工具。輸出是可重建的編輯器場景與 PNG，沒有儲存 .umap。

## Windows 重現
需要 PowerShell 7、UE 5.9.0、VS C++ x64、Windows SDK、Git LFS、uv 0.14。用短路徑，以免 GDAL 或編譯器路徑過長。在本分支根目錄，UE_ROOT 指向包含 Engine 的目錄。以下假設 ../sample 是另一個乾淨 clone。

```powershell
git -C ../sample switch --detach 5ffbe5c
git -C ../sample lfs pull
Push-Location ../sample/world/gis
uv sync --locked
$py = (Resolve-Path .venv/Scripts/python.exe).Path
Pop-Location
$tiles = (Resolve-Path ../sample/world/tiles).Path
$env:TIR_RELEASE = Join-Path $tiles sample-a-0.1.0.json
& $py -m pytest tools/SampleA/test_prepare.py -q
./tools/SampleA/Run.ps1 -Tiles $tiles -Python $py -EngineRoot $env:UE_ROOT
```

Run.ps1 每次建立暫存目錄，輸入固定 SHA-256，依 tir_gis.verify 核對清單、相依、格式、檔案大小、摘要、外圈及道路；engine_build=unverified 只作本次編輯器驗證，不可當作正式發布。暫存 Data 只使用本次執行產生的可信檔案。指定 -Port 可避開已占用的本機埠。

## 如何閱讀結果
- TIR probes 以每格西南角為水平原點，X 北、Y 東、Z 高程，單位公分。以 GLB 原始頂點與索引重建測向件，讀取樣本的三角形格式，不是通用 GLB 匯入器。第一件檢查紅東 300、綠上 200、藍北 500 公分。
- 1001² GeoTIFF 雙線性重採樣至 1009²，間距 100000/1008 cm，Z 中心 150 m、步階 1/128 m。兩個 ALandscape 各 8×8 components，2×2 sections，每 section 63 quads。讀回全部高度碼及共邊，任一不符就停止。量化誤差不涵蓋重採樣或來源誤差。
- 1C 取代 1B 展示覆層。路線按 1,008 個點切為兩個獨立的 7 m 寬碰撞網格，各段路面高於剖面 1 cm，標線高於剖面 1.8 cm 且不參與碰撞。驗證逆向 JSON 逐邊對應才反轉同一路徑。原始資料不變。
- 每段八等分，每趟含首尾共 8,057 個位置。對中心線上下 160 cm 進行半徑 30 cm 的世界球掃掠。橙球由接觸位置驅動，物件本身不模擬重力。檢查命中元件及切換次數；相鄰球心再加 5 mm 垂直間隙掃過，檢查阻擋。另忽略路面對底層 Landscape 做垂直射線。max_cm 為球底對中心線剖面最大絕對差，jump_cm 為相鄰兩次誤差變化，endpoint_cm 含兩端與跨界點。東西向照片用實測接縫球心重新擺位。
- 近景 LOD0，遠景其他區域 LOD2，道路旁 20 m 緩衝或接觸格線的元件固定 LOD0。第 1、2 趟近景，第 3、4 趟套用遠景保護，第 5、6 趟恢復。結束後另拍 near、control（全 LOD2）、far（保護）、return。passage.py 只針對固定鏡位檢查每欄路面顏色覆蓋與黑色空洞，對照組供診斷，無法證明任意視角或中間每幀無瑕疵。
- frames.csv 取每趟首批之後 125 個編輯器 tick，每批最多 64 個位置，一次 720p SceneCapture。frame_ms 是批次起點間隔，query_batch_ms 是掃掠與更新的牆鐘耗時，不是整個 CPU 幀。GPU 為 RHI 計時，RAM 為編輯器程序，gpu.csv 是 nvidia-smi 每約一秒整卡用量（含其他程式）。這是加速的編輯器通行測試，不是機車動力、實時速度、正式遊戲幀率或 OBS 長測。
- 驗收以 Run.ps1 回傳成功、TIR failures=0、passes.txt 六筆與現場檢查結果為準。支援在乾淨目錄重建，不要把 UE 自動產生的設定或暫存檔加入版本庫。只限合成 A，未進入 1D。

## CORE-009 合成 A 騎乘
在原 Run.ps1 命令加入 -Ride，另預留至少 45 GiB。通行測試後同一個 UE 編輯器先跑效能，再以相同步長回放錄影。輸出目錄 Data 中執行下列命令轉為無聲 H.264。

    ffmpeg -f rawvideo -pixel_format bgra -video_size 1280x720 -framerate 30 -i ride.bgra -c:v libx264 -crf 17 -pix_fmt yuv420p -movflags +faststart ride.mp4

僅用 0.1.0。每個編輯器 tick 前進 1/30 模擬秒，按三維中心線里程在右側偏移 155 cm，每步射線必須命中道路。前視 5 至 20 m 估算曲率，依彎度限速、最高 50 km/h、兩端預留 5 m 進入半圓回轉。車首和兩支架採攝影機局部網格，儀表為固定刻度。視點高 145 cm，俯角 9 度，水平視野 88 度。屬運動學原型，沒有輪胎、懸吊、實際交通或音效。

ride.csv 為第一趟，第二趟輸出原始影格。ride_check.py 驗證第一趟里程單調、雙向各跨界一次、巡航峰值與持續位移，核對影片位元組長度。前 90 個 tick 不計入時間統計。interval_ms 為編輯器 tick 間隔，game_ms、render_ms 取 UE 執行緒計時，gpu_ms 取 RHI，計時可能落後且包含編輯器工作。固定步長影片不代表即時效能。無 OBS、無直播長測。原始檔保留本地，勿提交。

## CORE-007 舞鶴 2023 實測
使用 PR #17 提交 3bbfca5 的獨立工作樹，拉取 LFS，依其 world/gis/README.md 建立鎖定環境。將 PYTHONPATH 指向該樹 world/gis/src。以下變數為該工作樹、Python 執行檔與 UE5.9 路徑。

    ./tools/SampleA/Run.ps1 -Tiles "$mapRoot/world/tiles" -Python $python -EngineRoot $engineRoot -Wuhe -Ride

完整去回錄影預留 45 GiB。驗證固定摘要後載入兩格，X 向北、Y 向東，原點為 E286000 N2594000。南北共邊 X=100000 cm。四等分每段，共 8581 點，每方向三趟，沿用上文碰撞與 LOD 門檻。兩格常駐，對照圖 control 僅供診斷。此包無 GLB 測向件，使用地形探針與讀回高度檢查方向。畫面仍為分層設色與測試標線。

CORE-011 自南向北巡航目標 50 km/h。舞鶴 0.1.0 的 speed_mps 為推定值，保留原始套件，於騎乘控制器套用已核准的巡航設定。兩個固定樣本的驗證器檢查峰值達 50 km/h、全程不超速、兩次跨界與不停車續行。兩個樣本的 ride_cpu_ms 取代舊 game_ms，量測單次路線更新、碰撞查詢、攝影機及擷取提交的牆鐘時間，包含首幀建模，統計排除前 90 幀。遊戲執行緒總時間需另測。匯入秒數從建立地形起算到編譯等待及高度讀回完成。影片轉檔命令同上。

## CORE-011 連續巡航
Run.ps1 的 -MeasureOnly 執行一圈再多行駛 10 m，輸出 ride.csv。-Ride 另錄影重跑。-Continuous 持續在背景更新 SceneCapture，不保留逐幀資料，啟動後回報編輯器 PID，結束時只關閉該測試實例。三種模式擇一，舞鶴另加 -Wuhe。

兩個開放樣本沿右側偏移 155 cm，兩端以半徑 155 cm 的半圓接回另一側。回轉目標 1.6 m/s，直路巡航 50 km/h，通過起點時維持速度。固定每 tick 推進 1/30 模擬秒。此為開放測試路段的運動學回轉，完整閉環沿主線接續。里程為雙向中心線加回轉弧長。

## CORE-010 舞鶴 0.2.0 場景
在包含 PR #20 的工作樹拉取 LFS。以該樹 world/gis 鎖定環境設定 Python 與 PYTHONPATH，沿用上文命令，將 -Wuhe 換成 -Scene。加 -Ride 執行去回測試及錄影，或用 -MeasureOnly 量測一圈再前進 10 m。

- 先驗清單摘要、GIS 資料與各組推定依據、數量。兩份 road.glb 由原道路網格與標線取代，避免重複路面。其餘 19126 筆依 ENH、比例與北向順時針角轉換，按 100 m 方格與碰撞需求合批。輸出 79 組，UE 讀回數量及索引後才能通過。
- scene.py 針對固定 GLB 版本的單節點三角網格。貼圖採頂點 UV 取色與固定方向明暗，沿用雙面自發光材質。以實例錨點至最近道路節點的平面距離預選模型，25 m 內用 LOD0，25 至 60 m 用 LOD1，其餘 LOD2。茶行與茶株在 25 m 內用 LOD1，其餘 LOD2。場景物件採固定細節，Landscape 另做動態 LOD 測試。
- 錨點距路線 20 m 內的模型開啟複雜查詢碰撞。每個騎乘步驟檢查路面命中，以中心高 100 cm、半徑 35 cm、半高 90 cm 的膠囊向前掃 50 cm，阻擋則中止。雙向騎乘全程顯示場景。通行測試的固定俯視照與探針照隱藏場景，避免樹冠遮住路面影像判定。
- 地形年份為 2023。房屋、茶園與檳榔位置由 2025 影像推定，行道樹位置與樹種、號誌尺寸等見 manifest placements。
