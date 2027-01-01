# 直播觀眾觸發遊戲事件
Twitch 忠誠點數、YouTube 超級留言與 NekoLive 斗內，依「對應表.json」變成遊戲事件。遊戲不用重新打包：這裡只改 `遊戲\更新` 裡的 `車輛.txt`、`天色.txt` 等檔案，遊戲 5 秒內會讀到。

```
Twitch、YouTube ─ Streamer.bot（登入、重連）─ 本機 WebSocket ┐
NekoLive ─ 每 5 秒查一次斗內 ─────────────────┴ bridge.mjs ─ 遊戲\更新\*.txt
```

只需要 Node.js 22 以上，沒有其他套件。

## 為什麼用 Streamer.bot
| 做法 | 結果 |
|---|---|
| [Streamer.bot](https://streamer.bot/) 1.0.7 | 採用。免費，免安裝，zip 27 MB。同時有 Twitch 點數與 YouTube 超級留言，也收得到聊天室，留言紀錄可以共用同一次登入 |
| [Firebot](https://github.com/crowbartools/Firebot) | GPL-3.0 開放原始碼，主要給 Twitch 用，沒有查到 YouTube 超級留言 |
| [Twitch 官方 Unreal 外掛](https://dev.twitch.tv/docs/game-engine-plugins/) | 只有 Twitch，要改遊戲並重新打包 |
| 自己直接連 Twitch 與 YouTube | 權限可以縮到只讀，但要自己申請兩個開發者應用程式；Google 的測試狀態每 7 天要重新授權 |

要知道的事：
- Streamer.bot 沒有找到公開的原始碼。[隱私說明](https://streamer.bot/privacy)寫明登入憑證只存在電腦上它自己的資料夾，所以那個資料夾不要分享或上傳。
- 它能發言、改標題，授權範圍比「只讀」大，文件裡沒有看到縮小的選項。這裡只訂閱事件，不要求它做任何動作。
- NekoLive 不在它的整合清單，所以斗內由 `bridge.mjs` 直接查。

## 第一次設定
執行用的資料夾是 `C:\TaiwanInfiniteRide\直播互動`，在儲存庫外面。以下都由頻道主自己操作。

**Streamer.bot**
1. 從 https://streamer.bot/downloads 下載，解壓縮到不會同步到雲端的資料夾，執行 `Streamer.bot.exe`，不要用系統管理員身分。
2. Platforms → Twitch → Accounts：登入 Broadcaster 帳號，勾 Auto Connect。Bot 帳號不用登入。
3. Platforms → YouTube → Accounts：按 Sign in with Google 登入 Broadcaster 帳號，看過權限再允許，勾 Auto Connect。品牌頻道要先選擁有它的主帳號，下一頁再選頻道。
4. Servers/Clients → WebSocket Server：Address 維持 `127.0.0.1`，Port `8080`，Auto Start 打開並啟動。想設密碼就打開 Authentication 與 Enforce，同一個密碼填進金鑰檔。

**Twitch 獎勵**：在 Twitch 後台建立忠誠點數獎勵，名稱和對應表的「獎勵名稱」完全一樣。說明裡寫上冷卻時間，Twitch 要求公布兌換的限制。

**NekoLive**：後台「開發者」→ 建立 API 金鑰，只勾 `orders:read`。金鑰只顯示一次。

**金鑰檔**：把 `金鑰範本.txt` 複製成 `金鑰.local.txt`，填在等號後面。不要貼到對話或直播畫面。

## 使用
- `開始.bat` 開啟。視窗裡輸入事件名稱可以試觸發。
- `全部停用.bat` 馬上停止並清掉排隊，`恢復.bat` 恢復；視窗裡輸入「停」「開」也一樣。停用期間收到的只記錄，恢復後不補。
- 紀錄在 `紀錄\日期.txt`，每一筆都寫明觸發了，或為什麼沒有觸發。沒有觸發的點數要自己到 Twitch 後台退。
- OBS 的文字來源可以讀 `畫面文字.txt`，內容是「某某 觸發了 換車」。

## 對應表
存檔後馬上生效；寫錯時繼續用上一份並記錄原因。

- 「事件」：寫哪個檔案、什麼內容、冷卻幾秒。`輪流` 是每次換下一個。`啟用` 為 `false` 時不觸發。
- `幾秒後恢復`：時間到寫回 `恢復內容`；沒寫 `恢復內容` 就回到觸發前的樣子。中途手動改過檔案就不動它。換上有天氣功能的版本後，在三個時間事件加上 `"恢復內容": "真實 60"`，並打開下雨與放晴。
- 「去看紅綠燈」等遊戲支援換路線、頻道主 決定價格後，再加進「對應」並打開。
- `佔用秒`：這段時間不觸發別的事件，車禍演出中才不會換車。
- `回報`：遊戲把結果寫進這個檔，車禍是 `演出 …`，換路線是先 `排定 …` 再 `進入 …`，不行時是 `略過 原因`。略過或遊戲沒讀到就 10 秒後重試（正在走這條路線等 150 秒，地圖載不出來等 180 秒），最多 3 次。遊戲讀到了卻沒回報時多等 5 分鐘，不重演。都不行，或重試沒用（沒有騎士模型、看不懂內容、沒有這條路線），就把編號寫進紀錄。
- `要先換成`：坐汽車時不會有車禍，所以先換回機車，10 秒後再觸發。之後維持機車。
- 「對應」：Twitch 看獎勵名稱；YouTube 與斗內看台幣金額，選付得起的最高一級，那一級的事件關著時往下一級。
- 外幣依「匯率」換算，沒列出的幣別不觸發。匯率是手填的估計值。
- 天氣檔的格式依製作中的 `TirSky.cpp`，車禍檔寫「摔車」或「對撞」，遊戲讀到後會清空，同一種可以再觸發。等遊戲支援後再改成 `"啟用": true`。

## 安全
- 觀眾的留言不使用也不記錄。暱稱只用來顯示，先去掉控制字元、網址與「不顯示的字」。
- 寫進遊戲的內容全部來自對應表，檔名只能是更新資料夾裡的 `.txt`。
- 同一筆編號保留 48 小時不重複。超過 10 分鐘才收到的不補觸發。
- 程式不發言、不改頻道設定、不退款。

## 規定與用量（2026-12-28 查）
- [Twitch 忠誠點數規範](https://legal.twitch.com/en/legal/channel-points-acceptable-use-policy/)：點數不能買賣，也不能用於賭博，所以獎勵固定觸發指定的事件，不做抽獎。
- [YouTube 超級留言規定](https://support.google.com/youtube/answer/9277801?hl=en)：不是募款或捐款工具，要遵守社群規範與當地法律；不公開與私人直播不能用。沒有查到禁止觸發遊戲效果的條文。
- YouTube [每天 10,000 單位](https://developers.google.com/youtube/v3/determine_quota_cost)：直接查超級留言每次 1 單位。讀聊天室每次 5 單位、[連線約 10 秒就關閉](https://developers.google.com/youtube/v3/live/docs/liveChatMessages/streamList)，整天開著會超過。Streamer.bot 沒有說明它的用量上限。
- [NekoLive](https://platform-api.nekolive.net/api-docs.json)：每把金鑰每分鐘 120 次，這裡用 12 次。它的事件通知也有點數與超級留言，但需要對外網址，所以不用。

## 測試
`node --test tools/Live/bridge.test.mjs`，用假的 Streamer.bot 與假的 NekoLive，只寫暫存資料夾。真實連線與遊戲內的效果還沒測過。Streamer.bot 沒有公布 YouTube 超級留言的欄位格式，第一次收到真的事件時要核對紀錄。
