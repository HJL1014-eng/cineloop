# CineLoop 影聚：跨平台影音搜尋與觀影社群

依照企畫書《Next-Gen Streaming Aggregator》實作的完整前後端網站。

- 後端：Python FastAPI + SQLite
- 前端：原生 HTML / CSS / JavaScript，不需要建置工具

## 功能對照企畫書

| 企畫書章節 | 已實作功能 |
|---|---|
| 二、全局搜尋引擎 | 用片名、演員、導演、類型搜尋；標示「✓ 已訂閱／租借價格／需訂閱」，並倒數下架天數；可篩選平台，或只看「我的訂閱能看的」 |
| 三、即時觀影動態牆 | 好友的「準備開追／追劇中／已完食」動態，可用 🔥狂推、💣避雷、😭哭爆 互動 |
| 三、共同編輯片單 | 建立片單、邀請好友、多人一起加片或移除、留言討論 |
| 三、微影評與防雷 | 短評限 100 字，可勾選劇透並套用模糊遮罩；高讚且無劇透的短評會推到首頁 |
| 三、情境標籤 | 使用者可自建標籤（#節奏緊湊、#適合下班看…），並用標籤找片 |
| 四、病毒式成長 | 年度觀影總結圖卡（1080×1920，可下載後分享到 IG 限動）、5 種成就徽章 |
| 五、商業模式 | **Pro 會員訂閱電商流程**（方案、訂單、結帳、付款、到期日）、**CPA 導流**（`/go/…` 記錄點擊再轉址）、**精準廣告**（依觀影類型投放，Pro 會員不顯示） |
| 五、Pro 進階功能 | AI 觀影品味報告、家庭方案分帳計算 |
| 六、推薦演算法 | 協同過濾（以 Jaccard 相似度找品味相近的使用者）＋ 好友圈近 7 天熱度 |
| 電商：省錢 | **最省訂閱組合計算**：依想看清單試遍所有平台組合，找出每月最便宜又能看完的方案（可搭配單次租借） |
| 電商：行銷 | **優惠碼**（打折／折抵、限首購、次數上限、到期日）、**推薦好友**（邀請碼註冊雙方各送 7 天 Pro） |
| 電商：售後 | **訂單明細＋模擬電子發票**、**7 天內退款申請**，管理員審核後扣回 Pro 天數 |
| 電商：後台 | 30 天營收長條圖、訂單匯出 CSV、優惠碼管理、退款審核 |
| 社群加強 | 星等評分、個人公開頁、片單公開分享連結、片單投票與揪團時間 |
| 使用體驗 | 搜尋自動完成、深色模式、PWA（加到手機主畫面）、下架 Email 提醒 |

## 在自己電腦上執行

需要 Python 3.10 以上。

```bash
cd cineloop
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload
```

打開 http://localhost:8000，用示範帳號 `alice`、`bob` 或 `carol` 登入，密碼都是 `demo1234`。

- 第一次啟動會自動建立 `cineloop.db` 並寫入示範資料。想重置資料，刪掉這個檔案再重新啟動即可。
- API 文件會自動產生在 http://localhost:8000/docs

**示範優惠碼**：`WELCOME50`（首次訂閱 5 折）、`STUDENT30`（折抵 NT$30）

**模擬付款測試卡號**
- `4242 4242 4242 4242`：付款成功
- `4000 0000 0000 0000`：付款失敗

## 忘記密碼

- 註冊時可以填 Email（選填），或登入後到「我的 → 帳號安全」補上。
- 登入視窗的「忘記密碼？」會寄出重設連結（30 分鐘內有效、只能用一次），重設後其他裝置會被登出。
- 寄信需要設定環境變數 `SMTP_HOST`、`SMTP_USER`、`SMTP_PASSWORD`（Gmail 請用應用程式密碼），以及 `SITE_URL`。
  沒設定時不會寄信，信件內容（含連結）會印在伺服器紀錄，方便本機測試。示範帳號的 Email 是 `alice@example.com` 等。

## 真實海報（TMDB）

設定環境變數 `TMDB_API_KEY` 後，伺服器啟動時會在背景向 TMDB 查詢每部作品的海報、劇照與預告片。
沒有設定或查不到的作品，會顯示 CSS 繪製的設計款海報。TMDB 免費 API 僅限非商業用途。

## 自動化測試

```bash
pip install pytest httpx
pytest -q
```

## 管理員後台

網址：`你的網站/#/admin`（不放在導覽列）。可以看會員數、Pro 會員、營收、訂單、CPA 點擊統計。

密碼**不寫在程式碼裡**（程式碼公開在 GitHub，寫進去等於公開），而是從環境變數 `ADMIN_PASSWORD` 讀取：

- 本機測試（PowerShell）：`$env:ADMIN_PASSWORD="你的密碼"; uvicorn main:app --reload`
- Render：到服務的 **Environment** 頁面新增 `ADMIN_PASSWORD`

沒有設定時，後台會自動關閉。登入有次數限制（15 分鐘內最多 5 次）。

## 部署上線（Render，免費方案）

1. 把專案推到 GitHub。
2. 到 https://render.com 登入，選 **New → Blueprint**，再選這個 repo。Render 會讀取 `render.yaml` 自動部署。
3. 完成後會拿到 `https://cineloop-xxxx.onrender.com` 網址，之後也可以綁定自己的網域。

> ⚠️ Render 免費方案的硬碟是暫存的，重新部署後 SQLite 資料會被清掉。正式營運建議：
> - 加掛 Persistent Disk，並設定環境變數 `DB_PATH=/var/data/cineloop.db`；或
> - 改用 PostgreSQL（Render、Supabase、Neon 都有免費方案）。

也可以部署到 Railway、Fly.io 或自己的 VPS，啟動指令一樣是：
`uvicorn main:app --host 0.0.0.0 --port $PORT`（VPS 前面建議加 Nginx 和 Let's Encrypt）。

## 正式上線前的待辦

1. **串接真實金流**：目前使用 `payments.py` 裡的 `MockGateway`，不會經手真實卡號。上線時改接綠界 ECPay、藍新、TapPay 或 Stripe，而且**一定要在後端的 callback 驗證簽章後，才能把訂單改成已付款**。另外要準備公司或行號登記、退款政策、服務條款和隱私權政策。
2. **真實片庫**：申請 TMDB API key，匯入片名、海報、演員等資料；上架狀態可以考慮 JustWatch 合作資料，或在合法範圍內用爬蟲取得（企畫書第六章）。
3. **CPA 分潤**：加入各平台的聯盟行銷計畫，把 `/go/` 轉址網址換成帶追蹤參數的連結。
4. **資安**：已做的有 PBKDF2 密碼雜湊、HttpOnly + SameSite Cookie、參數化 SQL（防 SQL Injection）、前端輸出跳脫（防 XSS）、登入次數限制。上線時記得設定 `SECURE_COOKIE=1`（需要 HTTPS）；多台主機部署時，登入限制要改用 Redis 來存。

## 專案結構

```
main.py        # 所有 API 路由（帳號、搜尋、社群、片單、推薦、訂閱結帳）
db.py          # 資料表結構與示範資料
seed_data.py   # 示範片庫、平台、標籤
security.py    # 密碼雜湊、Session token
payments.py    # 金流介面（目前是模擬）
index.html / style.css / app.js   # 單頁式前端
requirements.txt / render.yaml / Procfile
```
