"""TMDB 海報／劇照／預告片匯入（只用 Python 標準函式庫，不需要額外套件）。

- 金鑰從環境變數 TMDB_API_KEY 讀取（TMDB 後台的「API Key」或「API Read Access Token」都可以）。
- 沒有設定金鑰時什麼都不做，網站會使用 CSS 繪製的設計款海報。
- 伺服器啟動時在背景執行，把找到的圖片路徑存進 titles 表；已經查過的作品不會重查。
- 圖片只使用 TMDB 官方圖片網址（image.tmdb.org），不從其他網站抓圖。

TMDB 規定：網站上必須標示「This product uses the TMDB API but is not endorsed or certified by TMDB」。
免費 API 僅限非商業用途，營利前要先向 TMDB 申請商業授權。

手動執行（例如想強制重新抓圖）：
    python tmdb.py           # 只抓還沒查過的作品
    python tmdb.py --all     # 全部重新查詢
"""
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import db

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/"
KEY = os.environ.get("TMDB_API_KEY", "").strip()

_SEASON_RE = re.compile(r"\s*(第\s*([一二三四五六七八九十\d]+)\s*季|Season\s*(\d+))\s*$", re.I)
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def enabled() -> bool:
    return bool(KEY)


def _get(path: str, **params) -> dict:
    """呼叫 TMDB API。支援兩種金鑰：v3 API Key（放網址參數）與 v4 Read Access Token（放 Header）。"""
    headers = {"Accept": "application/json"}
    if KEY.startswith("eyJ"):          # v4 Read Access Token（JWT 格式）
        headers["Authorization"] = "Bearer " + KEY
    else:
        params["api_key"] = KEY
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 2:   # 超過頻率限制：稍等再試
                time.sleep(2 * (attempt + 1))
                continue
            raise
    return {}


def split_season(name: str) -> tuple[str, int | None]:
    """「魔戒：力量之戒 第三季」→（「魔戒：力量之戒」, 3）。"""
    m = _SEASON_RE.search(name or "")
    if not m:
        return (name or "").strip(), None
    n = m.group(2) or m.group(3)
    num = int(n) if n.isdigit() else _CN_NUM.get(n)
    return name[:m.start()].strip(), num


def _pick(results: list[dict], year: int | None, date_key: str) -> dict | None:
    if not results:
        return None
    if year:
        for r in results:
            d = r.get(date_key) or ""
            if d[:4].isdigit() and abs(int(d[:4]) - year) <= 1:
                return r
    return results[0]


def _trailer(kind: str, tid: int) -> str | None:
    """優先找中文預告，其次英文；只取 YouTube 上的官方影片。"""
    vids = _get(f"/{kind}/{tid}/videos", include_video_language="zh,en,null").get("results", [])
    vids = [v for v in vids if v.get("site") == "YouTube" and v.get("type") in ("Trailer", "Teaser")]
    vids.sort(key=lambda v: (v.get("iso_639_1") != "zh", v.get("type") != "Trailer", not v.get("official")))
    return vids[0]["key"] if vids else None


def lookup(title: dict) -> dict:
    """依片名查 TMDB，回傳 {tmdb_id, poster, backdrop, trailer}；查不到則回傳空 dict。"""
    is_tv = title.get("kind") == "影集"
    kind = "tv" if is_tv else "movie"
    date_key = "first_air_date" if is_tv else "release_date"
    original, season = split_season(title.get("original") or "")
    local, season2 = split_season(title.get("title") or "")
    season = season or season2
    year = None if (is_tv and season) else title.get("year")   # 影集第 N 季的首播年份會比較早

    hit = None
    for q in [original, local]:
        if not q:
            continue
        res = _get(f"/search/{kind}", query=q, language="zh-TW", include_adult="false").get("results", [])
        hit = _pick(res, year, date_key)
        if hit:
            break
    if not hit:
        return {}

    poster, backdrop = hit.get("poster_path"), hit.get("backdrop_path")
    if is_tv and season:   # 影集優先用該季的海報
        try:
            sp = _get(f"/tv/{hit['id']}/season/{season}", language="zh-TW").get("poster_path")
            poster = sp or poster
        except urllib.error.HTTPError:
            pass
    try:
        trailer = _trailer(kind, hit["id"])
    except urllib.error.HTTPError:
        trailer = None
    return {"tmdb_id": hit["id"], "poster": poster, "backdrop": backdrop, "trailer": trailer}


def sync(refresh_all: bool = False, log=print) -> int:
    """把片庫裡的作品對應到 TMDB，回傳成功找到圖片的數量。"""
    if not enabled():
        return 0
    conn = db.connect()
    try:
        sql = "SELECT id, title, original, kind, year FROM titles"
        if not refresh_all:
            sql += " WHERE tmdb_checked_at IS NULL"
        found = 0
        for t in [dict(r) for r in conn.execute(sql).fetchall()]:
            try:
                info = lookup(t)
            except Exception as e:  # 網路錯誤不要讓網站壞掉，下次啟動再試
                log(f"[TMDB] 《{t['title']}》查詢失敗：{e}")
                continue
            conn.execute("UPDATE titles SET tmdb_id=?, poster=?, backdrop=?, trailer=?, tmdb_checked_at=? WHERE id=?",
                         (info.get("tmdb_id"), info.get("poster"), info.get("backdrop"), info.get("trailer"),
                          db.now(), t["id"]))
            conn.commit()
            if info.get("poster"):
                found += 1
            else:
                log(f"[TMDB] 《{t['title']}》找不到海報，使用設計款海報")
            time.sleep(0.15)   # 對 TMDB 客氣一點
        return found
    finally:
        conn.close()


def sync_in_background() -> None:
    if not enabled():
        print("[TMDB] 未設定 TMDB_API_KEY，使用設計款海報")
        return

    def run():
        n = sync()
        print(f"[TMDB] 圖片同步完成，新增 {n} 張海報")

    threading.Thread(target=run, name="tmdb-sync", daemon=True).start()


if __name__ == "__main__":
    if not enabled():
        sys.exit("請先設定環境變數 TMDB_API_KEY")
    db.init_db()
    print(f"完成，找到 {sync(refresh_all='--all' in sys.argv)} 張海報")
