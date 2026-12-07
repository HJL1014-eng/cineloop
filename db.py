import os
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
    director TEXT, cast_list TEXT, synopsis TEXT, hue INTEGER, minutes INTEGER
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
    created_at TEXT NOT NULL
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
    created_at TEXT NOT NULL, paid_at TEXT
);
CREATE TABLE IF NOT EXISTS clicks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    title_id INTEGER NOT NULL, platform TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_act_user ON activities(user_id, created_at);
CREATE INDEX IF NOT EXISTS idx_tags_tag ON tags(tag);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    conn = connect()
    conn.executescript(SCHEMA)
    if conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0] == 0:
        _seed(conn)
    conn.commit()
    conn.close()


def _seed(conn: sqlite3.Connection) -> None:
    today = date.today()
    conn.executemany("INSERT INTO platforms VALUES (?,?,?,?,?)", S.PLATFORMS)

    title_ids = {}
    for t in S.TITLES:
        minutes = 115 if t["kind"] == "電影" else 540
        cur = conn.execute(
            "INSERT INTO titles (title, original, released, year, kind, genres, director, cast_list, synopsis, hue, minutes)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (t["title"], t["original"], t["released"], int(t["released"][:4]), t["kind"], t["genres"], t["director"],
             t["cast"], t["synopsis"], t["hue"], minutes),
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
            "INSERT INTO users (username, display_name, avatar, pw_hash, created_at) VALUES (?,?,?,?,?)",
            (username, display, avatar, hash_password(S.DEMO_PASSWORD), now()),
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
