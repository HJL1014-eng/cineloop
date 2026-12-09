import os
import secrets
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from security import hash_password
import seed_data as S

DB_PATH = Path(os.environ.get("DB_PATH", Path(__file__).resolve().parent / "cineloop.db"))

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL,
    avatar TEXT NOT NULL DEFAULT '🙂',
    pw_hash TEXT NOT NULL,
    email TEXT,                      -- 選填，忘記密碼時寄送重設連結用
    referral_code TEXT,              -- 推薦好友用的邀請碼
    referred_by INTEGER,             -- 被誰邀請註冊
    plan TEXT NOT NULL DEFAULT 'free',
    pro_until TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS platforms (
    code TEXT PRIMARY KEY, name TEXT NOT NULL, price INTEGER NOT NULL,
    color TEXT NOT NULL, url TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_platforms (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    platform TEXT NOT NULL REFERENCES platforms(code),
    PRIMARY KEY (user_id, platform)
);
CREATE TABLE IF NOT EXISTS titles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL, original TEXT, released TEXT, year INTEGER, kind TEXT, genres TEXT,
    director TEXT, cast_list TEXT, synopsis TEXT, hue INTEGER, minutes INTEGER,
    poster TEXT, backdrop TEXT,      -- TMDB 圖片路徑（如 /abc.jpg），沒有設定 TMDB_API_KEY 時為空
    tmdb_id INTEGER, trailer TEXT,   -- TMDB 編號、YouTube 預告片 key
    tmdb_checked_at TEXT             -- 上次向 TMDB 查詢的時間（查不到也會記錄，避免一直重查）
);
CREATE TABLE IF NOT EXISTS availability (
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    platform TEXT NOT NULL REFERENCES platforms(code),
    access TEXT NOT NULL,            -- sub / rent
    price INTEGER NOT NULL DEFAULT 0,
    leaving_on TEXT,                 -- 下架日期
    PRIMARY KEY (title_id, platform)
);
CREATE TABLE IF NOT EXISTS watch (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    status TEXT NOT NULL,            -- want / watching / done
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, title_id)
);
CREATE TABLE IF NOT EXISTS follows (
    follower INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    followee INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (follower, followee)
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    body TEXT NOT NULL, spoiler INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,              -- status / review
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    status TEXT, review_id INTEGER REFERENCES reviews(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reactions (
    activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    emoji TEXT NOT NULL,             -- hype / avoid / cry
    PRIMARY KEY (activity_id, user_id)
);
CREATE TABLE IF NOT EXISTS tags (
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    PRIMARY KEY (title_id, tag, user_id)
);
CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    share_token TEXT,                -- 公開分享連結；NULL = 沒有分享
    watch_date TEXT                  -- 揪團：約好一起看的時間
);
CREATE TABLE IF NOT EXISTS list_members (
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (list_id, user_id)
);
CREATE TABLE IF NOT EXISTS list_items (
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    added_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (list_id, title_id)
);
CREATE TABLE IF NOT EXISTS list_comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT UNIQUE NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    plan TEXT NOT NULL,              -- pro_month / pro_year
    amount INTEGER NOT NULL,
    status TEXT NOT NULL,            -- pending / paid / cancelled
    payment_ref TEXT,
    created_at TEXT NOT NULL, paid_at TEXT,
    original_amount INTEGER,         -- 折扣前金額
    discount INTEGER NOT NULL DEFAULT 0,
    coupon TEXT,                     -- 使用的優惠碼
    invoice_no TEXT,                 -- 電子發票號碼（模擬）
    refund_status TEXT,              -- NULL / requested / approved / rejected
    refund_reason TEXT,
    refund_at TEXT
);
CREATE TABLE IF NOT EXISTS coupons (
    code TEXT PRIMARY KEY,           -- 一律大寫
    description TEXT NOT NULL,
    kind TEXT NOT NULL,              -- percent（打折）/ amount（折抵金額）
    value INTEGER NOT NULL,          -- percent: 1~100；amount: 台幣
    max_uses INTEGER,                -- NULL = 不限次數
    used INTEGER NOT NULL DEFAULT 0,
    first_order_only INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT,                 -- NULL = 不會過期
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_prefs (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    genres TEXT NOT NULL,            -- 喜好選表選的類別代碼，逗號分隔
    kind TEXT NOT NULL DEFAULT 'any',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ratings (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    stars INTEGER NOT NULL,          -- 1~5
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, title_id)
);
CREATE TABLE IF NOT EXISTS list_votes (
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (list_id, title_id, user_id)
);
CREATE TABLE IF NOT EXISTS leaving_alerts (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title_id INTEGER NOT NULL REFERENCES titles(id) ON DELETE CASCADE,
    platform TEXT NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (user_id, title_id, platform)
);
CREATE TABLE IF NOT EXISTS clicks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    title_id INTEGER NOT NULL, platform TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS password_resets (
    token_hash TEXT PRIMARY KEY,     -- 只存雜湊，資料庫外洩也無法拿來重設密碼
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL,
    used_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_act_user ON activities(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tags_tag ON tags(tag);
"""


def new_referral_code(conn) -> str:
    """6 碼邀請碼，去掉容易看錯的 0/O/1/I。"""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        if not conn.execute("SELECT 1 FROM users WHERE referral_code=?", (code,)).fetchone():
            return code


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# 舊版資料庫缺少的欄位：啟動時自動補上（新資料庫由 SCHEMA 直接建立）
MIGRATIONS = {
    "users": [("email", "TEXT"), ("referral_code", "TEXT"), ("referred_by", "INTEGER"),
              ("referral_rewarded", "INTEGER NOT NULL DEFAULT 0"), ("notif_seen_at", "TEXT")],
    "reactions": [("created_at", "TEXT")],
    "orders": [("original_amount", "INTEGER"), ("discount", "INTEGER NOT NULL DEFAULT 0"), ("coupon", "TEXT"),
               ("invoice_no", "TEXT"), ("refund_status", "TEXT"), ("refund_reason", "TEXT"), ("refund_at", "TEXT")],
    "lists": [("share_token", "TEXT"), ("watch_date", "TEXT")],
    "titles": [("region", "TEXT"), ("poster", "TEXT"), ("backdrop", "TEXT"), ("tmdb_id", "INTEGER"), ("trailer", "TEXT"),
               ("tmdb_checked_at", "TEXT"),
               ("tw_providers", "TEXT"), ("providers_checked_at", "TEXT")],   # 台灣串流平台（TMDB／JustWatch）
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, cols in MIGRATIONS.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, typ in cols:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
    # 舊資料庫：補上作品的製作地區（只補還沒有值的）
    for title, region in S.REGION_OF.items():
        conn.execute("UPDATE titles SET region=? WHERE title=? AND region IS NULL", (region, title))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email) WHERE email IS NOT NULL")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_ref ON users(referral_code) WHERE referral_code IS NOT NULL")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_lists_share ON lists(share_token) WHERE share_token IS NOT NULL")



def init_db() -> None:
    conn = connect()
    conn.executescript(SCHEMA)
    _migrate(conn)
    if conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0] == 0:
        _seed(conn)
    if conn.execute("SELECT COUNT(*) FROM coupons").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO coupons (code, description, kind, value, max_uses, first_order_only, created_at) VALUES (?,?,?,?,?,?,?)",
            [(c, d, k, v, m, f, now()) for c, d, k, v, m, f in S.COUPONS])
    # 舊資料：在加上「最多 10 次」之前透過邀請碼註冊的會員，當作邀請人已經領過獎勵
    conn.execute("UPDATE users SET referral_rewarded=1 WHERE referred_by IS NOT NULL AND referral_rewarded IS NULL")
    # 還沒有邀請碼的帳號（示範帳號、舊帳號）補上邀請碼
    for (uid,) in conn.execute("SELECT id FROM users WHERE referral_code IS NULL").fetchall():
        conn.execute("UPDATE users SET referral_code=? WHERE id=?", (new_referral_code(conn), uid))
    conn.commit()
    conn.close()


def _seed(conn: sqlite3.Connection) -> None:
    today = date.today()
    conn.executemany("INSERT INTO platforms VALUES (?,?,?,?,?)", S.PLATFORMS)

    title_ids = {}
    for t in S.TITLES:
        minutes = 115 if t["kind"] == "電影" else 540
        cur = conn.execute(
            "INSERT INTO titles (title, original, released, year, kind, genres, director, cast_list, synopsis, hue, minutes, region)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (t["title"], t["original"], t["released"], int(t["released"][:4]), t["kind"], t["genres"], t["director"],
             t["cast"], t["synopsis"], t["hue"], minutes, S.REGION_OF.get(t["title"])),
        )
        tid = cur.lastrowid
        title_ids[t["title"]] = tid
        for plat, access, price, days in t["availability"]:
            leaving = (today + timedelta(days=days)).isoformat() if days else None
            conn.execute("INSERT INTO availability VALUES (?,?,?,?,?)", (tid, plat, access, price, leaving))
        for tag in S.TAGS.get(t["title"], []):
            conn.execute("INSERT INTO tags (title_id, tag, user_id) VALUES (?,?,NULL)", (tid, tag))

    # 示範使用者
    uid = {}
    for username, display, avatar in S.DEMO_USERS:
        cur = conn.execute(
            "INSERT INTO users (username, display_name, avatar, pw_hash, email, created_at) VALUES (?,?,?,?,?,?)",
            (username, display, avatar, hash_password(S.DEMO_PASSWORD), f"{username}@example.com", now()),
        )
        uid[username] = cur.lastrowid
    a, b, c = uid["alice"], uid["bob"], uid["carol"]
    for f, e in [(a, b), (a, c), (b, a), (b, c), (c, a)]:
        conn.execute("INSERT INTO follows VALUES (?,?)", (f, e))
    for u, plats in [(a, ["netflix", "kktv"]), (b, ["disney", "hbogo", "netflix"]), (c, ["prime", "catchplay"])]:
        for p in plats:
            conn.execute("INSERT INTO user_platforms VALUES (?,?)", (u, p))

    def status(u, title, st, hours_ago):
        ts = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
        conn.execute("INSERT OR REPLACE INTO watch VALUES (?,?,?,?)", (u, title_ids[title], st, ts))
        cur = conn.execute(
            "INSERT INTO activities (user_id, kind, title_id, status, created_at) VALUES (?,?,?,?,?)",
            (u, "status", title_ids[title], st, ts))
        return cur.lastrowid

    # 示範帳號只放追劇狀態，不替真實作品捏造評論；短評等待真實使用者發表
    status(b, "哥吉拉-0.0", "done", 30)
    status(b, "搶銀行先修班", "done", 26)
    status(b, "魔戒：力量之戒 第三季", "watching", 5)
    status(b, "銀翼殺手 2099", "want", 4)
    status(c, "名偵探柯南 第30號殺人事件", "done", 40)
    status(c, "ChiaroScuro", "watching", 20)
    status(c, "The Devil's Plan 第三季", "watching", 8)
    status(c, "晚窒息", "want", 3)
    status(a, "聖誕驚奇夜", "want", 12)
    status(a, "告別的年代", "done", 60)

    lid = conn.execute("INSERT INTO lists (name, owner_id, created_at) VALUES (?,?,?)",
                       ("跨年夜看什麼？", b, now())).lastrowid
    for u in (a, b, c):
        conn.execute("INSERT INTO list_members VALUES (?,?)", (lid, u))
    for t, u in [("飢餓遊戲：黎明收割", b), ("晚窒息", c), ("聖誕驚奇夜", a)]:
        conn.execute("INSERT INTO list_items VALUES (?,?,?,?)", (lid, title_ids[t], u, now()))
    conn.execute("INSERT INTO list_comments (list_id, user_id, body, created_at) VALUES (?,?,?,?)",
                 (lid, c, "大家投票一下，跨年夜要看哪一部？", now()))
