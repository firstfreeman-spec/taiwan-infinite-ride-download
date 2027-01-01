# 引擎植物工具用的枝端葉簇

給 UE 的 Procedural Vegetation Editor 當葉片用。枝幹由引擎的工具長，葉簇由這裡提供。

- `leaves.py`：從真葉照片去背、轉正、去掉光影，做成 2×2 的葉片貼圖與法線貼圖。
- `shoots.py`：血桐、構樹、銀合歡各四種葉簇（`a` 到 `d`）。血桐與構樹的 `c` 帶一片黃葉，銀合歡的 `c` 帶一束褐色熟莢，血桐與構樹的 `c` 要少用。
- `crown_art.py`：林投、刺葵的葉片貼圖（照著照片畫，不是照片本身）、兩種樹幹的貼圖，林投果取自照片。
- 林投、刺葵的 `a` 到 `d` 是一整頂葉叢，`a`、`b` 平常用，`c` 帶果實要少用，`d` 是小株。林投每個枝頂放一叢，刺葵一棵只有一頂。
- 名稱有 `_light` 的是面數較少的同一簇，葉片位置和大小相同，遊戲用這一級。
- `far.py`：遠處用的 `a_far`、`b_far`，每簇 6 個三角形，材質 `M_<種類>Far` 用 `<種類>_far.png`（單一貼圖，透明度裁切 0.4、雙面）。
- 原點在枝條接點，枝條朝上。GLB 不內嵌貼圖，材質在引擎裡建。
- 樹皮貼圖取自 `world/thicket/build.py`。

葉片大小、葉柄長與下垂角度依照片與植物誌估計，不是現場量測。

## 照片來源（CC BY 4.0，已裁切、轉正並調整顏色）

| 檔名 | 作者 | 來源 |
| --- | --- | --- |
| `yuan.jpg` | Tzu-Neng Yuan | https://www.inaturalist.org/observations/173535696 |
| `barbet.jpg` | 五色鳥 | https://www.inaturalist.org/observations/105415186 |
| `lawrey.jpg` | elawrey | https://www.inaturalist.org/observations/59021261 |
| `barbet2.jpg` | 五色鳥 | https://www.inaturalist.org/observations/119206875 |
| `schofield.jpg`（攝於琉球鄉大福村） | Dan Schofield | https://www.inaturalist.org/observations/65850436 |
| `ray.jpg` | 許慶棠 Ray | https://www.inaturalist.org/observations/244249983 |
| `chiuluan.jpg` | chiuluan | https://www.inaturalist.org/observations/40289557 |

`chiayi.jpg`（銀合歡羽片）是 CC0：https://www.inaturalist.org/observations/23999482

`maobitou.jpg`（林投果）是 CC0：https://www.inaturalist.org/observations/66961110

使用這些貼圖的版本要在製作名單列出以上作者。

## 樹形參考（只當參考，沒有放進遊戲）

血桐（CC0）：

- 骨架：https://www.inaturalist.org/observations/37298894
- 整棵樹：https://www.inaturalist.org/observations/69811712
- 葉子垂掛：https://www.inaturalist.org/observations/113392922

`0.1.0/preview_tree.jpg` 是用 Blender 的簡單骨架擺出來的目標樣子，不是引擎工具的結果。

構樹：整棵樹 https://www.inaturalist.org/observations/140122411 （CC BY，胡正恆）、成片 https://www.inaturalist.org/observations/124547259 （CC0）

銀合歡：整棵樹 https://www.inaturalist.org/observations/42379392 （CC0）、https://www.inaturalist.org/observations/294716355 （CC BY，胡正恆）、灌叢狀 https://www.inaturalist.org/observations/261726708 （CC0）

林投（CC0）：整棵樹 https://www.inaturalist.org/observations/139748411 、https://www.inaturalist.org/observations/197300370 ，骨架與支柱根 https://www.inaturalist.org/observations/103672562 ，葉叢 https://www.inaturalist.org/observations/70737039

刺葵（CC0）：整棵樹 https://www.inaturalist.org/observations/141165976 、https://www.inaturalist.org/observations/45772649 、https://www.inaturalist.org/observations/39393944

`0.1.0/preview_pandanus.jpg`、`preview_phoenix.jpg` 也是目標樣子，不是引擎工具的結果。林投高 3 到 4 m，近地 0.35 到 0.8 m 長出 8、9 支支柱根，枝往上彎，每個枝頂一叢；刺葵樹幹約 1 m，葉冠幾乎碰地。

## 林投第二版（`0.2.0`）

第一版看起來不像，2026-12-28 照九張台灣海邊的照片重做。貼圖沿用 `0.1.0` 的 `pandanus_leaf`、`pandanus_bark`，遠景圖用 `0.2.0/pandanus_far.png`。

- `a`、`b` 平常用，`c` 帶果實（十二叢用一叢），`d` 枯葉多，給看得到枝幹的那棵用。
- 葉子彎折分成較多段，葉子較窄，枯葉往下垂。
- 兩種樹形，目標樣子是 `0.2.0/preview_pandanus_clump.jpg` 和 `preview_pandanus_open.jpg`（Blender 擺的，不是引擎工具的結果）：

| | 成團 | 露出枝幹 |
|---|---|---|
| 高、寬 | 3 到 3.5 m、6 到 7 m | 3.5 到 4 m、5 到 6 m |
| 葉叢 | 約 60，從離地 0.4 m 到頂都有 | 約 25，都在上半部 |
| 主枝 | 約 15 支，從離地 0.3 到 0.5 m 分出，其中 9 支幾乎平伸（仰角 4 到 14 度） | 4 支，從離地 0.7 m 分出，仰角 20 到 48 度，往上彎 |
| 分枝 | 每次分 2 到 3 支，夾角 35 到 58 度 | 同左 |
| 支柱根 | 16 支，離地 0.3 到 0.8 m 長出，外張 0.3 到 0.8 m | 同左 |

支柱根用 `roots.py` 做：`0.2.0/pandanus_roots_clump.glb`、`pandanus_roots_open.glb`，`_light` 給第二、三級用。`open` 的樹幹要在離地 0.75 m 處往 X 偏 0.30 m。

參考照片（只當參考，沒有放進遊戲）：整棵 https://www.inaturalist.org/observations/15350806 （CC BY，Cheng-Tao Lin）、https://www.inaturalist.org/observations/234452681 （CC BY，Malcolm Simard）、https://www.inaturalist.org/observations/103671455 （CC0）；成叢 https://www.inaturalist.org/observations/99348993 （CC0）、https://www.inaturalist.org/observations/153120171 （CC BY，胡正恆）、https://www.inaturalist.org/observations/306937229 （CC BY，chiuluan）；枝幹 https://www.inaturalist.org/observations/197369653 （CC0）；支柱根 https://www.inaturalist.org/observations/199799915 （CC BY，Cesar Ormazabal）；葉叢 https://www.inaturalist.org/observations/241430531 （CC0）

## 草海桐（`0.2.0`）

島上海邊最常見的灌木（iNaturalist 島上紀錄），長在沙灘和礁岩後緣，也長在花瓶岩頂端。`scaevola_shoot_a`、`b` 平常用，`c` 帶黃葉要少用，`d` 是小叢。葉片取自 CC0 照片 https://www.inaturalist.org/observations/143784112 。枝條用 `0.1.0/leucaena_bark`。

| | `scaevola_a` | `scaevola_b` |
|---|---|---|
| 高、寬 | 1.6 m、2.8 到 3.2 m | 1.1 m、2 到 2.4 m |
| 葉叢 | 約 320 | 約 170 |
| 枝條 | 從地面分出 15 到 17 支，仰角 5 到 70 度，末端往上，每 0.3 到 0.5 m 分 2 到 3 支 | 同左，較少較短 |

矮寬的圓丘，葉叢從離地 0.1 m 到頂都有，外面幾乎看不到枝條。目標樣子見照片：整叢 https://www.inaturalist.org/observations/79940332 （CC0）、https://www.inaturalist.org/observations/147760321 （CC BY，胡正恆）、長在岩石上 https://www.inaturalist.org/observations/39273222 （CC0）。`0.2.0/preview_scaevola.jpg` 是 Blender 擺的，比照片疏，只看葉叢和枝條的樣子。
