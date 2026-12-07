"""CineLoop 影聚 —— 跨平台影音搜尋與觀影社群（後端 API）。

啟動：uvicorn main:app --reload
"""
import os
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
from payments import PLANS, gateway
from security import hash_password, new_token, verify_password

BASE = Path(__file__).resolve().parent
COOKIE = "cineloop_session"
SECURE_COOKIE = os.environ.get("SECURE_COOKIE", "0") == "1"  # 上線（HTTPS）時設為 1
SESSION_DAYS = 14

app = FastAPI(title="CineLoop 影聚 API")
db.init_db()


class _ThreadConn:
    """每個執行緒各用一條 SQLite 連線，避免多個請求同時共用同一條連線而出錯。"""
    _local = threading.local()

    def __getattr__(self, name):
        c = getattr(self._local, "c", None)
        if c is None:
            c = self._local.c = db.connect()
        return getattr(c, name)


conn = _ThreadConn()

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


# 簡單的登入嘗試限制（防暴力破解）；多台主機部署時應改用 Redis
_attempts: dict[str, list[float]] = defaultdict(list)


def rate_limit(key: str, limit=8, window=300):
    t = time.time()
    _attempts[key] = [x for x in _attempts[key] if t - x < window]
    if len(_attempts[key]) >= limit:
        raise HTTPException(429, "嘗試次數過多，請稍後再試")
    _attempts[key].append(t)


# ---------------------------------------------------------------- 帳號
class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=20)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=30)


class LoginIn(BaseModel):
    username: str
    password: str


def _start_session(response: Response, user_id: int):
    token = new_token()
    exp = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).isoformat(timespec="seconds")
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
    cur = conn.execute(
        "INSERT INTO users (username, display_name, avatar, pw_hash, created_at) VALUES (?,?,?,?,?)",
        (body.username.lower(), body.display_name.strip(), "🍿", hash_password(body.password), db.now()))
    conn.commit()
    _start_session(response, cur.lastrowid)
    return {"ok": True}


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
                     "badges": badges(u["id"])}}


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
    for t in titles:
        order = {"included": 0, "cinema": 1, "rent": 2, "need_sub": 3}
        t["availability"] = sorted(avail[t["id"]], key=lambda a: order[a["state"]])
        t["tags"] = tags[t["id"]][:4]
        t["my_status"] = my_status.get(t["id"])
        t["watchable_now"] = any(a["state"] == "included" for a in t["availability"])
    return titles


@app.get("/api/search")
def search(request: Request, q: str = "", tag: str = "", platform: str = "", mine: bool = False):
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
    sql += " ORDER BY t.released DESC, t.id"
    res = enrich(rows(sql, *args), u)
    if mine and u:
        res = [t for t in res if t["watchable_now"]]
    return res


@app.get("/api/tags")
def popular_tags():
    return rows("SELECT tag, COUNT(DISTINCT title_id) n FROM tags GROUP BY tag ORDER BY n DESC, tag LIMIT 24")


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
    return t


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


ACT_SQL = ("SELECT a.id, a.kind, a.status, a.created_at, a.title_id, t.title, t.hue, t.kind AS title_kind, "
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
        conn.execute("INSERT OR REPLACE INTO reactions VALUES (?,?,?)", (aid, u["id"], body.emoji))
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
    items = rows("SELECT t.*, u.display_name AS added_by_name FROM list_items i JOIN titles t ON t.id=i.title_id "
                 "LEFT JOIN users u ON u.id=i.added_by WHERE i.list_id=? ORDER BY i.created_at", lid)
    l["items"] = enrich(items, u)
    l["comments"] = rows("SELECT c.body, c.created_at, u.display_name, u.avatar FROM list_comments c "
                         "JOIN users u ON u.id=c.user_id WHERE c.list_id=? ORDER BY c.id", lid)
    return l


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


class OrderIn(BaseModel):
    plan: str


@app.post("/api/orders")
def create_order(body: OrderIn, u=Depends(require_user)):
    plan = PLANS.get(body.plan)
    if not plan:
        raise HTTPException(400, "方案不存在")
    order_no = "CL" + datetime.now().strftime("%Y%m%d%H%M%S") + secrets.token_hex(2).upper()
    conn.execute("INSERT INTO orders (order_no, user_id, plan, amount, status, created_at) VALUES (?,?,?,?,?,?)",
                 (order_no, u["id"], body.plan, plan["amount"], "pending", db.now()))
    conn.commit()
    return {"order_no": order_no, "amount": plan["amount"], "plan_name": plan["name"],
            "payment": gateway.create_payment(order_no, plan["amount"])}


class PayIn(BaseModel):
    card: str = Field(min_length=12, max_length=23)   # 只用於模擬，不會儲存


@app.post("/api/orders/{order_no}/pay")
def pay(order_no: str, body: PayIn, u=Depends(require_user)):
    o = one("SELECT * FROM orders WHERE order_no=? AND user_id=?", order_no, u["id"])
    if not o:
        raise HTTPException(404, "訂單不存在")
    if o["status"] != "pending":
        raise HTTPException(400, "訂單狀態不可付款")
    ok, ref = gateway.charge(order_no, o["amount"], body.card)
    if not ok:
        raise HTTPException(402, ref)
    days = PLANS[o["plan"]]["days"]
    base = u["pro_until"] if u["plan"] == "pro" and u["pro_until"] and u["pro_until"] > db.now() else db.now()
    until = (datetime.fromisoformat(base) + timedelta(days=days)).isoformat(timespec="seconds")
    conn.execute("UPDATE orders SET status='paid', payment_ref=?, paid_at=? WHERE id=?", (ref, db.now(), o["id"]))
    conn.execute("UPDATE users SET plan='pro', pro_until=? WHERE id=?", (until, u["id"]))
    conn.commit()
    return {"ok": True, "pro_until": until, "payment_ref": ref}


@app.get("/api/orders")
def my_orders(u=Depends(require_user)):
    res = rows("SELECT order_no, plan, amount, status, payment_ref, created_at, paid_at FROM orders "
               "WHERE user_id=? ORDER BY id DESC", u["id"])
    for r in res:
        r["plan_name"] = PLANS.get(r["plan"], {}).get("name", r["plan"])
    return res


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
    return {"title_id": t["id"], "title": t["title"], "hue": t["hue"],
            "text": f"喜歡{genre}嗎？推薦你看《{t['title']}》" if genre else f"本週推薦：《{t['title']}》"}


@app.get("/go/{tid}/{platform}")
def go(tid: int, platform: str, request: Request):
    """導流分潤（CPA）：記錄點擊後轉址到串流平台。正式版可在網址加上聯盟追蹤參數。"""
    p = one("SELECT url FROM platforms WHERE code=?", platform)
    if not p:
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
    }


# ---------------------------------------------------------------- 前端
STATIC_FILES = {"app.js": "text/javascript", "style.css": "text/css"}


@app.get("/static/{name}")
def static_file(name: str):
    if name not in STATIC_FILES:
        raise HTTPException(404)
    return FileResponse(BASE / name, media_type=STATIC_FILES[name])


@app.get("/")
def index():
    return FileResponse(BASE / "index.html")
