# CineLoop 影聚：專案說明（給接手的開發者與 Claude）

跨平台影音搜尋 + 觀影社群網站，依《Next-Gen Streaming Aggregator》企畫書實作。
目前是「可展示的 MVP」，下一階段目標：**做成可以實際營運、拿去接案的正式網站**。

- 線上版：https://cineloop.onrender.com
- 原始碼：https://github.com/HJL1014-eng/cineloop
- 擁有者：HJL1014-eng（GitHub、Render 帳號都在擁有者名下）
- **協作方式**：接手的開發者沒有 GitHub 與 Render 權限。開發者在本機修改後，把整個資料夾壓縮成 zip 交回，
  由擁有者上傳到 GitHub 並部署。因此要維持扁平的檔案結構，並在 `更新說明.md` 寫清楚改了哪些檔案、要設定哪些環境變數。

## 技術架構

- 後端：Python 3.12 + FastAPI 0.115 + SQLite（標準函式庫 sqlite3，沒有 ORM）
- 前端：原生 HTML / CSS / JavaScript 單頁應用（hash 路由 `#/search`、`#/lists/1`…），沒有建置工具
- 啟動：`uvicorn access:app`（access.py 載入 main.py 再加上私人模式；直接用 `main:app` 也能跑，只是沒有私人模式）
- 部署：Render 免費 Web Service，從**公開 GitHub repo 網址**建立（沒有連 GitHub App）
  - ⚠️ 推上 GitHub 後**不會自動部署**，要到 Render 控制台按 Manual Deploy → Deploy latest commit
  - 免費方案閒置約 15 分鐘會休眠，第一次開啟要等 30～60 秒
- 所有檔案都放在 repo 根目錄（為了方便從網頁上傳，刻意扁平化）

```
main.py        API 路由：帳號（忘記／修改密碼、邀請碼，邀請人獎勵上限 10 次）、搜尋（自動完成、4 種排序）、
               搜尋頁 /api/browse（官方篩選條件 × 社群情境標籤，擇一）、喜好選表推薦串流平台（/api/quiz/*）、評分、社群、
               通知中心、刪除自己的短評、個人公開頁、片單（投票、揪團、分享）、推薦、最省訂閱組合、
               省錢頁（選片單、預算模式、輪流訂閱）、片單分享預覽頁 /s/{token}（LINE／Facebook 預覽卡）、
               訂閱結帳（優惠碼、電子發票、退款）、下架提醒、管理員後台（營收圖、CSV、優惠碼成效、轉換漏斗、ARPU、退款審核）、
               CPA 導流、安全性 HTTP 標頭（CSP 等）
db.py          資料表結構與示範資料；資料庫是空的時候才會寫入；舊資料庫缺欄位時會自動補上（MIGRATIONS）
tmdb.py        TMDB 海報／劇照／預告片匯入，以及台灣串流上架平台（watch providers，資料來自 JustWatch）
               （有 TMDB_API_KEY 才執行，啟動時在背景跑；只新增 TMDB 確認的「訂閱內含」平台，不刪除手動資料）
mailer.py      寄信（忘記密碼、下架提醒）；沒設定 SMTP 時信件內容只印在伺服器紀錄
access.py      私人展示模式（SITE_ACCESS_KEY 通關碼）＋禁止搜尋引擎收錄；啟動指令改成 uvicorn access:app
test_app.py / test_access.py / test_round3.py   pytest 自動化測試（pip install pytest httpx 後執行 pytest -q），共 49 項
manifest.webmanifest / sw.js / icon.svg   PWA：手機可以「加到主畫面」
seed_data.py   片庫：25 部 2026 年 11 月的真實院線電影與串流作品（資料來源寫在檔案開頭）
security.py    PBKDF2 密碼雜湊、session token
payments.py    金流介面，目前是 MockGateway（模擬付款）
index.html / app.js / style.css   前端
render.yaml / Procfile / requirements.txt   部署設定
```

## 本機執行

```bash
pip install -r requirements.txt
uvicorn main:app --reload            # http://localhost:8000 ，API 文件在 /docs
```
- 刪掉 `cineloop.db` 就會重建示範資料
- 管理員後台 `#/admin`：先設定環境變數 `ADMIN_PASSWORD` 才會啟用
- 示範帳號 alice / bob / carol，密碼 demo1234

## 環境變數

| 名稱 | 用途 |
|---|---|
| `ADMIN_PASSWORD` | 管理員後台密碼（Render 上已設定，不要寫進程式碼） |
| `SECURE_COOKIE` | 設為 `1` 時 cookie 只走 HTTPS（線上版已設定） |
| `DB_PATH` | SQLite 檔案位置，預設在專案根目錄 |
| `PYTHON_VERSION` | Render 用，目前 3.12.7 |
| `SITE_ACCESS_KEY` | 選填。設定後網站變成私人模式，只有 `/?key=通關碼` 連結能進入（瀏覽器記住 30 天） |
| `DISABLE_BACKGROUND` | 設為 `1` 時不啟動下架提醒的背景排程（測試用） |
| `TMDB_API_KEY` | 選填。TMDB 的 API Key 或 Read Access Token；有設定才會顯示真實海報，沒設定則用 CSS 設計款海報 |
| `SITE_URL` | 選填。重設密碼信裡的網站網址，例如 `https://cineloop.onrender.com` |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` | 選填。寄忘記密碼信用（Gmail 要用「應用程式密碼」）；沒設定時信件內容印在 Render 的 Logs |

## 設計系統（「追劇日常」風格）

奶油底 `#fff6e9`、黑色粗框 2.5px、硬陰影 `4px 4px 0`、貼紙色塊（番茄紅、萊姆綠、鈷藍、粉紅、陽光黃）。
字體：Bricolage Grotesque（英文標題）+ Noto Sans TC。所有顏色都定義在 `style.css` 的 `:root`。
新增畫面時沿用既有 class（`.btn`、`.panel`、`.card`、`.chip`、`.tag`），不要另外發明一套樣式。

## 已知限制（接案前必須處理）

1. **資料會消失**：Render 免費方案的硬碟是暫存的，每次部署或重啟，會員、訂單、短評都會被清空 → 要改用 PostgreSQL
2. **示範帳號密碼公開**：`demo1234` 寫在公開的 `seed_data.py` 裡 → 正式版不要建立示範帳號
3. **付款是模擬的**：`payments.py` 的 MockGateway 任何人都能「付款成功」→ 要接真實金流
4. **片庫是手動整理的**：已可用 TMDB 顯示真實海報（要設定 `TMDB_API_KEY`），沒設定時是 CSS 設計款海報；串流平台的台灣上架狀態沒有逐一查證
5. **登入功能**：已有忘記密碼（Email 重設連結）與修改密碼；還沒有 email 驗證、第三方登入；登入次數限制存在記憶體裡（重啟就重置）
6. **有 49 項自動化測試，但還沒有 CI**（每次改完要自己在本機跑 `pytest -q`）
7. **推薦獎勵防刷**：每位邀請人最多領 10 次（`REFERRAL_CAP`）、登入中不能用自己的邀請碼開新帳號；
   沒有 Email 驗證，所以換瀏覽器開假帳號還是擋不完，上限是最後一道保護

## 開發路線（建議優先順序）

1. **基礎建設**：Render 改連 GitHub App（push 就自動部署）；SQLite 換成 PostgreSQL（Render / Supabase / Neon 都有免費方案）；加 pytest 測試與 GitHub Actions
2. **真實片庫與圖片**：串接 TMDB API（https://developer.themoviedb.org）取得海報、劇照（backdrops / stills）、演員、預告片；
   台灣串流上架資訊可用 TMDB 的 watch providers（資料來自 JustWatch），地區設 `TW`
3. **作品頁升級**：大張劇照輪播、預告片、演員卡片、相似作品
4. **帳號安全**：email 驗證、忘記密碼、Google 登入、CSRF 防護、登入限制改存 Redis
5. **金流**：接綠界 ECPay 或 TapPay；**付款結果一定要在後端 callback 驗證簽章後才改訂單狀態**
6. **上線必備**：服務條款、隱私權政策、退款政策、自訂網域、錯誤監控（Sentry）

## 分類規則（搜尋頁與喜好選表共用，定義在 main.py）

- `GENRE_GROUPS`：10 大類型，由片庫的細類型合併而成；喜好選表 `QUIZ_GENRES` 也用同一套
- `KIND_GROUPS`（形式）、`REGIONS`（地區，資料在 `seed_data.py` 的 `REGION_OF`，不確定的作品不填）、`RELEASE_BUCKETS`（依台灣時間的今天計算）
- 情境標籤只顯示「心情／情境」類：`is_mood_tag()` 用 `NON_MOOD_WORDS` 排除分類型字眼，`MOOD_EXCEPTIONS` 是例外
- 作品卡片上的分類型標籤用 `TAG_TO_FILTER` 換成官方篩選；新增這類標籤時記得補對應
- 同一類多選＝聯集、不同類＝交集；情境標籤和篩選條件不能同時用（後端回傳 400）

## 資料真實性規則

- 示範資料**不放假評分、假短評、假下架日期**：星等評分只來自真實使用者；下架提醒只在作品有真實下架日期時出現
- 電子發票是課程示範的模擬畫面，頁面上已標示「非真實統一發票」
- 台灣上架平台：TMDB 的 watch providers 只寫進「訂閱內含」平台；租借／購買沒有價格，只在作品頁列名稱，不寫進 availability（否則「省錢」會把它當成 0 元）
- 使用 watch providers 必須標示資料來源是 JustWatch（頁尾 `#jw-credit`、作品頁「在哪裡看」下方）
- 政策頁在前端 `#/legal/terms`、`#/legal/privacy`、`#/legal/refund`（內容在 app.js 的 `LEGAL`），改功能時記得同步改條款
- 片單分享連結是 `/s/{token}`（後端產生 Open Graph 預覽，再轉到 `#/shared/{token}`）；私人展示模式下 LINE 抓不到預覽

## 圖片與版權規則（重要）

- 海報、劇照**只能用 TMDB API 這類有授權的來源**，不可以從其他網站爬圖或直接盜連
- 使用 TMDB 必須在網站上標示「This product uses the TMDB API but is not endorsed or certified by TMDB」並放 TMDB logo
- TMDB 免費 API 限非商業用途；**拿來接案或營利前，要先向 TMDB 申請商業授權**
- 劇情簡介請自己改寫，不要整段複製其他網站的文字
- 不要替真實作品捏造評論或評分（示範資料只能放追劇狀態，不能放假評論）

## 開發慣例

- 介面文字一律繁體中文（台灣用語）
- 所有 SQL 都用參數化查詢（`?`），不要用字串拼接
- 前端輸出使用者內容一律經過 `esc()` 跳脫（防 XSS）
- 密碼、API key 一律放環境變數，不能 commit 進 repo
- 資料庫連線用 `main.py` 的 `_ThreadConn`（每個執行緒一條連線），不要改回共用單一連線，否則同時多個請求會出現 500 錯誤
- 每次改完：電腦版與手機版（寬 390px）都要實際看過畫面，再推上去
- **CSP 規則**：不要在 HTML 裡寫 `onclick=`、`onerror=` 這類內嵌事件（會被擋），改用事件委派；
  外部圖片只允許 `image.tmdb.org`，要加新來源得改 `main.py` 的 `CSP`；
  改了 `index.html` 裡深色模式那段 `<script>`，要重新計算 `INLINE_THEME_HASH`（`test_security_headers` 會檢查）
