"""第三輪新增功能的自動化測試：推薦好友上限、台灣串流平台、省錢頁預算／輪流訂、片單分享預覽、政策頁。
執行方式：pip install pytest httpx 後執行 pytest -q（會連同 test_app.py 一起跑）
不會真的連到 TMDB：TMDB 的回應用假資料代替。
"""
import json
import os
import tempfile
from datetime import datetime, timezone

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ.pop("TMDB_API_KEY", None)
os.environ["DISABLE_BACKGROUND"] = "1"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import db  # noqa: E402
import main  # noqa: E402
import tmdb  # noqa: E402

_n = [0]


@pytest.fixture(autouse=True)
def _reset():
    main._attempts.clear()
    yield


def client():
    return TestClient(main.app)


def register(c=None, ref=None):
    _n[0] += 1
    main._attempts.clear()   # 測試會大量註冊，避開註冊次數限制
    c = c or client()
    body = {"username": f"r3user{_n[0]}", "password": "password123", "display_name": f"三輪{_n[0]}"}
    if ref is not None:
        body["ref"] = ref
    r = c.post("/api/register", json=body)
    return c, r


def me(c):
    return c.get("/api/me").json()["user"]


def pro_days(c):
    u = me(c)
    if u["plan"] != "pro":
        return 0
    return (datetime.fromisoformat(u["pro_until"]) - datetime.now(timezone.utc)).total_seconds() / 86400


# ================================================================ 推薦好友：10 次上限與防刷
def test_referral_cap_10():
    inviter, r = register()
    code = me(inviter)["referral_code"]
    results = [register(ref=code)[1].json() for _ in range(11)]
    assert all(x["referral_bonus"] == 7 for x in results)            # 新會員每個都拿到
    assert [x["inviter_rewarded"] for x in results] == [True] * 10 + [False]
    u = me(inviter)
    assert u["referrals"] == 11 and u["referral_rewarded"] == 10 and u["referral_cap"] == 10
    assert 69.9 < pro_days(inviter) <= 70                              # 只拿到 10 × 7 天


def test_referral_invitee_gets_pro_and_code_is_case_insensitive():
    inviter, _ = register()
    invitee, r = register(ref=" " + me(inviter)["referral_code"].lower() + " ")
    assert r.status_code == 200 and r.json()["inviter_rewarded"] is True
    assert 6.9 < pro_days(invitee) <= 7 and 6.9 < pro_days(inviter) <= 7


def test_referral_cannot_use_own_code_while_logged_in():
    c, _ = register()
    code = me(c)["referral_code"]
    _, r = register(c=c, ref=code)          # 同一個瀏覽器、登入中，用自己的邀請碼開新帳號
    assert r.status_code == 400 and "自己" in r.json()["detail"]


def test_referral_invalid_code_creates_no_user():
    before = db.connect().execute("SELECT COUNT(*) FROM users").fetchone()[0]
    _, r = register(ref="NOPE99")
    assert r.status_code == 400
    assert db.connect().execute("SELECT COUNT(*) FROM users").fetchone()[0] == before


# ================================================================ 台灣串流平台（TMDB watch providers）
def _fake_tmdb(monkeypatch, providers_tw):
    calls = []

    def fake_get(path, **params):
        calls.append(path)
        if path.startswith("/search/"):
            return {"results": [{"id": 777, "poster_path": "/p.jpg", "backdrop_path": "/b.jpg",
                                 "release_date": "2026-11-10", "first_air_date": "2026-11-10"}]}
        if path.endswith("/watch/providers"):
            return {"results": {"TW": providers_tw}}
        if path.endswith("/videos"):
            return {"results": []}
        return {}
    monkeypatch.setattr(tmdb, "KEY", "fake-key")
    monkeypatch.setattr(tmdb, "_get", fake_get)
    return calls


def test_reality_show_is_searched_as_tv(monkeypatch):
    calls = _fake_tmdb(monkeypatch, {})
    info = tmdb.lookup({"title": "The Devil's Plan 第三季", "original": "The Devil's Plan Season 3",
                        "kind": "實境節目", "year": 2026})
    assert info["tmdb_id"] == 777
    assert calls[0] == "/search/tv"                                    # 以前會誤用 /search/movie


def test_provider_name_mapping():
    assert tmdb.provider_code("Netflix") == "netflix"
    assert tmdb.provider_code("Disney Plus") == "disney"
    assert tmdb.provider_code("HBO Max") == "hbogo" and tmdb.provider_code("Max") == "hbogo"
    assert tmdb.provider_code("Amazon Prime Video") == "prime"
    assert tmdb.provider_code("friDay影音") == "friday"
    assert tmdb.provider_code("Google Play Movies") is None


def test_sync_providers_adds_subscription_only(monkeypatch):
    _fake_tmdb(monkeypatch, {"link": "https://www.themoviedb.org/movie/777/watch?locale=TW",
                             "flatrate": [{"provider_name": "Netflix"}, {"provider_name": "Unknown TV"}],
                             "rent": [{"provider_name": "Google Play Movies"}, {"provider_name": "CATCHPLAY+"}]})
    conn = db.connect()
    tid = conn.execute("SELECT id FROM titles WHERE title='哥吉拉-0.0'").fetchone()[0]
    conn.execute("UPDATE titles SET tmdb_id=777, providers_checked_at=NULL WHERE id=?", (tid,))
    conn.execute("UPDATE titles SET providers_checked_at=? WHERE id != ?", (db.now(), tid))
    conn.commit()
    assert tmdb.sync_providers(log=lambda m: None) == 1
    rows = conn.execute("SELECT platform, access, price FROM availability WHERE title_id=?", (tid,)).fetchall()
    plats = {(r[0], r[1]) for r in rows}
    assert ("netflix", "sub") in plats and ("cinema", "cinema") in plats   # 新增 Netflix，原本的院線還在
    assert not any(r[1] == "rent" for r in rows)                        # 沒有價格的租借不寫進 availability
    d = client().get(f"/api/titles/{tid}").json()
    assert d["providers"]["rent"] == ["CATCHPLAY+", "Google Play Movies"]
    assert "tw_providers" not in d
    assert client().get("/api/config").json()["justwatch"] is True
    assert tmdb.sync_providers(log=lambda m: None) == 0                 # 抓過的不重抓


# ================================================================ 省錢頁：片單、預算、輪流訂
def _plats_of(titles):
    return {t: {a["platform"] for a in t_["availability"] if a["access"] == "sub"}
            for t, t_ in titles.items()}


def test_savings_by_list_budget_and_rotation():
    c, _ = register()
    all_titles = client().get("/api/search").json()
    streaming = [t for t in all_titles if any(a["access"] == "sub" for a in t["availability"])]
    by_plat = {}
    for t in streaming:
        p = next(a["platform"] for a in t["availability"] if a["access"] == "sub")
        by_plat.setdefault(p, []).append(t)
    picks = [ts[0] for ts in list(by_plat.values())[:3]]                # 三部片、在三個不同平台
    assert len(picks) == 3
    lid = c.post("/api/lists", json={"name": "預算測試"}).json()["id"]
    for t in picks:
        c.post(f"/api/lists/{lid}/items", json={"title_id": t["id"]})
    r = c.get(f"/api/savings?list_id={lid}").json()
    assert r["titles"] == 3 and r["source"]["name"] == "預算測試" and r["budget"] is None
    rot = r["rotation"]
    assert len(rot["months"]) == 3
    assert rot["rotation_cost"] == r["best_cost"] and rot["together_cost"] == r["best_cost"] * 3
    assert rot["saved"] == rot["together_cost"] - rot["rotation_cost"]
    cheapest = min(p["price"] for p in r["best_platforms"])
    b = c.get(f"/api/savings?list_id={lid}&budget={cheapest}").json()["budget"]
    assert b["cost"] <= cheapest and b["count"] == 1 and b["of"] == 3 and len(b["missing"]) == 2
    assert c.get(f"/api/savings?list_id={lid}&budget=0").json()["budget"]["count"] == 0
    assert c.get(f"/api/savings?budget=-5").status_code == 400
    other, _ = register()
    assert other.get(f"/api/savings?list_id={lid}").status_code == 403   # 不是成員不能算別人的片單


# ================================================================ 片單分享：LINE 預覽卡
def test_share_preview_page():
    c, _ = register()
    lid = c.post("/api/lists", json={"name": "跨年<驚悚>夜"}).json()["id"]
    c.post(f"/api/lists/{lid}/items", json={"title_id": 1})
    token = c.post(f"/api/lists/{lid}/share").json()["token"]
    page = client().get(f"/s/{token}")
    assert page.status_code == 200
    assert 'property="og:title"' in page.text and 'property="og:description"' in page.text
    assert ".svg" not in page.text                                      # LINE 不支援 SVG 預覽圖
    assert "跨年&lt;驚悚&gt;夜" in page.text and "<驚悚>" not in page.text      # 片單名稱有跳脫
    assert f"/#/shared/{token}" in page.text
    conn = db.connect()
    conn.execute("UPDATE titles SET poster='/poster.jpg' WHERE id=1")
    conn.commit()
    assert "https://image.tmdb.org/t/p/w500/poster.jpg" in client().get(f"/s/{token}").text   # 有海報就當預覽圖
    conn.execute("UPDATE titles SET poster=NULL WHERE id=1")
    conn.commit()
    c.delete(f"/api/lists/{lid}/share")
    assert client().get(f"/s/{token}").status_code == 404


# ================================================================ 政策頁
def test_legal_links_present():
    html = open(os.path.join(os.path.dirname(__file__), "index.html"), encoding="utf-8").read()
    js = open(os.path.join(os.path.dirname(__file__), "app.js"), encoding="utf-8").read()
    for k in ("terms", "privacy", "refund"):
        assert f"#/legal/{k}" in html
    assert 'name === "legal"' in js and "最多領 10 次" in js
