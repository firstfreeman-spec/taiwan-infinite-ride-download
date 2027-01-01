# GIS 環境與樣本 A（MAP-003 至 MAP-007）

地圖管線的 Python 環境：來源讀取、基準檢查、座標轉換，以及合成樣本 A 的產生與驗證。實景切格工具已可用假資料執行。

## 安裝與測試
需要 Windows x64 與 [uv](https://docs.astral.sh/uv/) 0.14。uv 會自行下載 .python-version 指定的 Python，不需另外安裝 Python 或 GDAL。

```powershell
winget install --id astral-sh.uv -e --source winget
```

在本目錄執行：

```powershell
uv sync --locked
uv run --locked pytest
uv run --locked tir-gis doctor
```

--locked 會在 uv.lock 與 pyproject.toml 不一致時直接失敗。更新套件須執行 uv lock 並重跑測試，另開 PR。

**路徑要短。** clone 目錄過深時，載入 GDAL 或 PROJ 會出現「檔名或副檔名太長」。請移到較短的路徑，或把虛擬環境放到別處：

```powershell
$env:UV_PROJECT_ENVIRONMENT = 'C:\venv\tir-gis'
```

## 檢查 DTM 圖幅
從 [內政部 2025 年版 20 m DTM](https://data.gov.tw/dataset/176927) 下載分幅 ZIP，解壓到 world/raw/（已由 Git 忽略，原始圖資不提交）。

```powershell
uv run --locked tir-gis inspect ../raw/hualien
uv run --locked tir-gis inspect ../raw/hualien --sheets 96191014 96191015 96191024 96191025 --bounds 285940 2593940 287060 2596060
```

輸出 JSON，含基準、年份、重疊高差、檔頭點數與內部缺值。不合格時說明原因並以代碼 1 結束。

## 樣本 A
tw121_250_2650 與 tw121_251_2650 兩格，共邊 E=251000。地形與道路全由公式合成，**不代表當地實景**，manifest 標示 synthetic。成品在 world/tiles/，二進位檔走 Git LFS。

```powershell
uv run --locked tir-gis verify ../tiles/sample-a-0.1.0.json
uv run --locked tir-gis sample-a C:\tmp\sample-a
```

第一行只讀交付檔做離線驗證，輸出各項最大誤差與位置；第二行重新產生到另一個目錄並驗證。版本不可變，目錄已存在時拒絕覆寫。內容要改就升版本號。

| 檔案 | 內容 |
|---|---|
| sample-a-0.1.0.json | 候選清單，記錄兩份 manifest 的 SHA-256。尚未核准發布 |
| manifest.json | 版本、基準、鄰格、檔案大小、SHA-256 與授權 |
| terrain.tif | 1001² Float32，北向上，1 m |
| terrain_ring.tif | 1003²，四周多 1 m，供邊界法線使用 |
| roads.json | nodes：id、enh。edges：id、from、to、width_m、speed_mps |
| route.json、route_reverse.json | 正反向的有向邊順序，兩格內容相同 |
| axis_marker.glb、instances.json | 測向件與擺放位置 |
| probes.json | 四角、中心與跨界點的 enh 與預期 ue_cm |

- 有向邊由起點所在格持有，恰在 E=251000 的點屬東格。跨界節點在兩格的 ID 與座標相同。
- 測向件長度：東 3 m 紅、上 2 m 綠、北 5 m 藍。GLB 軸向為 +X 東、+Y 上、−Z 北。
- ue_cm 以各格西南角為原點：X＝100×北，Y＝100×東，Z＝100×高。這是待 UE 實測的約定。
- 地形以整數運算內插，全部高程取整到 1 mm。

## 樣本 A 0.2.0
地形、道路與路線和 0.1.0 完全相同，另加路面、地表分類與植栽。配置是虛構的，不代表舞鶴。

```powershell
uv run --locked tir-gis verify ../tiles/sample-a-0.2.0.json
uv run --locked tir-gis sample-a C:\tmp\sample-a --version 0.2.0
```

| 新增檔案 | 內容 |
|---|---|
| road.glb | 路面與標線，材質為 M_Road_Asphalt、M_Road_White、M_Road_Yellow。UV 單位為公尺 |
| landcover.tif | 1001² uint8，格點與 terrain.tif 相同。代碼名稱見 assets.json |
| assets.json | 每種素材的 LOD 檔名、碰撞與擺放方式 |
| *_lod0–2.glb | 取自 world/plants/0.1.0，內容相同 |

- `placement` 為 `ground` 的素材以錨點貼地。`tile` 的素材以格的西南角、高程 0 為原點。
- `instances.json` 只引用 LOD0，其餘 LOD 由 assets.json 查得。
- 路面比地形高 1.5 cm，頂點實測為 1.3–1.9 cm。兩側有封邊伸入地面。
- 黃虛線長 4 m、間隔 6 m、寬 10 cm，依設置規則第 181 條。白邊線寬 15 cm 未核對條文。
- 額外檢查：路面不得低於地形或高出 3 cm，跨格斷面頂點須相同，植栽貼地誤差 2 cm 內且離路緣 1.5 m 以上。`tile` 素材須恰好擺放一次。

## 樣本 A 0.3.0
在 0.2.0 之上加草叢、灌木、遠處樹林與護欄。地形、道路、路線、路面模型與原有園區都不變。配置仍是虛構的。

```powershell
uv run --locked tir-gis verify ../tiles/sample-a-0.3.0.json
uv run --locked tir-gis sample-a C:\tmp\sample-a --version 0.3.0
```

- `guardrail.glb` 為整格素材，沿道路彎曲與縱坡，材質 M_Guardrail_Steel。共三段，其中一段跨越 E=251000。
- 護欄立柱間距 2 m、鋼板頂高 75 cm、斷面外形都是**估計值**，沒有查到臺灣標準圖，不得當作實景依據。
- 護欄的 `collision` 為 `{"shape": "mesh"}`，建議以模型本身作碰撞。
- landcover.tif 新增代碼 6「樹林」，離路 62–150 m，只取代原本的草地。
- 草木取自 world/landscape/0.1.0。兩格合計約 2.3 萬株，是 0.2.0 的近四倍，建議用實例化繪製。UE5 效能未測。
- 額外檢查：護欄離中線至少為半路寬加 0.5 m，頂高 0.6–0.9 m，跨格斷面頂點須相同。

## 離線驗收（MAP-007）
`verify` 任何一項不合格就拒收整組，印出原因並以代碼 1 結束。

| 項目 | 門檻 | 算法 |
|---|---|---|
| 共用邊高差、法線差 | 2 cm、0.1° | 雙向各 1001 點全部比對，法線取自外圈 |
| 路面與地形 | 2 cm | 中線與兩側路緣，含節點之間 |
| 切線差 | 1° | 正反向每個節點，含縱坡 |
| 跨界 | 必須有共用節點 | 有向邊不得直接跨過格線 |
| 探針 | 2 cm | 比對軸向約定與該處地形高程，可抓出轉置 |

路面比對會計算道路穿過 1 m 格線與兩種對角線的每個位置。兩點之間都是直線，因此得到的是真正最大值，不是取樣結果。地形採 1 mm 高程，未含 UE 量化、LOD 與碰撞，這些由 CORE-006 驗證。

## 實景切格
`tir-gis tile` 讀內政部 20 m DTM 與國土測繪中心道路中線 ZIP，產生相鄰的 1 km 區塊。第一組實景區塊為舞鶴 0.1.0，見下方。

```powershell
uv run --locked tir-gis tile recipe.json --dtm ../raw/hualien --road ../raw/roads.zip C:\tmp\out
```

先在暫存資料夾產生並通過 `verify`，全部合格才移到輸出目錄。失敗時不留檔案，已有同版本時拒絕覆寫。

設定檔欄位必須完全相符，多一個或少一個都拒收：

| 欄位 | 內容 |
|---|---|
| release、version、tiles | 路線代號、SemVer、相鄰的格號 |
| source_year | DTM 原始資料年份，圖幅檔頭不同年即拒收。例外須列在 dtm.other_years |
| buffer_m | 套件外緣多讀的範圍，20 的倍數。建議 200，讓縱坡與日後的鄰格一致 |
| unverified | 未核對路段：from_m、to_m、reason |
| dtm | title、url、license、attribution、sheets、sha256（逐一列出 .hdr 與 .grd） |
| dtm.other_years（可省略） | 年份不同仍要採用的圖幅：sheet、date、reason。檔頭日期須與 date 相同，並列入 manifest 的 derivation.dtm_other_years |
| road | title、url、license、attribution、sha256、number、heading |
| road 的線形設定 | width_m、speed_mps、spacing_m、smooth_half_window_m、max_offset_m、profile_half_window_m |

處理順序：
1. 核對來源 SHA-256、基準、年份與缺值。
2. 依道路編號取出路段，5 cm 內的端點接合成一條線。沒有 network 時，橋隧、國道、分岔、雙中線與中斷都拒收。
3. 兩次移動平均平滑平面線形。偏離原中線超過 max_offset_m 即拒收。
4. 整個聯集一起內插成 1 m、計算縱坡並修整路基，最後才切格。
5. 在每條 1 km 格線插入共用節點。

- 節點間切線差上限為 1°。彎道半徑小於約 115 m 時，spacing_m 要由 2 改為 1。
- 路線兩端內縮到路肩仍在套件內。里程零點在道路進入套件的格線，不是官方里程。
- manifest 另列 synthetic（false）、來源、推定欄位、未核對路段，以及平滑偏移、填挖與坡度的最大值和位置。`verify` 會拒收缺少這些說明的實景套件。
- 有橋梁、分隔車道或岔路時，設定檔加上 network 欄位，見下節。沒有 network 時處理方式與結果都不變。

### 道路網：橋梁、分隔車道與岔路
設定檔加上 `network` 後，改由起訖點找出每條路線的兩個方向。第一組實景為下方的北上第一批。

```json
"network": {
  "snap_m": 40, "bridge_anchor_m": 30, "deck_thickness_m": 1.5,
  "routes": [
    {"id": "main", "from": [286150, 2594860], "to": [286600, 2596160], "via": []}
  ]
}
```

| 欄位 | 內容 |
|---|---|
| routes | 第一條為主線，heading 須與它相符。from、to 填在處理範圍外緣的道路端點附近，via 為依序經過的點 |
| snap_m | 上述各點找道路的最大距離 |
| bridge_anchor_m | 橋梁兩端外推多遠才取地面高，其間改為直線，避免橋面跟著河谷下凹 |
| deck_thickness_m | 橋面厚度，為推定值 |
| joins（可省略） | 要接合的既有區塊：tile、version、sha256（manifest.json 的摘要），並以 `--tiles` 指定目錄 |
| spans（可省略） | 來源漏標的橋段：name、from、to、reason。會列入 manifest 的 added_bridge_spans |
| ease（可省略） | 局部加強平滑，修掉來源中線的折角：at、radius_m、half_m |

- **分隔車道：**北上與南下是兩組節點，反向路線不是正向的反轉。單線段兩方向共用節點。對向車道不在左側即拒收。
- **岔路：**分岔前共用節點與有向邊。每多一條路線，各格多 `route_<id>.json` 與 `route_<id>_reverse.json`。沒有納入的岔路列在 manifest 的 derivation.left_out。
- **橋梁：**橋上的有向邊多一個 `bridge` 欄位，內容為橋名。橋面為 `bridge.glb`，以整格素材擺放，碰撞為模型本身，頂面與節點同高，側牆高 1 m。橋下地形保留河谷。
- 高程一次解出。並排路面重疊處等高，縱坡平順。
- 跨界點在橋上時，探針多一個 `node` 欄位，高程對應橋面而不是地形。
- `verify` 另查：地形不得穿出橋面、橋面模型與節點高差 2 cm 內並蓋滿路寬。橋上路段不與地形比對。

- **接上既有區塊：**既有區塊一個位元組都不改。共用邊與外圈高程原樣沿用，新區塊往內 20 m 漸變，因此高差與法線差為零。結果列在 manifest 的 adjoins，neighbors 仍為空，等既有區塊出新版再互列。

限制：
- 接縫落在橋上時拒收。
- 隧道一律拒收。
- 直角路口會超過 1° 切線差上限而被拒收，只支援緩和分岔。
- 一次只讀一個道路編號，市區舊路須另找來源。
- 橋面沒有橋墩、橋台與伸縮縫，厚度與側牆是推定值，不是現場尺寸。
- `tir-gis scene` 尚不支援道路網，會直接拒收。
- 急彎要把 spacing_m 降到 0.5。半徑 45 m 的假資料已通過。

### 樣本 B：舞鶴 0.1.0
花蓮縣瑞穗鄉舞鶴，台 9 線，2023 年拓寬前地形。tw121_286_2594 與 tw121_286_2595 兩格，共用邊 N=2595000，路線 2.14 km。清單在 `../tiles/wuhe-0.1.0.json`，仍為候選，尚未核准發布。

驗證：

```powershell
uv run --locked tir-gis verify ../tiles/wuhe-0.1.0.json
```

重建須先把來源圖資放到 world/raw/。設定檔會核對 SHA-256，結果應與交付檔逐位元組相同：

```powershell
uv run --locked tir-gis tile recipes/wuhe.json --dtm ../raw/hualien --road ../raw/roads.zip C:\tmp\wuhe
```

- 只有地形和道路。植物、行道樹、房屋、紅綠燈、標誌與箱涵都沒有擺放，instances.json 為空。
- 未查證項目列在 manifest 的 unverified，推定欄位列在 estimated。
- 地形由 20 m 網格內插，看不到小於 20 m 的田埂、邊坡和水溝。崖坡會比現場平滑。
- 說明欄署名：內政部 2025「2025 年版全臺灣 20 公尺網格數值地形模型 DTM 資料」；內政部國土測繪中心 2026「國道及省道（含快速公路以上等級）道路中線」。

- buffer_m 為 140，不是建議的 200。台 9 線在南側繞大彎，160 m 以上會折回範圍內，讀成兩截而被拒收。日後往南擴充時，須先改進道路讀取並重算兩格。
- spacing_m 為 1。最急彎平滑後半徑約 89 m，用 2 m 會超過 1° 切線差上限。
- width_m 7 與 speed_mps 11.111（時速 40）是推定值，不是測量或速限資料。

### 舞鶴 0.2.0：場景擺放
以 0.1.0 為基礎，擺上房屋、茶園、檳榔、行道樹與花 61 路口號誌。地形、道路、路線與探針檔逐位元組沿用 0.1.0，0.1.0 保留作回退版本。

```powershell
uv run --locked tir-gis verify ../tiles/wuhe-0.2.0.json
uv run --locked tir-gis scene recipes/wuhe_scene.json --tiles ../tiles C:\tmp\wuhe-scene
```

重建只需要 0.1.0 與 world/ 內的素材，不需要原始圖資，結果應與交付檔逐位元組相同。

| 種類 | 數量 | 依據 |
|---|---|---|
| 房屋 | 63 棟 | 2025 年正射影像的屋頂位置。類型、樓層與朝向為推定，坡地上最多移動 8 m |
| 茶園 | 茶行 13,538 段、端點 902 叢 | 2025 年正射影像的條狀紋理。作物種類、行向與行距為推定 |
| 檳榔 | 4,330 株 | 2025 年正射影像的樹冠紋理。作物種類與株距為推定 |
| 行道樹 | 289 株 | 位置由程式沿路排列，樹種暫定大葉桃花心木、未確認 |
| 號誌 | 4 組 | 街景與正射影像量測，誤差約 1–2 m，見 world/signals/README.md |

- instances.json 每筆多一個 group。manifest 的 placements 逐群組列出依據、不確定項目、數量與範圍。
- assets.json 列出 LOD 與碰撞。房屋另有 footprint_m、extent_en（含陽台與屋簷）與 sink_m（基礎埋入深度）。
- `verify` 對房屋另檢查重疊、懸空、埋入與離路距離。測試以 LOD0 頂點檢查車道上方 4.6 m 內沒有物件。
- 離路 150 m 以外的園區只有地表分類，沒有植株。tea-05 與 tea-09 因此沒有實例。
- 有 10 棟判讀到的房屋因坡度或空間不足沒有擺放。圓頂建築、校舍、溫室與大型廠房沒有對應素材，也沒有擺放。
- 影像為 2025 年，已在拓寬施工，與 2023 年不一定相同。影像只供目視判讀，沒有收錄。
- 說明欄另加署名：內政部國土測繪中心「國土測繪圖資服務雲 正射影像」。
- 遠山（world/backdrop 0.1.0）可直接沿用，因為地形檔沒有改變。

### 北上第一批 0.1.0
舞鶴北側 tw121_286_2596 與 tw121_286_2597 兩格，台 9 線 2.86 km，含大彎、分隔道路、紅葉溪橋與舞鶴陸橋。清單在 `../tiles/north-01-0.1.0.json`，為候選，尚未核准發布。只有地形、道路與橋面，instances.json 只有橋。

```powershell
uv run --locked tir-gis verify ../tiles/north-01-0.1.0.json
uv run --locked tir-gis tile recipes/north_01.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\north
```

- 南界接上舞鶴 0.2.0，高差與法線差為零。舞鶴的路線端點內縮，兩邊道路節點差 6.6 m，已由下方的 wuhe-north 補上。
- 舞鶴陸橋南段約 115 m 為補標。2025 年航照可見鐵路由下方穿過，來源中線卻沒有標為橋。
- 橋面高程由兩端路面連成，沒有橋墩，也沒有鐵路。
- spacing_m 為 0.4，最急彎出口另以 ease 緩和，偏離來源中線最多 3.9 m。
- 未核對項目列在 manifest 的 unverified。

### 舞鶴到紅葉溪北側：wuhe-north 0.1.0
把舞鶴 0.2.0 與北上第一批 0.1.0 接成一組，四格連續 5.01 km，雙向連通。清單在 `../tiles/wuhe-north-0.1.0.json`，為候選，尚未核准發布。

```powershell
uv run --locked tir-gis verify ../tiles/wuhe-north-0.1.0.json
uv run --locked tir-gis link recipes/wuhe_north.json --tiles ../tiles C:\tmp\link
```

- 舞鶴兩格為 0.3.0，北側兩格為 0.2.0。鄰格要互列版本，因此四格都出新版。舊版保留作回退。
- 只補 6.6 m 道路、路面模型與地表分類。地形、房屋、植栽與號誌逐位元組沿用，見 manifest 的 base.unchanged。
- 重建只需要舊版區塊，不需要原始圖資，結果應與交付檔逐位元組相同。
- 補上的路段速度沿用舞鶴的 11.111 m/s。各格 unverified 的里程仍以原本那一組的起點計算。
- 北側兩格沒有路面模型、地表分類與景物，舞鶴的標線會在 N=2596000 停止。
- `verify` 允許已擺場景與未擺場景的區塊同組，後者須以 assets.json 明確標示。完全沒有 assets.json 的區塊仍會拒收。
- `tir-gis link` 一次接兩組，不支援岔路與橋上接合，缺口最多 20 m。雙向共用節點時補一條，分隔道路則兩個方向各補一條。已有路面模型的分隔道路尚不支援。

### 北上第二批 0.1.0
往瑞穗的 tw121_287_2597、tw121_287_2598 與 tw121_287_2599 三格，台 9 線分隔道路，正向 2.31 km，沒有橋梁。清單在 `../tiles/north-02-0.1.0.json`，為候選，尚未核准發布。只有地形與道路，instances.json 為空。

```powershell
uv run --locked tir-gis verify ../tiles/north-02-0.1.0.json
uv run --locked tir-gis tile recipes/north_02.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\north2
```

- 西界接上 tw121_286_2597 0.2.0，高差與法線差為零。兩個方向的道路節點各差約 10.7 m，方向與坡度一致，已由下方的 wuhe-ruisui 補上。
- 沒有製作路口、迴轉道與匝道。四處同編號的岔路列在 manifest 的 derivation.left_out。

### 舞鶴到瑞穗西側：wuhe-ruisui 0.1.0
把 wuhe-north 0.1.0 與北上第二批 0.1.0 接成一組，七格連續 7.34 km，雙向連通。清單在 `../tiles/wuhe-ruisui-0.1.0.json`，為候選，尚未核准發布。

```powershell
uv run --locked tir-gis verify ../tiles/wuhe-ruisui-0.1.0.json
uv run --locked tir-gis link recipes/wuhe_ruisui.json --tiles ../tiles C:\tmp\link7
```

- 前四格為 0.4.0，後三格為 0.2.0。舊版保留作回退。
- 只補兩個方向各約 10.7 m 的道路，地形與擺放逐位元組沿用。後三格另加空的 assets.json，標示尚未擺放場景。
- 重建只需要舊版區塊，結果應與交付檔逐位元組相同。

### 北上第三批 0.1.0
往瑞穗北側的 tw121_287_2600、tw121_288_2600 與 tw121_288_2601 三格，台 9 線分隔道路，正向 2.15 km，含虎頭溪橋與一座未命名橋。清單在 `../tiles/north-03-0.1.0.json`，為候選，尚未核准發布。只有地形、道路與橋面，沒有擺放物件。

```powershell
uv run --locked tir-gis verify ../tiles/north-03-0.1.0.json
uv run --locked tir-gis tile recipes/north_03.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\north3
```

- 南界接上 tw121_287_2599 0.2.0，高差與法線差為零。兩個方向的道路節點各差約 6.0 m 與 5.3 m，方向與坡度一致，已由下方的 wuhe-ruisui-north 補上。
- 約 1,430 m 的路口處，來源中線有折角，以 `network.ease` 修順，最多偏離原中線 3.0 m。
- 約 1,365–1,400 m 有鐵路由道路上方跨過，鐵路橋沒有製作。
- 前 1,700 m 的來源雙中線更新於 2022 年 11 月以前，可支持 2023 年已分隔。其餘為 2024 年更新，未核對。
- 沒有製作路口、迴轉道與匝道。四處同編號的岔路列在 manifest 的 derivation.left_out。

### 舞鶴到瑞穗北側：wuhe-ruisui-north 0.1.0
把 wuhe-ruisui 0.1.0 與北上第三批 0.1.0 接成一組，十格連續 9.49 km，雙向連通。清單在 `../tiles/wuhe-ruisui-north-0.1.0.json`，為候選，尚未核准發布。

```powershell
uv run --locked tir-gis verify ../tiles/wuhe-ruisui-north-0.1.0.json
uv run --locked tir-gis link recipes/wuhe_ruisui_north.json --tiles ../tiles C:\tmp\link10
```

- 前七格為 0.5.0，後三格為 0.2.0。舊版保留作回退。
- 只補正向 6.0 m 與反向 5.3 m 的道路，地形、橋面與擺放逐位元組沿用。

### 北上第四批 0.1.0
往北的 tw121_288_2602、tw121_288_2603 與 tw121_288_2604 三格，台 9 線分隔道路，正向 3.03 km，含瑞興橋。清單在 `../tiles/north-04-0.1.0.json`，為候選，尚未核准發布。只有地形、道路與橋面，沒有擺放物件。

```powershell
uv run --locked tir-gis verify ../tiles/north-04-0.1.0.json
uv run --locked tir-gis tile recipes/north_04.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\north4
```

- **地形年份不同：**四幅 DTM 為 2022 年 7 月版本，已下載的資料沒有 2023 年版。與相鄰圖幅的重疊點高差在容差內，但 2022 至 2023 年間是否有變化未核對。
- 南界接上 tw121_288_2601 0.2.0，高差與法線差為零。兩個方向的道路節點各差約 5.2 m，尚未補上，不能連續行駛。
- 來源雙中線皆為 2024 年更新，2023 年是否已分隔未核對。
- 瑞興橋的橋長與橋面高程為推定。約 930–970 m 有東側大橋相接，路口與該橋沒有製作。

### 2023 年修正版：wuhe 0.7.0、north-01 0.7.0 與 wuhe-ruibei 0.2.0
修正兩處與 2023 年不符的地方，再把五組一次接成十三格，雙向連通約 12.5 km。三份清單都是候選，尚未核准發布，也沒有在 UE5 測試。

```powershell
uv run --locked tir-gis verify ../tiles/wuhe-ruibei-0.2.0.json
uv run --locked tir-gis scene recipes/wuhe_scene_2023.json --tiles ../tiles C:\tmp\scene
uv run --locked tir-gis tile recipes/north_01_2023.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\north
uv run --locked tir-gis link recipes/wuhe_ruibei_2023.json --tiles ../tiles C:\tmp\link
```

- **紅葉溪橋以南：**約 460 m 改為未分隔的舊路。公路局的拓寬工程由橋南端往南，2024 年 5 月才開工，並沿既有道路往兩側拓建，因此取兩側車道的正中間。橋前約 80 m 漸漸分成兩條，接上原有的兩座橋面。
- 舊路的寬度沿用 7 m，車道數與漸變段位置都是推定，沒有查到官方數字。橋梁本身在 2023 年是否已是兩座也未核對。
- **舞鶴行道樹：**位置、方向與樹種不變，只調整大小。改後高 6 至 11 m，八成以上在 8 至 11 m。依據為公路局路樹清冊，高度沒有推算回 2023 年。
- 橋台邊緣的少數地形格點因節點重新取樣而改變，位置差在 0.3 m 內。其餘十一格的地形、橋面與擺放逐位元組沿用。
- 全部十三格為 0.8.0，舊版保留作回退。

設定檔新增的欄位：

| 欄位 | 說明 |
|---|---|
| network.level_decks（可省略） | 橋名清單。列出的橋，兩向並行橋面等高 |
| network.keep_lanes（可省略） | 橋頭附近橋面與鄰側陸上車道等高，橋下整地不挖到鄰側路面。用於兩向橋頭錯開之處 |
| network.sloped_ends（可省略） | 橋頭地面順著橋面坡度延伸 3 m，用於陡坡彎道上的橋頭 |
| network.roadless_tiles（可省略） | 道路離格線不到 5 m 時，納入旁邊只有地形的一格 |
| network.two_way（可省略） | 只有單向數化、實際雙向的短接道起點，每段最長 30 m |
| network.surface_tunnels（可省略） | 當成平面道路的明隧道名稱 |
| network.skip_tunnels（可省略） | 路線不經過、直接略去的隧道名稱 |
| network.skip_bridges（可省略） | 路線不經過、直接略去的橋梁名稱 |
| network.connectors（可省略） | 可借用平面連接道的國道編號，例如路口內標成「國5」的短段。主線與匝道仍不採用 |
| network.links（可省略） | 路口內來源漏畫的短接道：from、to、reason。兩端須接在既有端點上，最長 40 m |
| network.two_way_areas（可省略） | 範圍 [E0, N0, E1, N1] 內的單線舊路視為雙向，邊長至多 2 km |
| network.reverse_ends（可省略） | 反向路線自己的起、訖。快慢車道並列時，用來指定走哪一條 |
| network.tunnels（可省略） | true 時隧道照做，見下方「隧道」 |
| network.firm_lanes（可省略） | 並排路面的等高條件加強十倍 |
| network.exact_merge（可省略） | 兩向併成同一條線的門檻由 2 mm 改為 0.3 mm |
| network.fine_nodes（可省略） | 節點座標取到 0.01 mm。間距 0.2 m 以下時，取到公釐的捨入本身就會折出約 0.4 度 |
| network.min_radius_m（可省略） | 只在半徑小於此值的急彎處修圓，其餘路段不變 |
| road.number 的「+」 | 「台9+台9戊」表示兩個編號一起取出 |
| dtm.sea_edge_m（可省略） | 海面沒有資料時設為 0 m。缺值旁的地面高於此值就拒收，至多 300（清水斷崖一帶） |
| dtm.other_datums（可省略） | 逐幅寫明平面基準不同的圖幅與理由 |
| dtm.filled_cells（可省略） | 逐點寫明要補成周圍平均的單格缺值 |
| network.undivided（可省略） | 把一段分隔車道改回一條：from、to、taper_m、reason。範圍與漸變段都不可碰到橋 |
| network.joins 的 terrain_only（可省略） | 只對齊既有區塊的地形，道路不延伸到格線，缺口由 link 補上 |
| 場景配置的 extends、trees.mix（可省略） | 以另一份配置為底，並指定行道樹的素材、比例與縮放範圍 |
| ring 的 parts | 依順時針排列。ahead 為順時針方向的路線檔，new_version 為清單新版號，tile_version 為區塊新版號 |
| link 的 parts | 可列兩組以上，依行車方向排列 |

### 往南第一批 0.1.0
舞鶴往三民的 tw121_286_2593、tw121_285_2593 與 tw121_286_2592 三格，台 9 線未分隔舊路 3.01 km，由台地下降約 112 m。清單在 `../tiles/south-01-0.1.0.json`，為候選，尚未核准發布。只有地形與道路，沒有擺放物件。

```powershell
uv run --locked tir-gis verify ../tiles/south-01-0.1.0.json
uv run --locked tir-gis tile recipes/south_01.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\south
```

- 四幅 DTM 原始資料日期都是 2023 年 10 月 2 日，與基準年相同。
- 行車方向為往北。道路在 E286000 附近進出三次，因此第三次跨界是同一條路繞回來，不是岔路。
- 北界接上 tw121_286_2594 0.8.0，高差與法線差為零。道路節點相隔約 10.7 m，尚未補上，不能連續行駛。
- 最急彎半徑約 40 m，最陡約 8.3%。
- 路寬沿用 7 m，實際斷面待 QA-043。

### 往南第二批 0.1.0
往三民的 tw121_285_2592、tw121_285_2591 與 tw121_285_2590 三格，台 9 線約 2.5 km，含三笠橋、三民橋與三福橋。清單在 `../tiles/south-02-0.1.0.json`，為候選，尚未核准發布。只有地形、道路與橋面，沒有擺放物件。

```powershell
uv run --locked tir-gis verify ../tiles/south-02-0.1.0.json
uv run --locked tir-gis tile recipes/south_02.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\south2
```

- 年份採可取得的最新資料。兩幅 DTM 都是 2023 年 10 月 2 日，道路中線最新更新到 2025 年 7 月。`source_year` 是地形年份。
- 三民聚落以南為分隔車道，兩向各自一條路線。聚落段仍在拓寬施工，最新中線為單一道路。
- 地形接上往南第一批，高差與法線差為零。道路節點相隔約 12.4 m，尚未補上，不能連續行駛。
- 南端由 tw121_285_2590 的西界離開，下一格為 tw121_284_2590。
- 最急彎半徑約 70 m，在往南車道離開單一道路處。往北最急約 100 m。最陡約 3.8%。

### 往南第三批 0.1.0
三民往三軒的 tw121_284_2590、tw121_284_2589、tw121_284_2588 與 tw121_284_2587 四格，台 9 線分隔車道約 2.8 km，含三軒橋與太平溪橋。清單在 `../tiles/south-03-0.1.0.json`，為候選，尚未核准發布。只有地形、道路與橋面，沒有擺放物件。

```powershell
uv run --locked tir-gis verify ../tiles/south-03-0.1.0.json
uv run --locked tir-gis tile recipes/south_03.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\south3
```

- 太平溪橋跨過 N2588000 格線，因此多納入第四格，讓整座橋在同一批內。模型橋長約 406 m，公路局資料為 405 m。兩向橋面以 `level_decks` 設為等高。
- 四幅 DTM 為 2023 年 7 月 14 日與 10 月 2 日，道路中線最新更新到 2025 年 7 月。
- 地形接上往南第二批，高差與法線差為零。兩向道路各相隔約 28.6 m，尚未補上，不能連續行駛。
- 南端由 tw121_284_2587 的西界離開，下一格為 tw121_283_2587。
- 最急彎半徑約 370 m，最陡約 4%。

### 往南第四批 0.1.0
三軒往大禹的 tw121_283_2587、tw121_283_2586、tw121_283_2585 與 tw121_283_2584 四格，台 9 線分隔車道約 3.7 km，含大禹橋。清單在 `../tiles/south-04-0.1.0.json`，為候選，尚未核准發布。只有地形、道路與橋面，沒有擺放物件。

```powershell
uv run --locked tir-gis verify ../tiles/south-04-0.1.0.json
uv run --locked tir-gis tile recipes/south_04.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\south4
```

- 四幅 DTM 為 2023 年 7 月 14 日與 10 月 2 日，道路中線最新更新到 2025 年 5 月。
- 中段約 1.9 km 的兩側另有慢車道。本版用 `via` 指定走內側主線，慢車道列在 `left_out`。
- `snap_m` 為 17.6。調大會吸到外側慢車道，調小會讓兩向端點重疊。
- `buffer_m` 為 80，避免接合範圍碰到太平溪橋。
- 地形接上往南第三批，高差與法線差為零。兩向道路各相隔約 28 m，尚未補上，不能連續行駛。
- 南端在 N2584000，下一批會遇到跨過 N2583000 的玉興橋。
- 最急彎半徑約 150 m，最陡約 3%。

### 往南第五批 0.1.0
大禹往玉里的 tw121_283_2583、tw121_283_2582、tw121_282_2582 與 tw121_282_2581 四格，台 9 線分隔車道約 3.1 km，含玉興橋，之後沿興國路到玉里市區邊緣。清單在 `../tiles/south-05-0.1.0.json`，為候選，尚未核准發布。只有地形、道路與橋面，沒有擺放物件。

```powershell
uv run --locked tir-gis verify ../tiles/south-05-0.1.0.json
uv run --locked tir-gis tile recipes/south_05.json --dtm ../raw/hualien --road ../raw/roads.zip --tiles ../tiles C:\tmp\south5
```

- 四幅 DTM 為 2023 年 7 月 14 日與 10 月 2 日，與 2026 年版內容相同。道路中線最新更新到 2024 年 12 月。
- 玉興橋跨過 N2583000 格線，整座都在這一批。模型橋長 169.6 m，公路局資料為 170 m。兩向橋面以 `level_decks` 設為等高。
- 地形接上往南第四批，高差與法線差為零。兩向道路各相隔約 11 m，尚未補上，不能連續行駛。
- 南端在 N2581000，下一批會遇到玉里大橋。
- 最急彎半徑約 168 m，最陡約 4%。

### 花蓮、臺東連續切格：south-06 至 south-44、north-05 至 north-28
由玉里往南經臺東、舊南迴公路（台 9 戊）到壽卡附近，以及由瑞穗往北到崇德隧道前。共 301 格、約 239 km，全部為候選，尚未核准發布。

- 往南 39 批、189 格、155 km。往北 24 批、112 格、85 km。
- 區塊檔約 1.6 GB，**未放進儲存庫**。儲存庫只有設定檔與 `../tiles/` 內含摘要的清單。以設定檔產生的檔案須與清單摘要相同。
- 往南的 `--dtm` 為花蓮縣與臺東縣 2025 年版圖幅放在同一資料夾，兩縣共用的 45 幅內容相同。往北為花蓮縣 2026 年版。
- 必須依批號順序產生，因為每一批都接合前一批。
- 批與批的道路各相隔約 10 m 以上，尚未補上，不能連續行駛。
- 玉里大橋依中線資料做成兩座橋。實際的北上新橋尚未通車。
- 大溪明隧道以平面道路處理，沒有棚架。
- south-34 的 (246392, 2491220) 附近有約 60 m 坡度達 14%，south-42 的 (236401, 2464524) 附近有約 140 m 達 12%，可能是地形資料誤差，待核對。

### 環島其餘路段：loop01-01 至 loop18-05
壽卡附近經楓港、西部、臺北、宜蘭到崇德，共 167 批、788 格、648 km，全部為候選，尚未核准發布。接上花蓮、臺東兩段後，路線經過的格子已繞完一圈（共 1,120 格、約 915 km）。

- 路線：台 9 → 楓港 → 台 1 → 臺北忠孝與中山路口 → 台 9（北宜）→ 蘇澳 → 台 9 與台 9 丁 → 崇德。分 18 段，loop03-07 為第 3 段第 7 批，各段首尾相接。
- `--dtm` 為 2026 年版各縣市圖幅放在同一資料夾。跨縣市重複的圖幅內容相同。各幅原始資料日期由 2017 至 2025 年，逐幅列在設定檔。
- 區塊檔約 5 GB，**未放進儲存庫**。同一段內須依批號產生。段與段之間也有接合，請依各設定檔的 joins 先產生被接合的區塊。
- 批與批的道路在 0.1.0 仍各有約 10 m 以上的缺口，0.2.0 起已接上，見「環島接成一圈」。
- 做成隧道的有通霄、新澳、中仁、仁水、大清水、錦文、匯德、崇德八座。沒有名稱的明隧道與地下道以平面道路處理。
- 楓港東側的沙布鐵橋在 0.1.0 沒有做，0.3.0 起兩向都走橋上，見「兩處修正」。
- 楓港路口補了一段 15 m 的南下左轉短接道，中線資料沒有畫出。
- 急彎修圓後，路口轉角最多偏離原中線約 13 m。
- loop17-02 的 (329573, 2706240) 在 0.1.0 有約 95 m 坡度達 21%，0.3.0 起已修正，見「兩處修正」。另有 38 處坡度 10% 至 14%，多在北宜、舊蘇花與壽卡下坡。

### 環島接成一圈：ring
```powershell
uv run --locked tir-gis ring recipes/ring.json --tiles ../tiles --workers 4 C:\tmp\ring
```
把 236 批的道路接成一圈，共 1,120 格，兩個方向各約 918 km。全部為候選，尚未核准發布。

- **每批仍是獨立的一組**，可以單獨載入與驗證。各批把自己的道路延伸到格線，相鄰兩批在格線上用同一個節點（ID 與座標都相同）相接。沒有併成一組，因為每格都要帶整條路線，檔案會過大。
- 索引為 `ring-0.2.0.json`（0.1.0 為兩處修正前的舊索引，保留不動），依順時針列出各批。每批的 `clockwise` 與 `counterclockwise` 記路線檔、起點與終點節點、長度。某批的 `to` 就是下一批的 `from`，最後一批接回第一批。逆時針時由後往前讀。
- 各批的 route.json 不一定是順時針，**請依索引的 `file` 選路線檔**。
- 補的道路為兩端方向與坡度相符的三次曲線，每個接頭 5 至 42 m。地形沿用舊版，路面與地形的高差在 0.02 m 內。接點轉角不超過 1°。
- 多數批次的新版為 0.2.0。wuhe-ruibei 為 0.3.0，區塊 0.9.0。loop01-02、loop01-04、loop17-01、loop17-03 為 0.3.0，loop01-03 與 loop17-02 為 0.4.0。舊版保留不動，**實際版本請以索引為準**。
- 設定檔的 `previous`（可省略）指定舊索引。接頭節點沒有改變的批次直接沿用，不重做。ring 0.2.0 只重做 6 批，產生前須先有 0.1.0 的索引與區塊。
- 區塊檔**未放進儲存庫**，請由舊版區塊產生。未改動的檔案用硬連結，請勿直接修改區塊檔，否則舊版會一起改變。
- 格線上的點依規則屬於東側或北側的格。該格屬於鄰批時，由此出發的邊改由邊中點所在的格持有。同一批內仍依起點。
- 里程說明沿用各批原版，由各批起點起算，沒有換成全線里程。

### 兩處修正：沙布鐵橋與大南澳陸橋
設定檔為 `recipes/fix_loop01_03.json` 與 `recipes/fix_loop17_02.json`，版本 0.3.0，參數與原批相同，地形與中線來源不變。產生後再以 ring 接合成 0.4.0。

- **沙布鐵橋**（loop01-03）：橋長約 1.0 km，兩向都走橋上，不再繞舊路。中線只有一條，以路寬 7 m 的雙向道路製作，實際的 4 車道配置沒有做。
- 沙布鐵橋東端往東的車道有一段約 47 m 的「未命名橋」是補標的：它與引道橋在 10 m 內分岔，須等兩路分開後才落地。長度為估計。
- **大南澳陸橋**（loop17-02）：往西延長約 600 m，原本標為平面道路的路段改為橋面，最大坡度由 21.5% 降到 6.1%。**橋的西端位置是推定**，依據為台 9 丁線由下方穿過且沒有共用節點，以及地形西側為路堤、東側為平地。沒有取得竣工圖。
- 橋墩沒有製作，橋寬、厚度、護欄與橋面高程為估計。

### 隧道
`network.tunnels` 為 true 時：

- 洞內路面在兩洞口外 30 m 之間取直線再平順，不跟著山坡起伏。路段以 `tunnel` 記隧道名，不再有 `bridge`。
- 每格輸出 `tunnel.glb`：淨寬為路寬加 1 m、淨高 5 m 的矩形洞壁。斷面為估計值，沒有燈具、避車彎與洞門裝飾。
- 洞口覆土不足處，斷面內的地形壓到路面下。地形由路面下跳到頂板上的那一排方格列在 `terrain_holes.json`（cell_m 為 1，cells 為本格西南角起算的 [東, 北]）。**執行期必須把這些地形方格挖空（顯示與碰撞都要），否則洞裡會有一道牆。**
- 驗證會檢查洞內路寬與淨高範圍沒有未列入的地形，並核對路面與洞壁底面等高。
- 已知外觀問題：由上方俯看，頂板與山坡交界有約 1 m 的鋸齒縫，路上看不到。
- `surface_tunnels` 寫「未命名」可把沒有名稱的明隧道與地下道當成平面道路。

## 規則
- 高程基準必須是 TWVD2001，平面基準必須是 TWD97[2010] 或 TWD97[2020]，其他一律拒收。
- 兩種 TWD97 混用時，build_mosaic 預設拒收。只有 inspect 為了統計而允許。
- 點數以實際內容為準。內政部檔頭點數有已知錯誤，只列入報告。
- 缺值不填補。範圍內有缺值或超出涵蓋即拒收。
- PROJ 連網功能關閉。WGS84 與 TWD97 視為等同，是近似值；來源為 TWD97 經緯度時請用 EPSG:3824。

測試圖幅由測試程式合成，不含內政部資料。
