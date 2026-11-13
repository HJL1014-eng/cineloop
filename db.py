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
    title TEXT NOT NULL, year INTEGER, kind TEXT, genres TEXT,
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
            "INSERT INTO titles (title, year, kind, genres, director, cast_list, synopsis, hue, minutes)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (t["title"], t["year"], t["kind"], t["genres"], t["director"], t["cast"],
             t["synopsis"], t["hue"], minutes),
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

    def review(u, title, body, spoiler, hours_ago):
        ts = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
        r = conn.execute("INSERT INTO reviews (user_id, title_id, body, spoiler, created_at) VALUES (?,?,?,?,?)",
                         (u, title_ids[title], body, spoiler, ts)).lastrowid
        return conn.execute(
            "INSERT INTO activities (user_id, kind, title_id, review_id, created_at) VALUES (?,?,?,?,?)",
            (u, "review", title_ids[title], r, ts)).lastrowid

    status(b, "最後一班列車", "done", 30)
    status(b, "霧港追緝", "done", 26)
    status(b, "暗網獵人", "watching", 5)
    status(b, "深藍密室", "done", 50)
    status(b, "無聲證人", "done", 70)
    status(c, "深藍密室", "done", 40)
    status(c, "鏡中人", "done", 20)
    status(c, "霧港追緝", "watching", 8)
    status(c, "機械之心", "want", 3)
    status(a, "午夜便利店", "done", 60)
    status(a, "甜點師的第七天", "want", 12)
    r1 = review(b, "最後一班列車", "前二十分鐘就讓人坐不住，動作戲剪接一流，跨年夜看剛好！", 0, 29)
    r2 = review(c, "深藍密室", "以為猜到兇手結果被打臉兩次，結局的反轉超乾淨。", 0, 39)
    r3 = review(b, "霧港追緝", "原來記者的哥哥就是走私集團老大，最後一集他親手把哥哥送進去。", 1, 25)
    review(c, "鏡中人", "不靠 Jump scare 的恐怖片，看完不敢照鏡子一週。", 0, 19)
    for act, u, e in [(r1, a, "hype"), (r1, c, "hype"), (r2, a, "hype"), (r2, b, "hype"), (r3, a, "cry")]:
        conn.execute("INSERT INTO reactions VALUES (?,?,?)", (act, u, e))

    lid = conn.execute("INSERT INTO lists (name, owner_id, created_at) VALUES (?,?,?)",
                       ("跨年夜驚悚片馬拉松", b, now())).lastrowid
    for u in (a, b, c):
        conn.execute("INSERT INTO list_members VALUES (?,?)", (lid, u))
    for t, u in [("最後一班列車", b), ("鏡中人", c), ("冰原倖存者", b)]:
        conn.execute("INSERT INTO list_items VALUES (?,?,?,?)", (lid, title_ids[t], u, now()))
    conn.execute("INSERT INTO list_comments (list_id, user_id, body, created_at) VALUES (?,?,?,?)",
                 (lid, c, "鏡中人放最後壓軸，倒數完剛好嚇一跳 😂", now()))
