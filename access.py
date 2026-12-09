"""私人展示模式：只有拿到「通行連結」的人才能進入網站。

使用方式（Render → Environment）：
    SITE_ACCESS_KEY = 一組只有你知道的通關碼（建議 12 碼以上英數字，例如 cl2026demoXk7q）
分享給老師／同學的連結：
    https://你的網站.onrender.com/?key=通關碼
第一次用連結進來後，瀏覽器會記住 30 天，之後直接打開網址就能進入。
沒有設定 SITE_ACCESS_KEY 時，網站維持公開。

不論有沒有設定，都會告訴搜尋引擎不要收錄這個網站（robots.txt + X-Robots-Tag）。

啟動指令改用這個檔案（它會載入 main.py 的網站，再加上這道門）：
    uvicorn access:app --host 0.0.0.0 --port $PORT
"""
import hashlib
import hmac
import os
import time
from collections import defaultdict
from urllib.parse import urlencode

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse

from main import SECURE_COOKIE, app

KEY = os.environ.get("SITE_ACCESS_KEY", "").strip()
COOKIE = "cineloop_access"
_fails: dict[str, list[float]] = defaultdict(list)   # 猜錯通關碼的次數（防暴力猜測）

GATE_HTML = """<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>私人展示網站</title>
<style>
  body{margin:0;min-height:100vh;display:grid;place-items:center;background:#fff6e9;color:#1d1a16;
       font-family:"Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif;padding:20px}
  .box{max-width:420px;background:#fff;border:2.5px solid #1d1a16;border-radius:20px;padding:28px;box-shadow:5px 5px 0 #1d1a16;text-align:center}
  h1{font-size:1.4rem;margin:.4em 0} p{color:#6f665a;line-height:1.7}
</style></head><body><div class="box"><div style="font-size:2.6rem">🔒</div>
<h1>私人課程展示網站</h1>
<p>這是大學課程的專題作品，只開放給受邀的老師與同學瀏覽。<br>請使用分享給你的完整連結進入。</p>
</div></body></html>"""


def _token() -> str:
    # cookie 裡只放雜湊值，不放通關碼本身
    return hashlib.sha256(("cineloop-access:" + KEY).encode()).hexdigest()


def _too_many_fails(ip: str) -> bool:
    now = time.time()
    _fails[ip] = [t for t in _fails[ip] if now - t < 900]
    return len(_fails[ip]) >= 10


@app.get("/robots.txt", include_in_schema=False)
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /\n")


@app.middleware("http")
async def access_gate(request: Request, call_next):
    if KEY and request.url.path != "/robots.txt":
        ip = request.client.host if request.client else "?"
        given = request.query_params.get("key")
        if given is not None:
            if _too_many_fails(ip):
                return HTMLResponse(GATE_HTML, status_code=429, headers={"X-Robots-Tag": "noindex, nofollow"})
            if hmac.compare_digest(given.encode(), KEY.encode()):
                rest = [(k, v) for k, v in request.query_params.multi_items() if k != "key"]
                url = request.url.path + ("?" + urlencode(rest) if rest else "")
                resp = RedirectResponse(url, status_code=303)   # 把通關碼從網址列拿掉
                resp.set_cookie(COOKIE, _token(), max_age=30 * 86400, httponly=True, samesite="lax",
                                secure=SECURE_COOKIE)
                return resp
            _fails[ip].append(time.time())
        if not hmac.compare_digest(request.cookies.get(COOKIE, "").encode(), _token().encode()):
            if request.url.path.startswith("/api/"):
                return JSONResponse({"detail": "這是私人展示網站，請使用通行連結進入"}, status_code=401,
                                    headers={"X-Robots-Tag": "noindex, nofollow"})
            return HTMLResponse(GATE_HTML, status_code=403, headers={"X-Robots-Tag": "noindex, nofollow"})
    resp = await call_next(request)
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp
