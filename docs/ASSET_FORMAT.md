# 地圖格素材格式 v0.1

適用本島環島的地圖格（`world/tiles`）。小琉球由 `tools/Game` 的工具直接產生，格式見各工具開頭的說明。

2026-12-30 現況：每格仍各存一份素材。已核准的版本化共用素材庫尚未實作，ID、版本與雜湊格式還沒定案。

每個 tile_id/version/ 獨立不可變。terrain.tif 用 Float32 GeoTIFF，北向上、1 m 取樣、1001×1001 格點含兩端，禁止空值。建築及植被用 GLB（公尺，Y 向上），instances.json 每筆含 asset、enh、yaw_deg（北為零順時針）、scale。提供 LOD、碰撞、來源、授權及署名。Blender 原檔獨立保留，交付前驗證轉軸與尺度。

manifest.json 必含 schema_version、tile_id、version（SemVer）、origin_enh、crs、vertical_datum、route_revision、engine_build、neighbors、files。files 每項列相對路徑 path、bytes、sha256、license；清單本身摘要另存於核准發布紀錄。拒絕絕對路徑、父目錄、重複檔名與未列檔案。

相鄰格共享同一批邊界採樣與外圈法線資料。逐點高差及道路端點偏差 ≤ 2 cm，切線差 ≤ 1°。跨界建物由錨點格持有，鄰格宣告依賴。驗收須含雙向行駛、碰撞及遠近 LOD 切換。
