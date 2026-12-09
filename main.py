"""CineLoop 影聚 —— 跨平台影音搜尋與觀影社群（後端 API）。

啟動：uvicorn main:app --reload
"""
import hashlib
import os
import json
import re
import secrets
import threading
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

import db
import mailer
import tmdb
from payments import PLANS, gateway
from security import hash_password, new_token, verify_password

BASE = Path(__file__).resolve().parent
COOKIE = "cineloop_session"
SECURE_COOKIE = os.environ.get("SECURE_COOKIE", "0") == "1"  # 上線（HTTPS）時設為 1
SESSION_DAYS = 14

app = FastAPI(title="CineLoop 影聚 API")
db.init_db()
tmdb.sync_in_background()   # 有設定 TMDB_API_KEY 才會執行，否則使用設計款海報


class _ThreadConn:
    """每個執行緒各用一條 SQLite 連線，避免多個請求同時共用同一條連線而出錯。"""
    _local = threading.local()

    def __getattr__(self, name):
        c = getattr(self._local, "c", None)
        if c is None:
            c = self._local.c = db.connect()
        return getattr(c, name)


conn = _ThreadConn()

# ---------------------------------------------------------------- 安全性 HTTP 標頭
# 防點擊劫持、MIME 嗅探，並用 CSP 限制只能載入本站 script（降低 XSS 風險）。
# 'sha256-…' 是 index.html 裡「深色模式」那段內嵌腳本的雜湊；改了那段腳本要重新計算。
INLINE_THEME_HASH = "sha256-a4WuHmeCgk8Wi9HoGWZaQ4AGkWPnUB+PhQoZZTr9O6Y="
CSP = ("default-src 'self'; "
       f"script-src 'self' '{INLINE_THEME_HASH}'; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; "
       "img-src 'self' data: https://image.tmdb.org; "
       "connect-src 'self'; worker-src 'self'; manifest-src 'self'; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi")):   # Swagger 文件頁需要外部 CDN
        h.setdefault("Content-Security-Policy", CSP)
    if SECURE_COOKIE:
        h.setdefault("Strict-Transport-Security", "max-age=31536000")
    if request.url.path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")   # 個人資料不要被瀏覽器或代理伺服器快取
    return response

STATUS_LABEL = {"want": "準備開追", "watching": "追劇中", "done": "已完食"}
EMOJIS = {"hype": "🔥 狂推", "avoid": "💣 避雷", "cry": "😭 哭爆"}


# ---------------------------------------------------------------- 共用工具
def rows(sql, *args):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def one(sql, *args):
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


def current_user(request: Request) -> Optional[dict]:
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    u = one("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token = ? AND s.expires_at > ?", token, db.now())
    if u and u["plan"] == "pro" and u["pro_until"] and u["pro_until"] < db.now():
        conn.execute("UPDATE users SET plan='free' WHERE id=?", (u["id"],))
        conn.commit()
        u["plan"] = "free"
    return u


def require_user(request: Request) -> dict:
    u = current_user(request)
    if not u:
        raise HTTPException(401, "請先登入")
    return u


def public_user(u):
    return {k: u[k] for k in ("id", "username", "display_name", "avatar")}


REFERRAL_DAYS = 7   # 推薦好友：雙方各送 7 天 Pro
REFERRAL_CAP = 10   # 每位邀請人最多領 10 次獎勵（防止開一堆帳號刷 Pro）
REFERRAL_MAX_REWARDS = REFERRAL_CAP


def extend_pro(uid: int, days: int) -> str:
    """延長 Pro 會員期限（還在有效期內就從到期日往後加，否則從現在開始算）。不會 commit。"""
    u = one("SELECT plan, pro_until FROM users WHERE id=?", uid)
    base = u["pro_until"] if u and u["plan"] == "pro" and u["pro_until"] and u["pro_until"] > db.now() else db.now()
    until = (datetime.fromisoformat(base) + timedelta(days=days)).isoformat(timespec="seconds")
    conn.execute("UPDATE users SET plan='pro', pro_until=? WHERE id=?", (until, uid))
    return until


# 簡單的登入嘗試限制（防暴力破解）；多台主機部署時應改用 Redis
_attempts: dict[str, list[float]] = defaultdict(list)


def rate_limit(key: str, limit=8, window=300):
    t = time.time()
    _attempts[key] = [x for x in _attempts[key] if t - x < window]
    if len(_attempts[key]) >= limit:
        raise HTTPException(429, "嘗試次數過多，請稍後再試")
    _attempts[key].append(t)


# ---------------------------------------------------------------- 帳號
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def clean_email(raw: Optional[str]) -> Optional[str]:
    e = (raw or "").strip().lower()
    if not e:
        return None
    if len(e) > 254 or not EMAIL_RE.fullmatch(e):
        raise HTTPException(400, "Email 格式不正確")
    return e


def email_taken(email: Optional[str], except_uid: int = 0) -> bool:
    return bool(email and one("SELECT id FROM users WHERE email=? AND id != ?", email, except_uid))


class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=30)
    email: Optional[str] = Field(default=None, max_length=254)
    ref: Optional[str] = Field(default=None, max_length=12)   # 好友的邀請碼（選填）


class LoginIn(BaseModel):
    username: str
    password: str


def _start_session(response: Response, user_id: int):
    token = new_token()
    exp = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
    conn.execute("DELETE FROM sessions WHERE expires_at < ?", (db.now(),))   # 順便清掉過期的 session
    conn.execute("INSERT INTO sessions VALUES (?,?,?)", (token, user_id, exp))
    conn.commit()
    response.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=SECURE_COOKIE,
                        max_age=SESSION_DAYS * 86400)


@app.post("/api/register")
def register(body: RegisterIn, response: Response, request: Request):
    rate_limit("reg:" + (request.client.host if request.client else "?"), limit=10, window=3600)
    if not re.fullmatch(r"[A-Za-z0-9_]+", body.username):
        raise HTTPException(400, "帳號只能使用英數字與底線")
    if one("SELECT id FROM users WHERE username = ?", body.username.lower()):
        raise HTTPException(409, "這個帳號已經有人使用")
    email = clean_email(body.email)
    if email_taken(email):
        raise HTTPException(409, "這個 Email 已經綁定其他帳號")
    inviter = None
    reward_inviter = False
    if body.ref and body.ref.strip():   # 邀請碼一律在後端驗證
        inviter = one("SELECT id FROM users WHERE referral_code=?", re.sub(r"[^A-Za-z0-9]", "", body.ref).upper())
        if not inviter:
            raise HTTPException(400, "邀請碼不存在，請確認後再試（也可以留空）")
        logged_in = current_user(request)
        if logged_in and logged_in["id"] == inviter["id"]:   # 自己登入中又用自己的邀請碼開新帳號
            raise HTTPException(400, "不能用自己的邀請碼註冊新帳號")
        rewarded = one("SELECT COUNT(*) n FROM users WHERE referred_by=? AND referral_rewarded=1", inviter["id"])["n"]
        reward_inviter = rewarded < REFERRAL_CAP
    cur = conn.execute(
        "INSERT INTO users (username, display_name, avatar, pw_hash, email, referral_code, referred_by, "
        "referral_rewarded, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (body.username.lower(), body.display_name.strip(), "🍿", hash_password(body.password), email,
         db.new_referral_code(conn), inviter["id"] if inviter else None,
         int(reward_inviter), db.now()))
    uid = cur.lastrowid
    if inviter:   # 推薦好友：新會員一定拿到；邀請人最多領 REFERRAL_CAP 次
        extend_pro(uid, REFERRAL_DAYS)
        if reward_inviter:
            extend_pro(inviter["id"], REFERRAL_DAYS)
    conn.commit()
    _start_session(response, uid)
    return {"ok": True, "referral_bonus": REFERRAL_DAYS if inviter else 0, "inviter_rewarded": reward_inviter}


@app.post("/api/login")
def login(body: LoginIn, response: Response, request: Request):
    rate_limit("login:" + body.username.lower())
    u = one("SELECT * FROM users WHERE username = ?", body.username.lower())
    if not u or not verify_password(body.password, u["pw_hash"]):
        raise HTTPException(401, "帳號或密碼錯誤")
    _start_session(response, u["id"])
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    u = current_user(request)
    if not u:
        return {"user": None}
    plats = [r["platform"] for r in rows("SELECT platform FROM user_platforms WHERE user_id=?", u["id"])]
    return {"user": {**public_user(u), "plan": u["plan"], "pro_until": u["pro_until"], "platforms": plats,
                     "email": u["email"], "badges": badges(u["id"]), "referral_code": u["referral_code"],
                     "referrals": one("SELECT COUNT(*) n FROM users WHERE referred_by=?", u["id"])["n"],
                     "referral_rewarded": one("SELECT COUNT(*) n FROM users WHERE referred_by=? AND referral_rewarded=1",
                                              u["id"])["n"],
                     "referral_cap": REFERRAL_CAP, "referral_days": REFERRAL_DAYS}}


# ---------------------------------------------------------------- 忘記密碼／修改密碼
RESET_MINUTES = 30


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _site_url(request: Request) -> str:
    """重設連結要用的網站網址：優先用環境變數 SITE_URL，否則從請求推算（Render 在代理後面，要看 X-Forwarded-Proto）。"""
    site = os.environ.get("SITE_URL", "").rstrip("/")
    if site:
        return site
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return f"{proto}://{request.url.netloc}"


class ForgotIn(BaseModel):
    account: str = Field(min_length=1, max_length=254)   # 帳號或 Email


@app.post("/api/password/forgot")
def forgot_password(body: ForgotIn, request: Request):
    """寄出重設密碼連結。不論帳號是否存在都回傳同樣的訊息，避免被拿來探測誰有註冊。"""
    rate_limit("forgot:" + (request.client.host if request.client else "?"), limit=5, window=900)
    key = body.account.strip().lower().lstrip("@")
    rate_limit("forgot-acct:" + key, limit=3, window=900)
    u = one("SELECT * FROM users WHERE username = ? OR email = ?", key, key)
    if u and u["email"]:
        token = new_token()
        exp = (datetime.now(timezone.utc) + timedelta(minutes=RESET_MINUTES)).isoformat(timespec="seconds")
        conn.execute("DELETE FROM password_resets WHERE user_id=? OR expires_at < ?", (u["id"], db.now()))
        conn.execute("INSERT INTO password_resets (token_hash, user_id, expires_at) VALUES (?,?,?)",
                     (_hash_token(token), u["id"], exp))
        conn.commit()
        link = f"{_site_url(request)}/#/reset?token={token}"
        mailer.send(u["email"], "CineLoop 影聚｜重設密碼",
                    f"{u['display_name']} 你好：\n\n我們收到重設 CineLoop 帳號 @{u['username']} 密碼的申請。\n"
                    f"請在 {RESET_MINUTES} 分鐘內點擊以下連結設定新密碼（連結只能使用一次）：\n\n{link}\n\n"
                    "如果這不是你本人申請的，請忽略這封信，你的密碼不會被更改。\n\n— CineLoop 影聚")
    return {"ok": True, "message": f"如果這個帳號有綁定 Email，重設連結已經寄出，請在 {RESET_MINUTES} 分鐘內完成設定。"}


def _valid_reset(token: str) -> Optional[dict]:
    return one("SELECT * FROM password_resets WHERE token_hash=? AND used_at IS NULL AND expires_at > ?",
               _hash_token(token), db.now())


@app.get("/api/password/reset/check")
def check_reset(token: str = ""):
    r = _valid_reset(token) if token else None
    if not r:
        return {"valid": False}
    u = one("SELECT username FROM users WHERE id=?", r["user_id"])
    return {"valid": True, "username": u["username"] if u else ""}


class ResetIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=128)


@app.post("/api/password/reset")
def reset_password(body: ResetIn, response: Response, request: Request):
    rate_limit("reset:" + (request.client.host if request.client else "?"), limit=10, window=900)
    r = _valid_reset(body.token)
    if not r:
        raise HTTPException(400, "連結已失效或已使用過，請重新申請忘記密碼")
    conn.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(body.password), r["user_id"]))
    conn.execute("UPDATE password_resets SET used_at=? WHERE token_hash=?", (db.now(), r["token_hash"]))
    conn.execute("DELETE FROM sessions WHERE user_id=?", (r["user_id"],))   # 其他裝置全部登出
    conn.commit()
    _start_session(response, r["user_id"])
    return {"ok": True}


class ChangePasswordIn(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(min_length=8, max_length=128)


@app.post("/api/me/password")
def change_password(body: ChangePasswordIn, request: Request, u=Depends(require_user)):
    rate_limit("chpw:" + str(u["id"]), limit=5, window=900)
    if not verify_password(body.current, u["pw_hash"]):
        raise HTTPException(400, "目前的密碼不正確")
    conn.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_password(body.new), u["id"]))
    # 保留目前這個裝置的登入，其他裝置全部登出
    conn.execute("DELETE FROM sessions WHERE user_id=? AND token != ?", (u["id"], request.cookies.get(COOKIE, "")))
    conn.commit()
    return {"ok": True}


class EmailIn(BaseModel):
    email: str = Field(max_length=254)


@app.put("/api/me/email")
def set_email(body: EmailIn, u=Depends(require_user)):
    email = clean_email(body.email)
    if email_taken(email, u["id"]):
        raise HTTPException(409, "這個 Email 已經綁定其他帳號")
    conn.execute("UPDATE users SET email=? WHERE id=?", (email, u["id"]))
    conn.commit()
    return {"ok": True, "email": email}


class PlatformsIn(BaseModel):
    platforms: list[str]


@app.put("/api/me/platforms")
def set_platforms(body: PlatformsIn, u=Depends(require_user)):
    valid = {r["code"] for r in rows("SELECT code FROM platforms")}
    conn.execute("DELETE FROM user_platforms WHERE user_id=?", (u["id"],))
    for p in set(body.platforms) & valid:
        conn.execute("INSERT INTO user_platforms VALUES (?,?)", (u["id"], p))
    conn.commit()
    return {"ok": True}


@app.get("/api/config")
def config():
    """前端需要知道的設定（不含任何金鑰）。"""
    has_jw = bool(one("SELECT 1 AS x FROM titles WHERE tw_providers IS NOT NULL LIMIT 1"))
    return {"tmdb": tmdb.enabled(), "tmdb_img": tmdb.IMG, "mail": mailer.configured(), "justwatch": has_jw}


@app.get("/api/platforms")
def platforms():
    return rows("SELECT * FROM platforms ORDER BY rowid")


# ---------------------------------------------------------------- 全局搜尋
def enrich(titles: list[dict], user: Optional[dict]) -> list[dict]:
    if not titles:
        return titles
    ids = [t["id"] for t in titles]
    q = ",".join("?" * len(ids))
    mine = set()
    my_status = {}
    if user:
        mine = {r["platform"] for r in rows("SELECT platform FROM user_platforms WHERE user_id=?", user["id"])}
        my_status = {r["title_id"]: r["status"] for r in
                     rows(f"SELECT title_id, status FROM watch WHERE user_id=? AND title_id IN ({q})", user["id"], *ids)}
    avail = defaultdict(list)
    today = date.today()
    for a in rows(f"SELECT a.*, p.name, p.color FROM availability a JOIN platforms p ON p.code=a.platform "
                  f"WHERE title_id IN ({q})", *ids):
        days_left = (date.fromisoformat(a["leaving_on"]) - today).days if a["leaving_on"] else None
        if a["access"] == "sub":
            state = "included" if a["platform"] in mine else "need_sub"
        elif a["access"] == "cinema":
            state = "cinema"
        else:
            state = "rent"
        avail[a["title_id"]].append({"platform": a["platform"], "name": a["name"], "color": a["color"],
                                     "access": a["access"], "price": a["price"], "state": state,
                                     "days_left": days_left})
    tags = defaultdict(list)
    for r in rows(f"SELECT title_id, tag, COUNT(*) n FROM tags WHERE title_id IN ({q}) "
                  f"GROUP BY title_id, tag ORDER BY n DESC", *ids):
        tags[r["title_id"]].append(r["tag"])
    rating = {r["title_id"]: r for r in rows(
        f"SELECT title_id, ROUND(AVG(stars), 1) avg, COUNT(*) n FROM ratings WHERE title_id IN ({q}) GROUP BY title_id", *ids)}
    for t in titles:
        t["rating_avg"] = rating[t["id"]]["avg"] if t["id"] in rating else None
        t["rating_count"] = rating[t["id"]]["n"] if t["id"] in rating else 0
        order = {"included": 0, "cinema": 1, "rent": 2, "need_sub": 3}
        t["availability"] = sorted(avail[t["id"]], key=lambda a: order[a["state"]])
        t["tags"] = tags[t["id"]][:4]
        t["my_status"] = my_status.get(t["id"])
        t["watchable_now"] = any(a["state"] == "included" for a in t["availability"])
    return titles


SORTS = {
    "new": "t.released DESC, t.id",
    # 熱門度：追劇清單人數 + 近 30 天動態數
    "popular": "(SELECT COUNT(*) FROM watch w WHERE w.title_id=t.id) + "
               "(SELECT COUNT(*) FROM activities a WHERE a.title_id=t.id AND a.created_at > ?) DESC, t.released DESC",
    # 評分：有評分的排前面，平均星數高→低，同分時評分人數多的優先
    "rating": "(SELECT AVG(stars) FROM ratings r WHERE r.title_id=t.id) IS NULL, "
              "(SELECT AVG(stars) FROM ratings r WHERE r.title_id=t.id) DESC, "
              "(SELECT COUNT(*) FROM ratings r WHERE r.title_id=t.id) DESC, t.released DESC",
    "leaving": "(SELECT MIN(leaving_on) FROM availability v WHERE v.title_id=t.id) IS NULL, "
               "(SELECT MIN(leaving_on) FROM availability v WHERE v.title_id=t.id), t.released DESC",
}


@app.get("/api/search")
def search(request: Request, q: str = "", tag: str = "", platform: str = "", mine: bool = False,
           sort: str = "new"):
    u = current_user(request)
    sql = "SELECT DISTINCT t.* FROM titles t"
    where, args = [], []
    if tag:
        sql += " JOIN tags g ON g.title_id = t.id"
        where.append("g.tag = ?")
        args.append(tag)
    if q:
        like = f"%{q.strip()}%"
        where.append("(t.title LIKE ? OR t.original LIKE ? OR t.cast_list LIKE ? OR t.director LIKE ? OR t.genres LIKE ?)")
        args += [like] * 5
    if platform:
        where.append("t.id IN (SELECT title_id FROM availability WHERE platform = ?)")
        args.append(platform)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sort = sort if sort in SORTS else "new"
    sql += " ORDER BY " + SORTS[sort]   # 只會用到上面固定的排序字串，不會拼接使用者輸入
    if sort == "popular":
        args.append((datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds"))
    res = enrich(rows(sql, *args), u)
    if mine and u:
        res = [t for t in res if t["watchable_now"]]
    return res


@app.get("/api/tags")
def popular_tags(mood: bool = False):
    """mood=1 時只回傳「心情／情境」類標籤（首頁「用心情找片」用）。"""
    tags = rows("SELECT tag, COUNT(DISTINCT title_id) n FROM tags GROUP BY tag ORDER BY n DESC, tag")
    if mood:
        tags = [t for t in tags if is_mood_tag(t["tag"])]
    return tags[:24]


@app.get("/api/titles/{tid}")
def title_detail(tid: int, request: Request):
    u = current_user(request)
    t = one("SELECT * FROM titles WHERE id=?", tid)
    if not t:
        raise HTTPException(404, "找不到這部作品")
    enrich([t], u)
    t["all_tags"] = rows("SELECT tag, COUNT(*) n FROM tags WHERE title_id=? GROUP BY tag ORDER BY n DESC", tid)
    t["reviews"] = rows(
        "SELECT r.id, r.body, r.spoiler, r.created_at, u.username, u.display_name, u.avatar "
        "FROM reviews r JOIN users u ON u.id=r.user_id WHERE r.title_id=? ORDER BY r.created_at DESC", tid)
    t["stats"] = {s: one("SELECT COUNT(*) n FROM watch WHERE title_id=? AND status=?", tid, s)["n"]
                  for s in STATUS_LABEL}
    mine = one("SELECT stars FROM ratings WHERE user_id=? AND title_id=?", u["id"], tid) if u else None
    t["my_rating"] = mine["stars"] if mine else 0
    t["rating_dist"] = {str(n): 0 for n in range(1, 6)}
    for r in rows("SELECT stars, COUNT(*) n FROM ratings WHERE title_id=? GROUP BY stars", tid):
        t["rating_dist"][str(r["stars"])] = r["n"]
    # 台灣上架平台（TMDB watch providers，資料來自 JustWatch）：租借／購買只列名稱，沒有價格
    try:
        t["providers"] = json.loads(t.pop("tw_providers") or "null")
    except ValueError:
        t["providers"] = None
    t.pop("providers_checked_at", None)
    return t


class RatingIn(BaseModel):
    stars: int = Field(ge=0, le=5)   # 0 = 取消評分


@app.post("/api/titles/{tid}/rating")
def rate(tid: int, body: RatingIn, u=Depends(require_user)):
    """星等評分：只接受真實使用者的評分，示範資料不放假評分。"""
    if not one("SELECT id FROM titles WHERE id=?", tid):
        raise HTTPException(404, "找不到這部作品")
    if body.stars == 0:
        conn.execute("DELETE FROM ratings WHERE user_id=? AND title_id=?", (u["id"], tid))
    else:
        conn.execute("INSERT OR REPLACE INTO ratings VALUES (?,?,?,?)", (u["id"], tid, body.stars, db.now()))
    conn.commit()
    return {"ok": True}


@app.get("/api/suggest")
def suggest(q: str = ""):
    """搜尋自動完成：片名、原名、演員、導演開頭或包含關鍵字的前 6 筆。"""
    q = q.strip()
    if not q:
        return []
    like = f"%{q}%"
    return rows("SELECT id, title, original, year, kind, hue, poster FROM titles "
                "WHERE title LIKE ? OR original LIKE ? OR cast_list LIKE ? OR director LIKE ? "
                "ORDER BY (title LIKE ?) DESC, released DESC LIMIT 6", like, like, like, like, f"{q}%")


class StatusIn(BaseModel):
    status: str  # want / watching / done / none


@app.post("/api/titles/{tid}/status")
def set_status(tid: int, body: StatusIn, u=Depends(require_user)):
    if not one("SELECT id FROM titles WHERE id=?", tid):
        raise HTTPException(404, "找不到這部作品")
    if body.status == "none":
        conn.execute("DELETE FROM watch WHERE user_id=? AND title_id=?", (u["id"], tid))
    elif body.status in STATUS_LABEL:
        conn.execute("INSERT OR REPLACE INTO watch VALUES (?,?,?,?)", (u["id"], tid, body.status, db.now()))
        conn.execute("INSERT INTO activities (user_id, kind, title_id, status, created_at) VALUES (?,?,?,?,?)",
                     (u["id"], "status", tid, body.status, db.now()))
    else:
        raise HTTPException(400, "狀態錯誤")
    conn.commit()
    return {"ok": True}


class ReviewIn(BaseModel):
    body: str = Field(min_length=2, max_length=100)
    spoiler: bool = False


@app.post("/api/titles/{tid}/reviews")
def add_review(tid: int, body: ReviewIn, u=Depends(require_user)):
    if not one("SELECT id FROM titles WHERE id=?", tid):
        raise HTTPException(404, "找不到這部作品")
    rid = conn.execute("INSERT INTO reviews (user_id, title_id, body, spoiler, created_at) VALUES (?,?,?,?,?)",
                       (u["id"], tid, body.body.strip(), int(body.spoiler), db.now())).lastrowid
    conn.execute("INSERT INTO activities (user_id, kind, title_id, review_id, created_at) VALUES (?,?,?,?,?)",
                 (u["id"], "review", tid, rid, db.now()))
    conn.commit()
    return {"ok": True}


class TagIn(BaseModel):
    tag: str = Field(min_length=1, max_length=12)


@app.post("/api/titles/{tid}/tags")
def add_tag(tid: int, body: TagIn, u=Depends(require_user)):
    tag = body.tag.strip().lstrip("#")
    if not tag or not one("SELECT id FROM titles WHERE id=?", tid):
        raise HTTPException(400, "標籤或作品錯誤")
    conn.execute("INSERT OR IGNORE INTO tags VALUES (?,?,?)", (tid, tag, u["id"]))
    conn.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 社群：動態牆
def _attach_activity(acts, u):
    if not acts:
        return acts
    ids = [a["id"] for a in acts]
    q = ",".join("?" * len(ids))
    counts = defaultdict(Counter)
    for r in rows(f"SELECT activity_id, emoji, COUNT(*) n FROM reactions WHERE activity_id IN ({q}) "
                  f"GROUP BY activity_id, emoji", *ids):
        counts[r["activity_id"]][r["emoji"]] = r["n"]
    my = {}
    if u:
        my = {r["activity_id"]: r["emoji"] for r in
              rows(f"SELECT activity_id, emoji FROM reactions WHERE user_id=? AND activity_id IN ({q})", u["id"], *ids)}
    for a in acts:
        a["reactions"] = {e: counts[a["id"]].get(e, 0) for e in EMOJIS}
        a["my_reaction"] = my.get(a["id"])
        a["status_label"] = STATUS_LABEL.get(a.get("status") or "", "")
    return acts


ACT_SQL = ("SELECT a.id, a.kind, a.status, a.created_at, a.title_id, t.title, t.hue, t.poster, t.kind AS title_kind, "
           "r.body, r.spoiler, u.username, u.display_name, u.avatar "
           "FROM activities a JOIN users u ON u.id=a.user_id JOIN titles t ON t.id=a.title_id "
           "LEFT JOIN reviews r ON r.id=a.review_id ")


@app.get("/api/feed")
def feed(u=Depends(require_user)):
    acts = rows(ACT_SQL + "WHERE a.user_id = ? OR a.user_id IN (SELECT followee FROM follows WHERE follower=?) "
                "ORDER BY a.created_at DESC, a.id DESC LIMIT 50", u["id"], u["id"])
    return _attach_activity(acts, u)


@app.get("/api/reviews/top")
def top_reviews(request: Request):
    """高品質且無劇透的短評：依「狂推」數排序，推播到首頁。"""
    acts = rows(ACT_SQL + "WHERE a.kind='review' AND r.spoiler=0 ORDER BY "
                "(SELECT COUNT(*) FROM reactions x WHERE x.activity_id=a.id AND x.emoji='hype') DESC, "
                "a.created_at DESC LIMIT 6")
    return _attach_activity(acts, current_user(request))


@app.delete("/api/reviews/{rid}")
def delete_review(rid: int, u=Depends(require_user)):
    """刪除自己的短評（動態牆上的對應動態與互動會一起刪除）。"""
    r = one("SELECT user_id FROM reviews WHERE id=?", rid)
    if not r:
        raise HTTPException(404, "找不到短評")
    if r["user_id"] != u["id"]:
        raise HTTPException(403, "只能刪除自己的短評")
    conn.execute("DELETE FROM reactions WHERE activity_id IN (SELECT id FROM activities WHERE review_id=?)", (rid,))
    conn.execute("DELETE FROM activities WHERE review_id=?", (rid,))
    conn.execute("DELETE FROM reviews WHERE id=?", (rid,))
    conn.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 通知中心（移植自 A）
@app.get("/api/notifications")
def notifications(u=Depends(require_user)):
    """即時計算的通知（不另存資料表）：
       1) 追劇清單裡的作品 7 天內要下架  2) 別人對你的動態按了互動
       3) 你參與的共編片單有新留言       4) 有人用你的邀請碼加入  5) Pro 會員 7 天內到期"""
    items = []
    today = date.today()
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")

    for r in rows("SELECT t.id, t.title, w.status, a.leaving_on, p.name FROM watch w "
                  "JOIN titles t ON t.id=w.title_id JOIN availability a ON a.title_id=t.id "
                  "JOIN platforms p ON p.code=a.platform "
                  "WHERE w.user_id=? AND w.status IN ('want','watching') AND a.leaving_on IS NOT NULL "
                  "ORDER BY a.leaving_on", u["id"]):
        days = (date.fromisoformat(r["leaving_on"]) - today).days
        if 0 <= days <= 7:
            ts = (date.fromisoformat(r["leaving_on"]) - timedelta(days=7)).isoformat() + "T00:00:00+00:00"
            items.append({"kind": "leaving", "icon": "⏳", "title_id": r["id"], "created_at": ts,
                          "text": f"《{r['title']}》{days} 天後從 {r['name']} 下架，還在你的「{STATUS_LABEL[r['status']]}」清單裡"})

    for r in rows("SELECT x.emoji, x.created_at, a.title_id, t.title, a.kind, ru.display_name FROM reactions x "
                  "JOIN activities a ON a.id=x.activity_id JOIN titles t ON t.id=a.title_id "
                  "JOIN users ru ON ru.id=x.user_id "
                  "WHERE a.user_id=? AND x.user_id != ? AND x.created_at > ? ORDER BY x.created_at DESC LIMIT 20",
                  u["id"], u["id"], week_ago):
        what = "短評" if r["kind"] == "review" else "動態"
        items.append({"kind": "reaction", "icon": EMOJIS[r["emoji"]].split()[0], "title_id": r["title_id"],
                      "created_at": r["created_at"],
                      "text": f"{r['display_name']} 對你在《{r['title']}》的{what}按了「{EMOJIS[r['emoji']]}」"})

    for r in rows("SELECT c.list_id, l.name, c.body, c.created_at, cu.display_name FROM list_comments c "
                  "JOIN lists l ON l.id=c.list_id JOIN users cu ON cu.id=c.user_id "
                  "JOIN list_members m ON m.list_id=c.list_id AND m.user_id=? "
                  "WHERE c.user_id != ? AND c.created_at > ? ORDER BY c.id DESC LIMIT 10",
                  u["id"], u["id"], week_ago):
        items.append({"kind": "comment", "icon": "💬", "list_id": r["list_id"], "created_at": r["created_at"],
                      "text": f"{r['display_name']} 在片單「{r['name']}」留言：{r['body'][:40]}"})

    for r in rows("SELECT display_name, referral_rewarded, created_at FROM users "
                  "WHERE referred_by=? AND created_at > ? ORDER BY created_at DESC", u["id"], week_ago):
        reward = f"，你獲得 {REFERRAL_DAYS} 天 Pro 🎁" if r["referral_rewarded"] else "（邀請獎勵已達上限）"
        items.append({"kind": "referral", "icon": "🎉", "created_at": r["created_at"],
                      "text": f"{r['display_name']} 用你的邀請碼加入了 CineLoop{reward}"})

    if u["plan"] == "pro" and u["pro_until"]:
        secs = (datetime.fromisoformat(u["pro_until"]) - datetime.now(timezone.utc)).total_seconds()
        left = -(-int(secs) // 86400)   # 無條件進位：剛拿到 7 天 Pro 要顯示「7 天」
        if 0 <= left <= 7:
            ts = (datetime.fromisoformat(u["pro_until"]) - timedelta(days=7)).isoformat(timespec="seconds")
            items.append({"kind": "pro", "icon": "⭐", "created_at": ts,
                          "text": f"你的 Pro 會員將在 {left} 天後到期，續訂就不會中斷無廣告體驗"})

    items.sort(key=lambda x: x["created_at"], reverse=True)
    seen = u.get("notif_seen_at") or ""
    for it in items:
        it["unread"] = it["created_at"] > seen
    return {"items": items, "unread": sum(it["unread"] for it in items)}


@app.post("/api/notifications/read")
def notifications_read(u=Depends(require_user)):
    conn.execute("UPDATE users SET notif_seen_at=? WHERE id=?", (db.now(), u["id"]))
    conn.commit()
    return {"ok": True}


class ReactIn(BaseModel):
    emoji: str


@app.post("/api/activities/{aid}/react")
def react(aid: int, body: ReactIn, u=Depends(require_user)):
    if body.emoji not in EMOJIS or not one("SELECT id FROM activities WHERE id=?", aid):
        raise HTTPException(400, "互動錯誤")
    cur = one("SELECT emoji FROM reactions WHERE activity_id=? AND user_id=?", aid, u["id"])
    if cur and cur["emoji"] == body.emoji:
        conn.execute("DELETE FROM reactions WHERE activity_id=? AND user_id=?", (aid, u["id"]))
    else:
        conn.execute("INSERT OR REPLACE INTO reactions (activity_id, user_id, emoji, created_at) VALUES (?,?,?,?)",
                     (aid, u["id"], body.emoji, db.now()))
    conn.commit()
    return {"ok": True}


@app.get("/api/users")
def find_users(q: str = "", u=Depends(require_user)):
    like = f"%{q}%"
    res = rows("SELECT id, username, display_name, avatar FROM users WHERE id != ? AND "
               "(username LIKE ? OR display_name LIKE ?) ORDER BY username LIMIT 20", u["id"], like, like)
    following = {r["followee"] for r in rows("SELECT followee FROM follows WHERE follower=?", u["id"])}
    for r in res:
        r["following"] = r["id"] in following
    return res


@app.post("/api/users/{username}/follow")
def toggle_follow(username: str, u=Depends(require_user)):
    other = one("SELECT id FROM users WHERE username=?", username)
    if not other or other["id"] == u["id"]:
        raise HTTPException(400, "無法追蹤")
    if one("SELECT 1 FROM follows WHERE follower=? AND followee=?", u["id"], other["id"]):
        conn.execute("DELETE FROM follows WHERE follower=? AND followee=?", (u["id"], other["id"]))
        following = False
    else:
        conn.execute("INSERT INTO follows VALUES (?,?)", (u["id"], other["id"]))
        following = True
    conn.commit()
    return {"following": following}


# ---------------------------------------------------------------- 推薦演算法
@app.get("/api/recommendations")
def recommendations(u=Depends(require_user)):
    """1) 協同過濾：找出片單重疊最多（Jaccard）的使用者，推薦他們看完/在追而你還沒看過的作品
       2) 好友圈熱度：最近 7 天好友動態中被討論最多的作品"""
    mine = {r["title_id"] for r in rows("SELECT title_id FROM watch WHERE user_id=?", u["id"])}
    by_user = defaultdict(set)
    for r in rows("SELECT user_id, title_id FROM watch WHERE user_id != ? AND status IN ('done','watching')", u["id"]):
        by_user[r["user_id"]].add(r["title_id"])
    scores = Counter()
    for other, titles in by_user.items():
        inter = len(mine & titles)
        union = len(mine | titles) or 1
        sim = inter / union if mine else 0.1
        for t in titles - mine:
            scores[t] += sim + 0.05
    cf_ids = [t for t, _ in scores.most_common(6)]

    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
    trend = rows("SELECT a.title_id, COUNT(*) n FROM activities a "
                 "WHERE a.created_at > ? AND a.user_id IN (SELECT followee FROM follows WHERE follower=?) "
                 "GROUP BY a.title_id ORDER BY n DESC LIMIT 6", since, u["id"])

    def fetch(ids):
        if not ids:
            return []
        q = ",".join("?" * len(ids))
        got = {t["id"]: t for t in rows(f"SELECT * FROM titles WHERE id IN ({q})", *ids)}
        return enrich([got[i] for i in ids if i in got], u)

    if not cf_ids:  # 冷啟動：推薦最多人完食的作品
        cf_ids = [r["title_id"] for r in rows(
            "SELECT title_id, COUNT(*) n FROM watch WHERE status='done' GROUP BY title_id ORDER BY n DESC LIMIT 6")]
    trending = fetch([r["title_id"] for r in trend])
    for t, r in zip(trending, trend):
        t["buzz"] = r["n"]
    return {"for_you": fetch(cf_ids), "friends_trending": trending}


# ---------------------------------------------------------------- 共同編輯片單
def _member(list_id, user_id):
    if not one("SELECT 1 FROM list_members WHERE list_id=? AND user_id=?", list_id, user_id):
        raise HTTPException(403, "你不是這個片單的成員")


class ListIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@app.get("/api/lists")
def my_lists(u=Depends(require_user)):
    return rows("SELECT l.id, l.name, (SELECT COUNT(*) FROM list_items i WHERE i.list_id=l.id) items, "
                "(SELECT COUNT(*) FROM list_members m WHERE m.list_id=l.id) members "
                "FROM lists l JOIN list_members m ON m.list_id=l.id WHERE m.user_id=? ORDER BY l.id DESC", u["id"])


@app.post("/api/lists")
def create_list(body: ListIn, u=Depends(require_user)):
    lid = conn.execute("INSERT INTO lists (name, owner_id, created_at) VALUES (?,?,?)",
                       (body.name.strip(), u["id"], db.now())).lastrowid
    conn.execute("INSERT INTO list_members VALUES (?,?)", (lid, u["id"]))
    conn.commit()
    return {"id": lid}


@app.get("/api/lists/{lid}")
def get_list(lid: int, u=Depends(require_user)):
    _member(lid, u["id"])
    l = one("SELECT * FROM lists WHERE id=?", lid)
    l["members"] = rows("SELECT u.username, u.display_name, u.avatar FROM list_members m "
                        "JOIN users u ON u.id=m.user_id WHERE m.list_id=?", lid)
    items = rows("SELECT t.*, u.display_name AS added_by_name, "
                 "(SELECT COUNT(*) FROM list_votes v WHERE v.list_id=i.list_id AND v.title_id=i.title_id) votes, "
                 "EXISTS(SELECT 1 FROM list_votes v WHERE v.list_id=i.list_id AND v.title_id=i.title_id AND v.user_id=?) my_vote "
                 "FROM list_items i JOIN titles t ON t.id=i.title_id "
                 "LEFT JOIN users u ON u.id=i.added_by WHERE i.list_id=? ORDER BY i.created_at", u["id"], lid)
    l["items"] = enrich(items, u)
    l["comments"] = rows("SELECT c.body, c.created_at, u.display_name, u.avatar FROM list_comments c "
                         "JOIN users u ON u.id=c.user_id WHERE c.list_id=? ORDER BY c.id", lid)
    return l


@app.post("/api/lists/{lid}/items/{tid}/vote")
def vote(lid: int, tid: int, u=Depends(require_user)):
    """揪團投票：每人每部片一票，再按一次取消。"""
    _member(lid, u["id"])
    if not one("SELECT 1 FROM list_items WHERE list_id=? AND title_id=?", lid, tid):
        raise HTTPException(404, "片單裡沒有這部作品")
    if one("SELECT 1 FROM list_votes WHERE list_id=? AND title_id=? AND user_id=?", lid, tid, u["id"]):
        conn.execute("DELETE FROM list_votes WHERE list_id=? AND title_id=? AND user_id=?", (lid, tid, u["id"]))
    else:
        conn.execute("INSERT INTO list_votes VALUES (?,?,?)", (lid, tid, u["id"]))
    conn.commit()
    return {"ok": True}


class WatchDateIn(BaseModel):
    watch_date: Optional[str] = Field(default=None, max_length=25)   # 例如 2026-12-31T21:00；空值 = 取消


@app.put("/api/lists/{lid}/date")
def set_watch_date(lid: int, body: WatchDateIn, u=Depends(require_user)):
    _member(lid, u["id"])
    d = (body.watch_date or "").strip() or None
    if d:
        try:
            datetime.fromisoformat(d)
        except ValueError:
            raise HTTPException(400, "日期格式不正確")
    conn.execute("UPDATE lists SET watch_date=? WHERE id=?", (d, lid))
    conn.commit()
    return {"ok": True}


@app.post("/api/lists/{lid}/share")
def share_list(lid: int, u=Depends(require_user)):
    """產生公開分享連結（沒登入的人也能看，但不能編輯）。"""
    _member(lid, u["id"])
    l = one("SELECT share_token FROM lists WHERE id=?", lid)
    token = l["share_token"] or secrets.token_urlsafe(9)
    conn.execute("UPDATE lists SET share_token=? WHERE id=?", (token, lid))
    conn.commit()
    return {"token": token}


@app.delete("/api/lists/{lid}/share")
def unshare_list(lid: int, u=Depends(require_user)):
    _member(lid, u["id"])
    conn.execute("UPDATE lists SET share_token=NULL WHERE id=?", (lid,))
    conn.commit()
    return {"ok": True}


@app.get("/api/shared/{token}")
def shared_list(token: str, request: Request):
    l = one("SELECT id, name, watch_date FROM lists WHERE share_token=?", token) if token else None
    if not l:
        raise HTTPException(404, "這個分享連結已失效")
    l["members"] = rows("SELECT u.username, u.display_name, u.avatar FROM list_members m "
                        "JOIN users u ON u.id=m.user_id WHERE m.list_id=?", l["id"])
    items = rows("SELECT t.*, (SELECT COUNT(*) FROM list_votes v WHERE v.list_id=i.list_id AND v.title_id=i.title_id) votes "
                 "FROM list_items i JOIN titles t ON t.id=i.title_id WHERE i.list_id=? ORDER BY votes DESC, i.created_at",
                 l["id"])
    l["items"] = enrich(items, current_user(request))
    del l["id"]
    return l


@app.get("/s/{token}", include_in_schema=False)
def share_preview(token: str, request: Request):
    """給 LINE、Facebook 抓預覽用的分享頁：有標題、說明、海報（Open Graph），人打開會自動轉到片單頁。
    注意：如果開了私人展示模式（SITE_ACCESS_KEY），LINE 抓不到預覽，但收到連結的人照樣能用通行連結進來。"""
    import html as _html
    from fastapi.responses import HTMLResponse
    l = one("SELECT id, name, watch_date FROM lists WHERE share_token=?", token) if token else None
    if not l:
        return HTMLResponse("<!DOCTYPE html><meta charset='utf-8'><p>這個分享連結已失效。</p><a href='/'>回 CineLoop 首頁</a>",
                            status_code=404)
    items = rows("SELECT t.title, t.poster FROM list_items i JOIN titles t ON t.id=i.title_id WHERE i.list_id=? "
                 "ORDER BY (SELECT COUNT(*) FROM list_votes v WHERE v.list_id=i.list_id AND v.title_id=i.title_id) DESC, "
                 "i.created_at", l["id"])
    e = _html.escape
    names = "、".join(f"《{t['title']}》" for t in items[:4]) + ("⋯⋯" if len(items) > 4 else "")
    desc = (f"共 {len(items)} 部：{names}" if items else "一份還在建立中的片單") + \
           (f"｜約好 {l['watch_date'].replace('T', ' ')[:16]} 一起看" if l["watch_date"] else "")
    poster = next((t["poster"] for t in items if t["poster"]), None)
    img = f"{tmdb.IMG}w500{poster}" if poster else None   # LINE／Facebook 不支援 SVG，沒有海報就不放圖
    target = f"/#/shared/{token}"
    title = f"片單「{l['name']}」｜CineLoop 影聚"
    return HTMLResponse(f"""<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(title)}</title>
<meta name="robots" content="noindex, nofollow">
<meta property="og:type" content="website"><meta property="og:site_name" content="CineLoop 影聚">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(str(request.url))}">{f'<meta property="og:image" content="{e(img)}">' if img else ""}
<meta name="twitter:card" content="summary_large_image">
<meta http-equiv="refresh" content="0; url={e(target)}"></head>
<body><p><a href="{e(target)}">前往 CineLoop 查看片單「{e(l['name'])}」</a></p></body></html>""")


@app.get("/api/profile/{username}")
def profile(username: str, request: Request):
    """個人公開頁：追劇紀錄、徽章、短評（劇透短評維持遮罩）。"""
    p = one("SELECT * FROM users WHERE username=?", username.lower())
    if not p:
        raise HTTPException(404, "找不到這位使用者")
    me_ = current_user(request)
    titles = rows("SELECT t.*, w.status AS their_status FROM watch w JOIN titles t ON t.id=w.title_id "
                  "WHERE w.user_id=? ORDER BY w.updated_at DESC", p["id"])
    enrich(titles, me_)
    return {
        "user": public_user(p),
        "is_pro": p["plan"] == "pro",
        "joined": p["created_at"][:10],
        "followers": one("SELECT COUNT(*) n FROM follows WHERE followee=?", p["id"])["n"],
        "following_count": one("SELECT COUNT(*) n FROM follows WHERE follower=?", p["id"])["n"],
        "i_follow": bool(me_ and one("SELECT 1 FROM follows WHERE follower=? AND followee=?", me_["id"], p["id"])),
        "is_me": bool(me_ and me_["id"] == p["id"]),
        "titles": titles,
        "badges": [b for b in badges(p["id"]) if b["earned"]],
        "reviews": rows("SELECT r.body, r.spoiler, r.created_at, t.id title_id, t.title FROM reviews r "
                        "JOIN titles t ON t.id=r.title_id WHERE r.user_id=? ORDER BY r.created_at DESC LIMIT 20", p["id"]),
    }


# ---------------------------------------------------------------- 最省訂閱組合計算
def plan_savings(title_ids: list[int], owned: set[str], budget: Optional[int] = None) -> dict:
    """找出能看完所有想看作品、每月花費最少的訂閱組合。
    每部片可以：被某個訂閱平台涵蓋，或單次租借（取最便宜的租借價）。院線片另外列出、不計入。
    平台只有 7 個，所以直接試遍 2^7 = 128 種組合，保證找到最便宜的解。"""
    plats = {p["code"]: p for p in rows("SELECT * FROM platforms WHERE code != 'cinema'")}
    avail = defaultdict(list)
    if title_ids:
        q = ",".join("?" * len(title_ids))
        for a in rows(f"SELECT * FROM availability WHERE title_id IN ({q})", *title_ids):
            avail[a["title_id"]].append(a)
    titles = {t["id"]: t for t in rows(
        f"SELECT id, title, hue, poster FROM titles WHERE id IN ({','.join('?' * len(title_ids))})", *title_ids)} if title_ids else {}

    watchable, cinema_only, unavailable = [], [], []
    for tid in title_ids:
        subs = {a["platform"] for a in avail[tid] if a["access"] == "sub" and a["platform"] in plats}
        rents = [a for a in avail[tid] if a["access"] == "rent"]
        if subs or rents:
            watchable.append((tid, subs, min(rents, key=lambda a: a["price"]) if rents else None))
        elif any(a["access"] == "cinema" for a in avail[tid]):
            cinema_only.append(titles[tid])
        else:
            unavailable.append(titles[tid])

    def cost_of(combo: set[str], allow_missing=False):
        total, how, missing = sum(plats[c]["price"] for c in combo), [], 0
        for tid, subs, rent in watchable:
            covered = subs & combo
            if covered:
                how.append({"title_id": tid, "via": sorted(covered)[0], "kind": "sub", "price": 0})
            elif rent:
                total += rent["price"]
                how.append({"title_id": tid, "via": rent["platform"], "kind": "rent", "price": rent["price"]})
            elif allow_missing:
                missing += 1
            else:
                return None, None
        return (total, how, missing) if allow_missing else (total, how)

    codes = sorted({c for _, subs, _ in watchable for c in subs})   # 只考慮有用的平台
    best = None
    for mask in range(1 << len(codes)):
        combo = {codes[i] for i in range(len(codes)) if mask >> i & 1}
        total, how = cost_of(combo)
        if total is not None and (best is None or (total, len(combo)) < (best[0], len(best[1]))):
            best = (total, combo, how)
    total, combo, how = best if best else (0, set(), [])
    # 維持現在的訂閱：這些平台的月費 + 看不到的片改用租借；租不到的算「看不到」
    current, _, current_missing = cost_of({c for c in owned if c in plats}, allow_missing=True)
    for h in how:
        h["title"] = titles[h["title_id"]]["title"]
        h["platform_name"] = plats[h["via"]]["name"] if h["via"] in plats else h["via"]
    return {
        "titles": len(title_ids),
        "best_platforms": [{"code": c, "name": plats[c]["name"], "price": plats[c]["price"], "color": plats[c]["color"],
                            "owned": c in owned} for c in sorted(combo, key=lambda c: -plats[c]["price"])],
        "best_cost": total,
        "rent_cost": sum(h["price"] for h in how),
        "current_cost": current,
        "current_missing": current_missing,
        "save": current - total,
        "cancel": [plats[c]["name"] for c in owned if c in plats and c not in combo],
        "add": [plats[c]["name"] for c in combo if c not in owned],
        "how": how,
        "cinema_only": cinema_only,
        "unavailable": unavailable,
        "rotation": _rotation(how, plats, titles),
        "budget": _budget_plan(budget, watchable, codes, plats, titles) if budget is not None else None,
    }


def _rotation(how: list[dict], plats: dict, titles: dict) -> dict:
    """輪流訂閱：一個月只訂一個平台、看完再換下一個（片多的平台先看）。
    跟「同時訂好幾個月」比，總花費一樣是每個平台一個月，但不會同時付好幾家的月費。"""
    groups = defaultdict(list)
    for h in how:
        if h["kind"] == "sub":
            groups[h["via"]].append(titles[h["title_id"]]["title"])
    order = sorted(groups.items(), key=lambda kv: (-len(kv[1]), plats[kv[0]]["price"]))
    months = [{"month": i + 1, "code": c, "name": plats[c]["name"], "price": plats[c]["price"], "titles": ts}
              for i, (c, ts) in enumerate(order)]
    rotation_cost = sum(m["price"] for m in months)
    together_cost = rotation_cost * len(months)   # 同時訂、而且一樣要花這麼多個月才看得完
    return {"months": months, "rotation_cost": rotation_cost, "together_cost": together_cost,
            "saved": together_cost - rotation_cost}


def _budget_plan(budget: int, watchable: list, codes: list[str], plats: dict, titles: dict) -> dict:
    """預算模式：每月不超過 budget 元，最多能看幾部（同樣部數選比較便宜的）。剩下的錢從最便宜的租借補。"""
    best = None
    for mask in range(1 << len(codes)):
        combo = {codes[i] for i in range(len(codes)) if mask >> i & 1}
        cost = sum(plats[c]["price"] for c in combo)
        if cost > budget:
            continue
        seen, rent_cost, rented = [], 0, []
        left = []
        for tid, subs, rent in watchable:
            if subs & combo:
                seen.append(tid)
            elif rent:
                left.append((rent["price"], tid, rent["platform"]))
        for price, tid, plat in sorted(left):
            if cost + rent_cost + price <= budget:
                rent_cost += price
                seen.append(tid)
                rented.append({"title": titles[tid]["title"], "price": price,
                               "platform_name": plats[plat]["name"] if plat in plats else plat})
        key = (-len(seen), cost + rent_cost, len(combo))
        if best is None or key < best[0]:
            best = (key, combo, cost, rent_cost, seen, rented)
    _, combo, cost, rent_cost, seen, rented = best
    return {"limit": budget, "cost": cost + rent_cost, "count": len(seen), "of": len(watchable),
            "platforms": [{"code": c, "name": plats[c]["name"], "price": plats[c]["price"]}
                          for c in sorted(combo, key=lambda c: -plats[c]["price"])],
            "rented": rented,
            "missing": [titles[tid]["title"] for tid, _, _ in watchable if tid not in seen]}


@app.get("/api/savings")
def savings(u=Depends(require_user), list_id: Optional[int] = None, budget: Optional[int] = None):
    """最省訂閱組合。預設算「準備開追／追劇中」；帶 list_id 就改算那份片單；帶 budget 會多算預算模式。"""
    if budget is not None and not 0 <= budget <= 100000:
        raise HTTPException(400, "預算請填 0～100000")
    if list_id:
        _member(list_id, u["id"])
        ids = [r["title_id"] for r in rows("SELECT title_id FROM list_items WHERE list_id=? ORDER BY created_at", list_id)]
    else:
        ids = [r["title_id"] for r in rows("SELECT title_id FROM watch WHERE user_id=? AND status IN ('want','watching')", u["id"])]
    owned = {r["platform"] for r in rows("SELECT platform FROM user_platforms WHERE user_id=?", u["id"])}
    res = plan_savings(ids, owned, budget)
    res["lists"] = rows("SELECT l.id, l.name, (SELECT COUNT(*) FROM list_items i WHERE i.list_id=l.id) items "
                        "FROM lists l JOIN list_members m ON m.list_id=l.id WHERE m.user_id=? ORDER BY l.id DESC", u["id"])
    res["source"] = {"list_id": list_id, "name": one("SELECT name FROM lists WHERE id=?", list_id)["name"] if list_id else None}
    return res


# ---------------------------------------------------------------- 搜尋頁：官方篩選條件 × 社群情境標籤
# 官方篩選條件的 4 類（同一類多選＝聯集，不同類之間＝交集）
KIND_GROUPS = {"電影": {"電影"}, "影集": {"影集"}, "紀錄片": {"紀錄片"}, "綜藝／實境": {"實境節目", "綜藝"}}
REGIONS = ["台灣", "香港", "日本", "韓國", "歐美"]
GENRE_GROUPS = {   # 10 大類型：一部片可屬於多類
    "動作／冒險": {"動作", "冒險"},
    "犯罪／懸疑": {"犯罪", "警匪", "推理", "懸疑"},
    "科幻／奇幻": {"科幻", "奇幻", "怪獸", "賽博龐克"},
    "劇情": {"劇情"},
    "家庭": {"家庭"},
    "紀實／傳記": {"紀錄片", "傳記", "運動", "攝影"},
    "喜劇": {"喜劇"},
    "動畫": {"動畫"},
    "恐怖／驚悚": {"恐怖", "驚悚"},
    "愛情": {"愛情", "浪漫"},
}
RELEASE_BUCKETS = ["近 2 週", "2 週～1 個月", "1 個月以上", "即將上映"]
FILTER_KEYS = ("kind", "region", "genre", "released")
FILTER_OPTIONS = {"kind": list(KIND_GROUPS), "region": REGIONS, "genre": list(GENRE_GROUPS), "released": RELEASE_BUCKETS}

# 情境標籤只保留「心情／情境」類：含有地區、形式、類型或作品資訊字眼的標籤不算（但不刪除，作品卡片照樣顯示）
NON_MOOD_WORDS = ("國片", "港片", "台灣", "香港", "日本", "韓", "歐美", "歐洲", "美國", "華語", "電影", "影集", "動畫",
                  "紀錄", "實境", "綜藝", "恐怖", "驚悚", "喜劇", "愛情", "科幻", "奇幻", "動作", "犯罪", "警匪", "懸疑",
                  "劇情", "家庭", "傳記", "運動", "藝術", "攝影", "怪獸", "賽博龐克", "續集", "前傳", "系列", "改編",
                  "影展", "金馬", "迪士尼", "LGBTQ")
MOOD_EXCEPTIONS = {"燒腦推理", "全家一起看"}   # 雖然含有類型字眼，但其實是在描述心情／情境


def is_mood_tag(tag: str) -> bool:
    return tag in MOOD_EXCEPTIONS or not any(w in tag for w in NON_MOOD_WORDS)


# 作品卡片上的「分類型」標籤 → 對應的官方篩選條件；對應不到的照情境標籤篩選
TAG_TO_FILTER = {
    "國片": {"region": ["台灣"]}, "港片": {"region": ["香港"]},
    "日本電影": {"region": ["日本"], "kind": ["電影"]}, "日本動畫": {"region": ["日本"], "genre": ["動畫"]},
    "韓國電影": {"region": ["韓國"], "kind": ["電影"]}, "韓綜": {"region": ["韓國"], "kind": ["綜藝／實境"]},
    "歐洲影集": {"region": ["歐美"], "kind": ["影集"]},
    "紀錄片": {"kind": ["紀錄片"]},
    "恐怖片": {"genre": ["恐怖／驚悚"]}, "喜劇": {"genre": ["喜劇"]}, "家庭": {"genre": ["家庭"]},
    "迪士尼動畫": {"genre": ["動畫"]}, "怪獸片": {"genre": ["科幻／奇幻"]}, "史詩奇幻": {"genre": ["科幻／奇幻"]},
    "賽博龐克": {"genre": ["科幻／奇幻"]}, "警匪": {"genre": ["犯罪／懸疑"]}, "犯罪": {"genre": ["犯罪／懸疑"]},
    "傳記": {"genre": ["紀實／傳記"]}, "運動": {"genre": ["紀實／傳記"]},
}


def _csv(v: str, limit: int = 10) -> list[str]:
    out = []
    for x in (v or "").split(","):
        x = x.strip()
        if x and x not in out and len(x) <= 20:
            out.append(x)
    return out[:limit]


def _release_bucket(released: Optional[str]) -> Optional[str]:
    if not released:
        return None
    today = datetime.now(timezone(timedelta(hours=8))).date()   # 以台灣時間的「今天」計算
    days = (today - date.fromisoformat(released[:10])).days
    if days < 0:
        return "即將上映"
    if days <= 14:
        return "近 2 週"
    if days <= 31:
        return "2 週～1 個月"
    return "1 個月以上"


def _browse_attrs(t: dict, tags: set) -> dict:
    sub = set((t.get("genres") or "").split(","))
    return {
        "kind": {k for k, ks in KIND_GROUPS.items() if t.get("kind") in ks},
        "region": {t["region"]} if t.get("region") else set(),
        "genre": {g for g, gs in GENRE_GROUPS.items() if gs & sub},
        "released": {_release_bucket(t.get("released"))} - {None},
        "tags": tags,
        "platforms": {a["platform"] for a in t["availability"]},
        "text": " ".join(str(t.get(k) or "") for k in ("title", "original", "cast_list", "director", "genres")).lower(),
    }


def _browse_match(a: dict, t: dict, sel: dict, skip: frozenset = frozenset()) -> bool:
    if "q" not in skip and sel["q"] and sel["q"].lower() not in a["text"]:
        return False
    if "platform" not in skip and sel["platform"] and sel["platform"] not in a["platforms"]:
        return False
    if "mine" not in skip and sel["mine"] and not t.get("watchable_now"):
        return False
    for k in FILTER_KEYS + ("tags",):
        if k not in skip and sel[k] and not (a[k] & set(sel[k])):
            return False
    return True


@app.get("/api/browse")
def browse(request: Request, q: str = "", platform: str = "", mine: bool = False, sort: str = "new",
           tags: str = "", kind: str = "", region: str = "", genre: str = "", released: str = "", tag: str = ""):
    """搜尋頁：關鍵字＋觀看方式，再加「官方篩選條件」或「社群情境標籤」其中一種。
    回傳結果、每個選項的部數（facets）、整理後的條件（selected）、0 筆時的建議（suggestions）。"""
    u = current_user(request)
    sel = {"q": q.strip()[:50], "platform": platform if platform else "", "mine": bool(mine and u),
           "tags": _csv(tags)}
    raw = {"kind": kind, "region": region, "genre": genre, "released": released}
    for k in FILTER_KEYS:
        sel[k] = [v for v in _csv(raw[k]) if v in FILTER_OPTIONS[k]]
    tag = tag.strip()[:20]
    if tag:   # 從作品卡片點標籤進來：分類型標籤換成官方篩選，其餘照情境標籤
        mapped = TAG_TO_FILTER.get(tag)
        if mapped:
            for k, vals in mapped.items():
                sel[k] += [v for v in vals if v not in sel[k]]
        elif tag not in sel["tags"]:
            sel["tags"].append(tag)
    uses_filters = any(sel[k] for k in FILTER_KEYS)
    if uses_filters and sel["tags"]:
        raise HTTPException(400, "情境標籤和篩選條件只能擇一使用")
    mode = "tags" if sel["tags"] else "filters" if uses_filters else None

    sort = sort if sort in SORTS else "new"
    args = [(datetime.now(timezone.utc) - timedelta(days=30)).isoformat(timespec="seconds")] if sort == "popular" else []
    titles = enrich(rows("SELECT t.* FROM titles t ORDER BY " + SORTS[sort], *args), u)
    tag_rows = rows("SELECT title_id, tag, COUNT(*) n FROM tags GROUP BY title_id, tag")
    by_title = defaultdict(set)
    tag_total = Counter()
    for r in tag_rows:
        by_title[r["title_id"]].add(r["tag"])
        tag_total[r["tag"]] += r["n"]
    items = [(t, _browse_attrs(t, by_title[t["id"]])) for t in titles]

    def count(s, skip, pred):
        return sum(1 for t, a in items if _browse_match(a, t, s, skip) and pred(t, a))

    results = [t for t, a in items if _browse_match(a, t, sel)]
    every = frozenset(FILTER_KEYS + ("tags",))
    facets = {
        "platform": [{"value": "", "label": "全部平台", "count": count(sel, frozenset({"platform"}), lambda t, a: True),
                      "selected": not sel["platform"]}] + [
            {"value": p["code"], "label": p["name"], "selected": sel["platform"] == p["code"],
             "count": count(sel, frozenset({"platform"}), lambda t, a, c=p["code"]: c in a["platforms"])}
            for p in rows("SELECT code, name FROM platforms ORDER BY CASE code WHEN 'cinema' THEN 0 ELSE 1 END, rowid")],
    }
    for k in FILTER_KEYS:   # 部數＝「再勾這個會找到幾部」：不受自己這類已選條件影響；選了篩選會清掉情境標籤
        facets[k] = [{"value": v, "label": v, "selected": v in sel[k],
                      "count": count(sel, frozenset({k, "tags"}), lambda t, a, k=k, v=v: v in a[k])}
                     for v in FILTER_OPTIONS[k]]
    mood = [tg for tg, _ in sorted(tag_total.items(), key=lambda x: (-x[1], x[0])) if is_mood_tag(tg)]
    shown = mood + [tg for tg in sel["tags"] if tg not in mood]   # 從卡片點進來的非情境標籤也要看得到
    facets["tags"] = [{"value": tg, "label": tg, "selected": tg in sel["tags"], "mood": tg in mood,
                       "count": count(sel, every, lambda t, a, tg=tg: tg in a["tags"])} for tg in shown]

    suggestions = []
    if not results:   # 0 筆：建議拿掉哪個條件可以找到最多
        cands = [(k, v) for k in FILTER_KEYS + ("tags",) for v in sel[k]]
        cands += [("platform", sel["platform"])] if sel["platform"] else []
        cands += [("mine", "1")] if sel["mine"] else []
        cands += [("q", sel["q"])] if sel["q"] else []
        names = {p["code"]: p["name"] for p in rows("SELECT code, name FROM platforms")}
        for k, v in cands:
            s2 = {**sel, k: [x for x in sel[k] if x != v]} if isinstance(sel[k], list) else {**sel, k: "" if k != "mine" else False}
            n = sum(1 for t, a in items if _browse_match(a, t, s2))
            if n:
                label = {"platform": names.get(v, v), "mine": "只看我的訂閱能看的", "q": f"關鍵字「{v}」"}.get(k, v)
                suggestions.append({"key": k, "value": v, "label": label, "count": n})
        suggestions.sort(key=lambda x: -x["count"])

    selected = {k: sel[k] for k in ("q", "platform", "tags") + FILTER_KEYS}
    selected.update({"mine": sel["mine"], "sort": sort})
    return {"results": results, "total": len(results), "facets": facets, "selected": selected,
            "suggestions": suggestions[:4], "mode": mode}


# ---------------------------------------------------------------- 喜好選表：推薦適合的串流平台
# 選表用的「大類別」，每一類對應片庫裡的細類型（片庫的 genres 欄位）
QUIZ_GENRES = [(code, icon, label, sorted(GENRE_GROUPS[label])) for code, icon, label in [
    ("action", "💥", "動作／冒險"), ("crime", "🔍", "犯罪／懸疑"), ("scifi", "🚀", "科幻／奇幻"),
    ("drama", "🎭", "劇情"), ("family", "🏠", "家庭"), ("docu", "🎥", "紀實／傳記"),
    ("comedy", "😂", "喜劇"), ("anime", "🎨", "動畫"), ("horror", "👻", "恐怖／驚悚"), ("romance", "💕", "愛情"),
]]
QUIZ_KINDS = {"any": "都可以", "movie": "電影", "series": "影集"}
_GENRE_MAP = {code: set(subs) for code, _, _, subs in QUIZ_GENRES}


def _kind_ok(kind: str, title_kind: str) -> bool:
    if kind == "movie":
        return title_kind in ("電影", "紀錄片")
    if kind == "series":
        return title_kind in ("影集", "實境節目", "紀錄片")
    return True


def _matched_groups(title: dict, codes: list[str]) -> list[str]:
    tg = set((title.get("genres") or "").split(","))
    return [c for c in codes if _GENRE_MAP[c] & tg]


@app.get("/api/quiz/genres")
def quiz_genres():
    """選表的類別清單，附上片庫裡各有幾部作品。"""
    titles = rows("SELECT genres FROM titles")
    out = []
    for code, icon, label, subs in QUIZ_GENRES:
        n = sum(1 for t in titles if set((t["genres"] or "").split(",")) & set(subs))
        out.append({"code": code, "icon": icon, "label": label, "count": n})
    return {"genres": out, "kinds": [{"code": k, "label": v} for k, v in QUIZ_KINDS.items()]}


class QuizIn(BaseModel):
    genres: list[str] = Field(min_length=1, max_length=len(QUIZ_GENRES))
    kind: str = "any"


def quiz_recommend(codes: list[str], kind: str, user: Optional[dict]) -> dict:
    """依喜歡的類別，計算每個串流平台有多少符合的作品，排出最適合的平台。
    只用本站片庫的真實資料：訂閱內含的作品算 1 分、要另外租借的算 0.5 分，同一部符合越多類別分數越高；
    同分時月費便宜的優先。"""
    titles = enrich(rows("SELECT * FROM titles ORDER BY released DESC, id"), user)
    plats = {p["code"]: p for p in rows("SELECT * FROM platforms WHERE code != 'cinema'")}
    owned = set()
    if user:
        owned = {r["platform"] for r in rows("SELECT platform FROM user_platforms WHERE user_id=?", user["id"])}
    stats = {c: {"score": 0.0, "titles": []} for c in plats}
    cinema = []
    for t in titles:
        groups = _matched_groups(t, codes)
        if not groups or not _kind_ok(kind, t["kind"]):
            continue
        brief = {"id": t["id"], "title": t["title"], "kind": t["kind"], "year": t["year"], "hue": t["hue"],
                 "poster": t.get("poster"), "genres": t["genres"], "released": t.get("released"),
                 "match": [label for code, _, label, _ in QUIZ_GENRES if code in groups]}
        for a in t["availability"]:
            if a["platform"] == "cinema":
                cinema.append(brief)
            elif a["platform"] in stats:
                weight = 1.0 if a["access"] == "sub" else 0.5
                stats[a["platform"]]["score"] += weight * len(groups)
                stats[a["platform"]]["titles"].append({**brief, "access": a["access"], "price": a["price"]})
    ranking = []
    for code, st in stats.items():
        p = plats[code]
        n = len(st["titles"])
        ranking.append({"code": code, "name": p["name"], "price": p["price"], "color": p["color"],
                        "score": round(st["score"], 1), "count": n, "owned": code in owned,
                        "per_title": round(p["price"] / n) if n else None, "titles": st["titles"][:6]})
    ranking.sort(key=lambda r: (-r["score"], r["price"]))
    best = next((r for r in ranking if r["score"] > 0), None)
    labels = [label for code, _, label, _ in QUIZ_GENRES if code in codes]
    if best:
        tip = (f"你喜歡的「{'、'.join(labels)}」在 {best['name']} 上有 {best['count']} 部，"
               f"月費 NT$ {best['price']}，平均每部約 NT$ {best['per_title']}。")
        if best["owned"]:
            tip += "你已經訂閱了，直接開始追吧！"
    else:
        tip = "目前串流片庫裡還沒有符合的作品，可以先看看院線新片，或多選幾個類別試試。"
    return {"genres": labels, "kind": QUIZ_KINDS[kind], "best": best["code"] if best else None, "tip": tip,
            "ranking": ranking, "cinema": cinema[:6], "catalog_size": len(titles)}


@app.post("/api/quiz/recommend")
def quiz(body: QuizIn, request: Request):
    """登入或未登入都能用；有登入的話會記住這次的選擇。"""
    codes = [c for c in dict.fromkeys(body.genres) if c in _GENRE_MAP]   # 去重、忽略不認識的類別
    if not codes:
        raise HTTPException(400, "請至少選一個類別")
    kind = body.kind if body.kind in QUIZ_KINDS else "any"
    u = current_user(request)
    if u:
        conn.execute("INSERT OR REPLACE INTO user_prefs (user_id, genres, kind, updated_at) VALUES (?,?,?,?)",
                     (u["id"], ",".join(codes), kind, db.now()))
        conn.commit()
    return quiz_recommend(codes, kind, u)


@app.get("/api/me/prefs")
def my_prefs(u=Depends(require_user)):
    p = one("SELECT genres, kind, updated_at FROM user_prefs WHERE user_id=?", u["id"])
    if not p:
        return {"prefs": None}
    return {"prefs": {"genres": p["genres"].split(","), "kind": p["kind"], "updated_at": p["updated_at"]}}


class ListItemIn(BaseModel):
    title_id: int


@app.post("/api/lists/{lid}/items")
def add_list_item(lid: int, body: ListItemIn, u=Depends(require_user)):
    _member(lid, u["id"])
    if not one("SELECT id FROM titles WHERE id=?", body.title_id):
        raise HTTPException(404, "找不到作品")
    conn.execute("INSERT OR IGNORE INTO list_items VALUES (?,?,?,?)", (lid, body.title_id, u["id"], db.now()))
    conn.commit()
    return {"ok": True}


@app.delete("/api/lists/{lid}/items/{tid}")
def remove_list_item(lid: int, tid: int, u=Depends(require_user)):
    _member(lid, u["id"])
    conn.execute("DELETE FROM list_items WHERE list_id=? AND title_id=?", (lid, tid))
    conn.commit()
    return {"ok": True}


class MemberIn(BaseModel):
    username: str


@app.post("/api/lists/{lid}/members")
def invite(lid: int, body: MemberIn, u=Depends(require_user)):
    _member(lid, u["id"])
    other = one("SELECT id FROM users WHERE username=?", body.username.lower().lstrip("@"))
    if not other:
        raise HTTPException(404, "找不到這位使用者")
    conn.execute("INSERT OR IGNORE INTO list_members VALUES (?,?)", (lid, other["id"]))
    conn.commit()
    return {"ok": True}


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=200)


@app.post("/api/lists/{lid}/comments")
def comment(lid: int, body: CommentIn, u=Depends(require_user)):
    _member(lid, u["id"])
    conn.execute("INSERT INTO list_comments (list_id, user_id, body, created_at) VALUES (?,?,?,?)",
                 (lid, u["id"], body.body.strip(), db.now()))
    conn.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 觀影總結圖卡 & 成就徽章
def badges(uid: int) -> list[dict]:
    done = rows("SELECT t.genres FROM watch w JOIN titles t ON t.id=w.title_id WHERE w.user_id=? AND w.status='done'", uid)
    n_reviews = one("SELECT COUNT(*) n FROM reviews WHERE user_id=?", uid)["n"]
    n_following = one("SELECT COUNT(*) n FROM follows WHERE follower=?", uid)["n"]
    n_list_items = one("SELECT COUNT(*) n FROM list_items WHERE added_by=?", uid)["n"]
    suspense = sum(1 for d in done if re.search("懸疑|犯罪|推理|驚悚", d["genres"] or ""))
    defs = [
        ("🦉", "熬夜追劇王", "完食 5 部作品", len(done) >= 5),
        ("🔍", "懸疑達人", "完食 3 部懸疑／犯罪類作品", suspense >= 3),
        ("✍️", "毒舌影評人", "發表 3 則短評", n_reviews >= 3),
        ("📋", "片單策展人", "在共編片單加入 3 部作品", n_list_items >= 3),
        ("🦋", "社交蝴蝶", "追蹤 2 位以上好友", n_following >= 2),
    ]
    return [{"icon": i, "name": n, "rule": r, "earned": e} for i, n, r, e in defs]


@app.get("/api/summary")
def summary(u=Depends(require_user)):
    done = rows("SELECT t.title, t.genres, t.minutes, t.hue FROM watch w JOIN titles t ON t.id=w.title_id "
                "WHERE w.user_id=? AND w.status='done' ORDER BY w.updated_at DESC", u["id"])
    genres = Counter(g for d in done for g in (d["genres"] or "").split(",") if g)
    tag_rows = rows("SELECT g.tag, COUNT(*) n FROM watch w JOIN tags g ON g.title_id=w.title_id "
                    "WHERE w.user_id=? AND w.status='done' GROUP BY g.tag ORDER BY n DESC LIMIT 3", u["id"])
    return {
        "user": public_user(u),
        "year": date.today().year,
        "done_count": len(done),
        "hours": round(sum(d["minutes"] or 0 for d in done) / 60),
        "top_genres": genres.most_common(3),
        "top_tags": [r["tag"] for r in tag_rows],
        "top_titles": [{"title": d["title"], "hue": d["hue"]} for d in done[:10]],
        "reviews": one("SELECT COUNT(*) n FROM reviews WHERE user_id=?", u["id"])["n"],
        "badges": [b for b in badges(u["id"]) if b["earned"]],
    }


# ---------------------------------------------------------------- 商業模式：會員訂閱（電子商務）
@app.get("/api/plans")
def plans():
    return [{"code": k, **v} for k, v in PLANS.items()]


REFUND_DAYS = 7   # 付款後 7 天內可以申請退款


def apply_coupon(code: str, plan_code: str, u: dict) -> dict:
    """檢查優惠碼並計算折扣，回傳 {code, description, discount, amount}；不合格就丟出 400。"""
    plan = PLANS[plan_code]
    c = one("SELECT * FROM coupons WHERE code=?", code.strip().upper())
    if not c or not c["active"]:
        raise HTTPException(400, "優惠碼不存在或已停用")
    if c["expires_at"] and c["expires_at"] < db.now():
        raise HTTPException(400, "優惠碼已過期")
    if c["max_uses"] is not None and c["used"] >= c["max_uses"]:
        raise HTTPException(400, "優惠碼已經被用完了")
    if c["first_order_only"] and one("SELECT 1 FROM orders WHERE user_id=? AND status='paid'", u["id"]):
        raise HTTPException(400, "這個優惠碼限首次訂閱使用")
    if one("SELECT 1 FROM orders WHERE user_id=? AND coupon=? AND status='paid'", u["id"], c["code"]):
        raise HTTPException(400, "你已經用過這個優惠碼了")
    if c["kind"] == "percent":
        discount = round(plan["amount"] * c["value"] / 100)
    else:
        discount = c["value"]
    discount = max(0, min(discount, plan["amount"] - 1))   # 至少付 1 元，避免 0 元訂單
    return {"code": c["code"], "description": c["description"], "discount": discount,
            "amount": plan["amount"] - discount}


@app.get("/api/coupons/check")
def check_coupon(code: str, plan: str, u=Depends(require_user)):
    if plan not in PLANS:
        raise HTTPException(400, "方案不存在")
    return apply_coupon(code, plan, u)


class OrderIn(BaseModel):
    plan: str
    coupon: Optional[str] = Field(default=None, max_length=30)


@app.post("/api/orders")
def create_order(body: OrderIn, u=Depends(require_user)):
    plan = PLANS.get(body.plan)
    if not plan:
        raise HTTPException(400, "方案不存在")
    c = apply_coupon(body.coupon, body.plan, u) if body.coupon and body.coupon.strip() else None
    amount = c["amount"] if c else plan["amount"]
    order_no = "CL" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(2).upper()
    conn.execute("INSERT INTO orders (order_no, user_id, plan, amount, original_amount, discount, coupon, status, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?)",
                 (order_no, u["id"], body.plan, amount, plan["amount"], c["discount"] if c else 0,
                  c["code"] if c else None, "pending", db.now()))
    conn.commit()
    return {"order_no": order_no, "amount": amount, "original_amount": plan["amount"],
            "discount": c["discount"] if c else 0, "coupon": c, "plan_name": plan["name"],
            "payment": gateway.create_payment(order_no, amount)}


class PayIn(BaseModel):
    card: str = Field(min_length=12, max_length=23)   # 只用於模擬，不會儲存


@app.post("/api/orders/{order_no}/pay")
def pay(order_no: str, body: PayIn, u=Depends(require_user)):
    o = one("SELECT * FROM orders WHERE order_no=? AND user_id=?", order_no, u["id"])
    if not o:
        raise HTTPException(404, "訂單不存在")
    if o["status"] != "pending":
        raise HTTPException(400, "訂單狀態不可付款")
    if o["coupon"]:   # 付款當下再檢查一次優惠碼（避免同時開兩張單重複使用）
        apply_coupon(o["coupon"], o["plan"], u)
    ok, ref = gateway.charge(order_no, o["amount"], body.card)
    if not ok:
        raise HTTPException(402, ref)
    until = extend_pro(u["id"], PLANS[o["plan"]]["days"])
    invoice = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(2)) + "-" + \
        "".join(secrets.choice("0123456789") for _ in range(8))
    conn.execute("UPDATE orders SET status='paid', payment_ref=?, paid_at=?, invoice_no=? WHERE id=?",
                 (ref, db.now(), invoice, o["id"]))
    if o["coupon"]:
        conn.execute("UPDATE coupons SET used = used + 1 WHERE code=?", (o["coupon"],))
    conn.commit()
    return {"ok": True, "pro_until": until, "payment_ref": ref, "invoice_no": invoice}


def _order_view(o: dict) -> dict:
    o = dict(o)
    o["plan_name"] = PLANS.get(o["plan"], {}).get("name", o["plan"])
    o["days"] = PLANS.get(o["plan"], {}).get("days")
    deadline = None
    if o["paid_at"]:
        deadline = (datetime.fromisoformat(o["paid_at"]) + timedelta(days=REFUND_DAYS)).isoformat(timespec="seconds")
    o["refund_deadline"] = deadline
    o["can_refund"] = bool(o["status"] == "paid" and not o["refund_status"] and deadline and deadline > db.now())
    o["tax"] = round(o["amount"] - o["amount"] / 1.05)   # 內含 5% 營業稅
    return o


@app.get("/api/orders/{order_no}")
def order_detail(order_no: str, u=Depends(require_user)):
    o = one("SELECT * FROM orders WHERE order_no=? AND user_id=?", order_no, u["id"])
    if not o:
        raise HTTPException(404, "訂單不存在")
    v = _order_view(o)
    v["buyer"] = {"display_name": u["display_name"], "email": u["email"]}
    return v


class RefundIn(BaseModel):
    reason: str = Field(min_length=2, max_length=200)


@app.post("/api/orders/{order_no}/refund")
def request_refund(order_no: str, body: RefundIn, u=Depends(require_user)):
    o = one("SELECT * FROM orders WHERE order_no=? AND user_id=?", order_no, u["id"])
    if not o:
        raise HTTPException(404, "訂單不存在")
    if not _order_view(o)["can_refund"]:
        raise HTTPException(400, f"這筆訂單無法申請退款（只有付款後 {REFUND_DAYS} 天內、尚未申請過的訂單可以）")
    conn.execute("UPDATE orders SET refund_status='requested', refund_reason=?, refund_at=? WHERE id=?",
                 (body.reason.strip(), db.now(), o["id"]))
    conn.commit()
    return {"ok": True}


@app.get("/api/orders")
def my_orders(u=Depends(require_user)):
    return [_order_view(o) for o in rows("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", u["id"])]


@app.post("/api/subscription/cancel")
def cancel(u=Depends(require_user)):
    """取消自動續訂：示範版直接到期日後恢復免費（本示範沒有自動扣款）。"""
    return {"ok": True, "message": f"已取消續訂，Pro 權益保留到 {u['pro_until'] or '—'}"}


@app.get("/api/pro/report")
def taste_report(u=Depends(require_user)):
    """Pro 專屬：深度觀影品味分析報告。"""
    if u["plan"] != "pro":
        raise HTTPException(402, "此功能為 Pro 會員專屬")
    data = rows("SELECT w.status, t.genres, t.director, t.kind, t.year FROM watch w JOIN titles t ON t.id=w.title_id "
                "WHERE w.user_id=?", u["id"])
    genres = Counter(g for d in data for g in (d["genres"] or "").split(",") if g)
    directors = Counter(d["director"] for d in data if d["director"])
    kinds = Counter(d["kind"] for d in data)
    done = sum(1 for d in data if d["status"] == "done")
    finish_rate = round(done / len(data) * 100) if data else 0
    top = genres.most_common(1)[0][0] if genres else None
    persona = {
        "懸疑": "推理偵探型", "犯罪": "黑色電影鑑賞家", "驚悚": "腎上腺素收藏家", "科幻": "未來主義者",
        "喜劇": "快樂充電型", "溫馨": "療癒系收集者", "愛情": "浪漫主義者", "劇情": "人性觀察家",
    }.get(top, "全方位雜食派")
    return {"persona": persona, "genres": genres.most_common(6), "directors": directors.most_common(3),
            "kinds": dict(kinds), "finish_rate": finish_rate, "total": len(data)}


@app.get("/api/ad")
def sponsored(request: Request):
    """精準廣告：免費會員依觀影類型推播；Pro 會員不顯示廣告。"""
    u = current_user(request)
    if u and u["plan"] == "pro":
        return None
    genre = None
    if u:
        g = rows("SELECT t.genres FROM watch w JOIN titles t ON t.id=w.title_id WHERE w.user_id=?", u["id"])
        c = Counter(x for r in g for x in (r["genres"] or "").split(",") if x)
        genre = c.most_common(1)[0][0] if c else None
    t = one("SELECT * FROM titles WHERE genres LIKE ? ORDER BY RANDOM() LIMIT 1", f"%{genre or ''}%")
    return {"title_id": t["id"], "title": t["title"], "hue": t["hue"], "poster": t["poster"],
            "text": f"喜歡{genre}嗎？推薦你看《{t['title']}》" if genre else f"本週推薦：《{t['title']}》"}


@app.get("/go/{tid}/{platform}")
def go(tid: int, platform: str, request: Request):
    """導流分潤（CPA）：記錄點擊後轉址到串流平台。正式版可在網址加上聯盟追蹤參數。"""
    p = one("SELECT url FROM platforms WHERE code=?", platform)
    if not p or not one("SELECT id FROM titles WHERE id=?", tid):
        raise HTTPException(404)
    u = current_user(request)
    conn.execute("INSERT INTO clicks (user_id, title_id, platform, created_at) VALUES (?,?,?,?)",
                 (u["id"] if u else None, tid, platform, db.now()))
    conn.commit()
    return RedirectResponse(p["url"], status_code=302)


# ---------------------------------------------------------------- 管理員後台
# 密碼「不寫在程式碼裡」：部署時在 Render 的 Environment 設定 ADMIN_PASSWORD。
# 沒設定的話，後台會整個關閉。
import hmac  # noqa: E402

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
ADMIN_COOKIE = "cineloop_admin"
_admin_sessions: dict[str, float] = {}   # token -> 到期時間（重啟伺服器後需重新登入）


class AdminLoginIn(BaseModel):
    password: str = Field(max_length=200)


def require_admin(request: Request):
    token = request.cookies.get(ADMIN_COOKIE, "")
    exp = _admin_sessions.get(token)
    if not ADMIN_PASSWORD or not exp or exp < time.time():
        raise HTTPException(401, "需要管理員登入")


@app.post("/api/admin/login")
def admin_login(body: AdminLoginIn, response: Response, request: Request):
    if not ADMIN_PASSWORD:
        raise HTTPException(503, "後台未啟用：請先在主機設定環境變數 ADMIN_PASSWORD")
    rate_limit("admin:" + (request.client.host if request.client else "?"), limit=5, window=900)
    if not hmac.compare_digest(body.password.encode(), ADMIN_PASSWORD.encode()):
        raise HTTPException(401, "密碼錯誤")
    token = new_token()
    _admin_sessions[token] = time.time() + 8 * 3600
    response.set_cookie(ADMIN_COOKIE, token, httponly=True, samesite="strict", secure=SECURE_COOKIE,
                        max_age=8 * 3600)
    return {"ok": True}


@app.post("/api/admin/logout")
def admin_logout(request: Request, response: Response):
    _admin_sessions.pop(request.cookies.get(ADMIN_COOKIE, ""), None)
    response.delete_cookie(ADMIN_COOKIE)
    return {"ok": True}


@app.get("/api/admin/stats", dependencies=[Depends(require_admin)])
def admin_stats():
    revenue = one("SELECT COUNT(*) n, COALESCE(SUM(amount),0) total FROM orders WHERE status='paid'")
    return {
        "users": one("SELECT COUNT(*) n FROM users")["n"],
        "pro_users": one("SELECT COUNT(*) n FROM users WHERE plan='pro'")["n"],
        "paid_orders": revenue["n"],
        "revenue": revenue["total"],
        "pending_orders": one("SELECT COUNT(*) n FROM orders WHERE status='pending'")["n"],
        "reviews": one("SELECT COUNT(*) n FROM reviews")["n"],
        "lists": one("SELECT COUNT(*) n FROM lists")["n"],
        "clicks_by_platform": rows(
            "SELECT p.name, COUNT(c.id) n FROM platforms p LEFT JOIN clicks c ON c.platform=p.code "
            "GROUP BY p.code ORDER BY n DESC"),
        "top_titles": rows(
            "SELECT t.title, COUNT(*) n FROM watch w JOIN titles t ON t.id=w.title_id "
            "GROUP BY t.id ORDER BY n DESC LIMIT 5"),
        "recent_orders": rows(
            "SELECT o.order_no, u.username, o.plan, o.amount, o.status, o.created_at FROM orders o "
            "JOIN users u ON u.id=o.user_id ORDER BY o.id DESC LIMIT 20"),
        "recent_users": rows(
            "SELECT username, display_name, plan, created_at FROM users ORDER BY id DESC LIMIT 20"),
        "refunded": one("SELECT COUNT(*) n, COALESCE(SUM(amount),0) total FROM orders WHERE status='refunded'"),
        "discount_total": one("SELECT COALESCE(SUM(discount),0) n FROM orders WHERE status='paid'")["n"],
        "referrals": one("SELECT COUNT(*) n FROM users WHERE referred_by IS NOT NULL")["n"],
        "ratings": one("SELECT COUNT(*) n FROM ratings")["n"],
        "arpu": round(revenue["total"] / max(1, one("SELECT COUNT(*) n FROM users")["n"]), 1),   # 每位會員平均營收
        "top_referrers": rows(
            "SELECT i.username, i.display_name, COUNT(*) n FROM users x JOIN users i ON i.id=x.referred_by "
            "GROUP BY x.referred_by ORDER BY n DESC LIMIT 5"),
        # 優惠碼成效：用了幾次、總共折了多少、帶來多少營收
        "coupon_stats": rows(
            "SELECT c.code, c.description, c.max_uses, c.active, "
            "(SELECT COUNT(*) FROM orders o WHERE o.coupon=c.code AND o.status IN ('paid','refunded')) used, "
            "(SELECT COALESCE(SUM(o.discount),0) FROM orders o WHERE o.coupon=c.code AND o.status='paid') discount_total, "
            "(SELECT COALESCE(SUM(o.amount),0) FROM orders o WHERE o.coupon=c.code AND o.status='paid') revenue "
            "FROM coupons c ORDER BY used DESC, c.code"),
        # 轉換漏斗：註冊 → 設定訂閱平台 → 加入追劇清單 → 點擊導流 → 付費
        "funnel": [
            {"step": "註冊會員", "n": one("SELECT COUNT(*) n FROM users")["n"]},
            {"step": "設定訂閱平台", "n": one("SELECT COUNT(DISTINCT user_id) n FROM user_platforms")["n"]},
            {"step": "建立追劇清單", "n": one("SELECT COUNT(DISTINCT user_id) n FROM watch")["n"]},
            {"step": "點擊導流", "n": one("SELECT COUNT(DISTINCT user_id) n FROM clicks WHERE user_id IS NOT NULL")["n"]},
            {"step": "付費 Pro", "n": one("SELECT COUNT(DISTINCT user_id) n FROM orders WHERE status IN ('paid','refunded')")["n"]},
        ],
        "daily": _daily_stats(30),
        "coupons": rows("SELECT * FROM coupons ORDER BY created_at DESC"),
        "refund_requests": rows(
            "SELECT o.order_no, u.username, o.plan, o.amount, o.paid_at, o.refund_reason, o.refund_at FROM orders o "
            "JOIN users u ON u.id=o.user_id WHERE o.refund_status='requested' ORDER BY o.refund_at"),
    }


def _daily_stats(days: int) -> list[dict]:
    """最近 N 天每天的營收、訂單數、新會員數（台灣時間）。"""
    tz = timezone(timedelta(hours=8))
    today = datetime.now(tz).date()
    out = {(today - timedelta(days=i)).isoformat(): {"revenue": 0, "orders": 0, "signups": 0} for i in range(days)}

    def day(iso):
        return datetime.fromisoformat(iso).astimezone(tz).date().isoformat()
    for o in rows("SELECT amount, paid_at FROM orders WHERE status='paid' AND paid_at IS NOT NULL"):
        d = day(o["paid_at"])
        if d in out:
            out[d]["revenue"] += o["amount"]
            out[d]["orders"] += 1
    for u in rows("SELECT created_at FROM users"):
        d = day(u["created_at"])
        if d in out:
            out[d]["signups"] += 1
    return [{"date": d, **v} for d, v in sorted(out.items())]


@app.get("/api/admin/orders.csv", dependencies=[Depends(require_admin)])
def export_orders():
    """訂單匯出 CSV（加 BOM，Excel 打開中文不會亂碼）。"""
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["訂單編號", "會員", "方案", "原價", "折扣", "優惠碼", "實付", "狀態", "退款", "發票號碼", "建立時間", "付款時間"])
    for o in rows("SELECT o.*, u.username FROM orders o JOIN users u ON u.id=o.user_id ORDER BY o.id"):
        w.writerow([o["order_no"], o["username"], PLANS.get(o["plan"], {}).get("name", o["plan"]),
                    o["original_amount"] or o["amount"], o["discount"], o["coupon"] or "", o["amount"], o["status"],
                    o["refund_status"] or "", o["invoice_no"] or "", o["created_at"], o["paid_at"] or ""])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=cineloop-orders.csv"})


class CouponIn(BaseModel):
    code: str = Field(min_length=3, max_length=20)
    description: str = Field(min_length=1, max_length=60)
    kind: str                       # percent / amount
    value: int = Field(ge=1, le=10000)
    max_uses: Optional[int] = Field(default=None, ge=1)
    first_order_only: bool = False
    expires_at: Optional[str] = None


@app.post("/api/admin/coupons", dependencies=[Depends(require_admin)])
def create_coupon(body: CouponIn):
    code = body.code.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]+", code):
        raise HTTPException(400, "優惠碼只能用英文、數字、底線、減號")
    if body.kind not in ("percent", "amount") or (body.kind == "percent" and body.value > 100):
        raise HTTPException(400, "折扣設定不正確")
    if one("SELECT 1 FROM coupons WHERE code=?", code):
        raise HTTPException(409, "優惠碼已存在")
    exp = None
    if body.expires_at:
        try:
            exp = datetime.fromisoformat(body.expires_at).replace(tzinfo=timezone(timedelta(hours=8))) \
                .astimezone(timezone.utc).isoformat(timespec="seconds")
        except ValueError:
            raise HTTPException(400, "到期日格式不正確")
    conn.execute("INSERT INTO coupons (code, description, kind, value, max_uses, first_order_only, expires_at, created_at) "
                 "VALUES (?,?,?,?,?,?,?,?)", (code, body.description.strip(), body.kind, body.value, body.max_uses,
                                             int(body.first_order_only), exp, db.now()))
    conn.commit()
    return {"ok": True}


@app.post("/api/admin/coupons/{code}/toggle", dependencies=[Depends(require_admin)])
def toggle_coupon(code: str):
    if not one("SELECT 1 FROM coupons WHERE code=?", code):
        raise HTTPException(404, "優惠碼不存在")
    conn.execute("UPDATE coupons SET active = 1 - active WHERE code=?", (code,))
    conn.commit()
    return {"ok": True}


class RefundDecisionIn(BaseModel):
    approve: bool


@app.post("/api/admin/refunds/{order_no}", dependencies=[Depends(require_admin)])
def decide_refund(order_no: str, body: RefundDecisionIn):
    """審核退款：同意後訂單改為已退款，並扣回這筆訂單給的 Pro 天數。"""
    o = one("SELECT * FROM orders WHERE order_no=? AND refund_status='requested'", order_no)
    if not o:
        raise HTTPException(404, "找不到待審核的退款")
    if not body.approve:
        conn.execute("UPDATE orders SET refund_status='rejected' WHERE id=?", (o["id"],))
    else:
        # 真實金流要在這裡呼叫金流商的退款 API，成功後才改狀態
        conn.execute("UPDATE orders SET refund_status='approved', status='refunded' WHERE id=?", (o["id"],))
        u = one("SELECT plan, pro_until FROM users WHERE id=?", o["user_id"])
        if u["pro_until"]:
            until = datetime.fromisoformat(u["pro_until"]) - timedelta(days=PLANS[o["plan"]]["days"])
            if until.isoformat(timespec="seconds") <= db.now():
                conn.execute("UPDATE users SET plan='free', pro_until=NULL WHERE id=?", (o["user_id"],))
            else:
                conn.execute("UPDATE users SET pro_until=? WHERE id=?", (until.isoformat(timespec="seconds"), o["user_id"]))
    conn.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 下架提醒
def leaving_soon(uid: int, days: int = 7) -> list[dict]:
    """使用者「準備開追／追劇中」的作品裡，N 天內要從平台下架的。"""
    limit = (date.today() + timedelta(days=days)).isoformat()
    return rows("SELECT t.id title_id, t.title, a.platform, p.name platform_name, a.leaving_on FROM watch w "
                "JOIN titles t ON t.id=w.title_id JOIN availability a ON a.title_id=t.id "
                "JOIN platforms p ON p.code=a.platform "
                "WHERE w.user_id=? AND w.status IN ('want','watching') AND a.leaving_on IS NOT NULL "
                "AND a.leaving_on >= ? AND a.leaving_on <= ? ORDER BY a.leaving_on", uid, date.today().isoformat(), limit)


@app.get("/api/alerts")
def my_alerts(u=Depends(require_user)):
    return leaving_soon(u["id"])


def send_leaving_alerts() -> int:
    """寄出下架提醒信，同一部片同一平台只寄一次。回傳寄出的封數。"""
    sent = 0
    c = db.connect()   # 背景執行緒用自己的連線
    try:
        users = [dict(r) for r in c.execute("SELECT id, display_name, email FROM users WHERE email IS NOT NULL")]
        limit = (date.today() + timedelta(days=7)).isoformat()
        for u in users:
            items = [dict(r) for r in c.execute(
                "SELECT t.id, t.title, a.platform, p.name, a.leaving_on FROM watch w JOIN titles t ON t.id=w.title_id "
                "JOIN availability a ON a.title_id=t.id JOIN platforms p ON p.code=a.platform "
                "WHERE w.user_id=? AND w.status IN ('want','watching') AND a.leaving_on BETWEEN ? AND ? "
                "AND NOT EXISTS (SELECT 1 FROM leaving_alerts x WHERE x.user_id=w.user_id AND x.title_id=t.id "
                "AND x.platform=a.platform)", (u["id"], date.today().isoformat(), limit))]
            if not items:
                continue
            lines = "\n".join(f"・《{i['title']}》將在 {i['leaving_on']} 從 {i['name']} 下架" for i in items)
            mailer.send(u["email"], "CineLoop 影聚｜你想看的作品快下架了",
                        f"{u['display_name']} 你好：\n\n你清單裡有作品即將下架，把握時間看完吧！\n\n{lines}\n\n— CineLoop 影聚")
            for i in items:
                c.execute("INSERT OR IGNORE INTO leaving_alerts VALUES (?,?,?,?)", (u["id"], i["id"], i["platform"], db.now()))
            c.commit()
            sent += 1
    finally:
        c.close()
    return sent


def _alert_loop():
    while True:
        try:
            n = send_leaving_alerts()
            if n:
                print(f"[ALERT] 寄出 {n} 封下架提醒")
        except Exception as e:
            print(f"[ALERT] 下架提醒失敗：{e}")
        time.sleep(6 * 3600)   # 每 6 小時檢查一次


if os.environ.get("DISABLE_BACKGROUND") != "1":
    threading.Thread(target=_alert_loop, name="leaving-alerts", daemon=True).start()


# ---------------------------------------------------------------- 前端
STATIC_FILES = {"app.js": "text/javascript", "style.css": "text/css", "icon.svg": "image/svg+xml"}


@app.get("/manifest.webmanifest")
def manifest():
    """PWA：讓手機可以「加到主畫面」。"""
    return FileResponse(BASE / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    # Service Worker 必須放在網站根目錄，才能管到整個網站
    return FileResponse(BASE / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/static/{name}")
def static_file(name: str):
    if name not in STATIC_FILES:
        raise HTTPException(404)
    return FileResponse(BASE / name, media_type=STATIC_FILES[name], headers={"Cache-Control": "no-cache"})


@app.get("/")
def index():
    return FileResponse(BASE / "index.html")
