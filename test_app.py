"""自動化測試。執行方式：
    pip install pytest httpx
    pytest -q
測試使用暫存資料庫，不會動到你的 cineloop.db；也不會真的連到 TMDB 或寄信。
"""
import os
import re
import tempfile

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.pop("TMDB_API_KEY", None)
os.environ["DISABLE_BACKGROUND"] = "1"
for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
    os.environ.pop(k, None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import mailer  # noqa: E402
import main  # noqa: E402
import tmdb  # noqa: E402

sent = []


@pytest.fixture(autouse=True)
def _reset():
    main._attempts.clear()
    sent.clear()
    mailer.send = lambda to, subject, body: sent.append((to, subject, body))
    yield


def client():
    return TestClient(main.app)


def login(c, username="alice", password="demo1234"):
    return c.post("/api/login", json={"username": username, "password": password})


# ---------------- 原有功能 ----------------
def test_register_login_search_list_checkout():
    c = client()
    r = c.post("/api/register", json={"username": "tester1", "password": "password123", "display_name": "測試",
                                      "email": "Tester1@Example.com"})
    assert r.status_code == 200
    me = c.get("/api/me").json()["user"]
    assert me["username"] == "tester1" and me["email"] == "tester1@example.com"
    assert len(c.get("/api/search?q=哥吉拉").json()) == 1
    lid = c.post("/api/lists", json={"name": "我的片單"}).json()["id"]
    assert c.post(f"/api/lists/{lid}/items", json={"title_id": 1}).status_code == 200
    o = c.post("/api/orders", json={"plan": "pro_month"}).json()
    assert c.post(f"/api/orders/{o['order_no']}/pay", json={"card": "4242 4242 4242 4242"}).status_code == 200
    assert c.get("/api/me").json()["user"]["plan"] == "pro"


def test_register_rejects_bad_or_duplicate_email():
    c = client()
    r = c.post("/api/register", json={"username": "bademail", "password": "password123", "display_name": "x",
                                      "email": "not-an-email"})
    assert r.status_code == 400
    r = c.post("/api/register", json={"username": "dupemail", "password": "password123", "display_name": "x",
                                      "email": "alice@example.com"})
    assert r.status_code == 409


# ---------------- 忘記密碼 ----------------
def _reset_token():
    assert sent, "應該要寄出重設信"
    return re.search(r"token=([\w-]+)", sent[-1][2]).group(1)


def test_forgot_and_reset_password():
    c = client()
    c.post("/api/register", json={"username": "forgetful", "password": "oldpassword", "display_name": "健忘",
                                  "email": "forget@example.com"})
    other = client()
    assert login(other, "forgetful", "oldpassword").status_code == 200

    r = c.post("/api/password/forgot", json={"account": "forget@example.com"})
    assert r.status_code == 200 and sent[-1][0] == "forget@example.com"
    token = _reset_token()
    assert c.get(f"/api/password/reset/check?token={token}").json() == {"valid": True, "username": "forgetful"}

    assert c.post("/api/password/reset", json={"token": token, "password": "short"}).status_code == 422
    assert c.post("/api/password/reset", json={"token": token, "password": "newpassword1"}).status_code == 200
    assert c.get("/api/me").json()["user"]["username"] == "forgetful"          # 重設後直接登入
    assert other.get("/api/me").json()["user"] is None                         # 其他裝置被登出
    assert login(client(), "forgetful", "oldpassword").status_code == 401
    assert login(client(), "forgetful", "newpassword1").status_code == 200
    # 連結只能用一次
    assert c.post("/api/password/reset", json={"token": token, "password": "another123"}).status_code == 400
    assert c.get(f"/api/password/reset/check?token={token}").json()["valid"] is False


def test_forgot_does_not_reveal_accounts():
    c = client()
    a = c.post("/api/password/forgot", json={"account": "nobody_here"}).json()
    b = c.post("/api/password/forgot", json={"account": "bob"}).json()
    assert a == b                        # 存在與不存在的帳號回應完全一樣
    assert len(sent) == 1                # 只有真的帳號會收到信


def test_forgot_rate_limited():
    c = client()
    codes = [c.post("/api/password/forgot", json={"account": "carol"}).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and 429 in codes


def test_reset_token_expires():
    c = client()
    c.post("/api/password/forgot", json={"account": "carol"})
    token = _reset_token()
    main.conn.execute("UPDATE password_resets SET expires_at='2000-01-01T00:00:00+00:00'")
    main.conn.commit()
    assert c.post("/api/password/reset", json={"token": token, "password": "newpassword1"}).status_code == 400


# ---------------- 修改密碼、Email ----------------
def test_change_password_and_email():
    c = client()
    c.post("/api/register", json={"username": "changer", "password": "password123", "display_name": "改"})
    assert c.post("/api/me/password", json={"current": "wrong", "new": "password456"}).status_code == 400
    assert c.post("/api/me/password", json={"current": "password123", "new": "password456"}).status_code == 200
    assert c.get("/api/me").json()["user"]["username"] == "changer"   # 目前裝置維持登入
    assert login(client(), "changer", "password456").status_code == 200
    assert c.put("/api/me/email", json={"email": "bob@example.com"}).status_code == 409
    assert c.put("/api/me/email", json={"email": "changer@example.com"}).json()["email"] == "changer@example.com"


# ---------------- TMDB ----------------
def test_split_season():
    assert tmdb.split_season("魔戒：力量之戒 第三季") == ("魔戒：力量之戒", 3)
    assert tmdb.split_season("The Devil's Plan Season 3") == ("The Devil's Plan", 3)
    assert tmdb.split_season("哥吉拉-0.0") == ("哥吉拉-0.0", None)


def test_tmdb_lookup_with_fake_api(monkeypatch):
    calls = []

    def fake_get(path, **params):
        calls.append(path)
        if path == "/search/tv":
            return {"results": [{"id": 84773, "poster_path": "/show.jpg", "backdrop_path": "/bd.jpg",
                                 "first_air_date": "2022-09-01"}]}
        if path == "/tv/84773/season/3":
            return {"poster_path": "/s3.jpg"}
        if path.endswith("/videos"):
            return {"results": [{"site": "YouTube", "type": "Teaser", "key": "tz", "iso_639_1": "en"},
                                {"site": "YouTube", "type": "Trailer", "key": "zh1", "iso_639_1": "zh"}]}
        return {"results": []}

    monkeypatch.setattr(tmdb, "_get", fake_get)
    info = tmdb.lookup({"title": "魔戒：力量之戒 第三季", "original": "The Lord of the Rings: The Rings of Power Season 3",
                        "kind": "影集", "year": 2026})
    assert info == {"tmdb_id": 84773, "poster": "/s3.jpg", "backdrop": "/bd.jpg", "trailer": "zh1"}


def test_site_works_without_tmdb_key():
    c = client()
    assert c.get("/api/config").json()["tmdb"] is False
    t = c.get("/api/titles/1").json()
    assert "poster" in t and t["poster"] is None
    assert c.get("/").status_code == 200


# ---------------- 推薦好友 ----------------
def test_referral_gives_both_pro():
    alice = client()
    login(alice)
    code = alice.get("/api/me").json()["user"]["referral_code"]
    before = alice.get("/api/me").json()["user"]
    c = client()
    assert c.post("/api/register", json={"username": "refbad", "password": "password123", "display_name": "x",
                                         "ref": "NOPE00"}).status_code == 400
    r = c.post("/api/register", json={"username": "refgood", "password": "password123", "display_name": "x",
                                      "ref": code.lower()})
    assert r.json()["referral_bonus"] == 7
    assert c.get("/api/me").json()["user"]["plan"] == "pro"
    after = alice.get("/api/me").json()["user"]
    assert after["plan"] == "pro" and after["referrals"] == before["referrals"] + 1
    assert (after["pro_until"] or "") > (before["pro_until"] or "")


# ---------------- 優惠碼、訂單明細、退款 ----------------
def _new_user(name):
    c = client()
    c.post("/api/register", json={"username": name, "password": "password123", "display_name": name})
    return c


def test_coupon_discount_and_first_order_rule():
    c = _new_user("couponer")
    chk = c.get("/api/coupons/check?code=welcome50&plan=pro_month").json()
    assert chk["discount"] == 50 and chk["amount"] == 49
    o = c.post("/api/orders", json={"plan": "pro_month", "coupon": "WELCOME50"}).json()
    assert o["amount"] == 49
    pay = c.post(f"/api/orders/{o['order_no']}/pay", json={"card": "4242424242424242"}).json()
    assert pay["invoice_no"]
    # 首購券不能再用；不存在的券回 400
    assert c.post("/api/orders", json={"plan": "pro_month", "coupon": "WELCOME50"}).status_code == 400
    assert c.get("/api/coupons/check?code=FAKE&plan=pro_month").status_code == 400
    # 折抵金額券
    o2 = c.post("/api/orders", json={"plan": "pro_month", "coupon": "student30"}).json()
    assert o2["amount"] == 69 and o2["discount"] == 30


def test_order_detail_and_refund_flow():
    os.environ["ADMIN_PASSWORD"] = main.ADMIN_PASSWORD = "admin-test-pw"
    c = _new_user("refunder")
    o = c.post("/api/orders", json={"plan": "pro_month"}).json()
    c.post(f"/api/orders/{o['order_no']}/pay", json={"card": "4242424242424242"})
    d = c.get(f"/api/orders/{o['order_no']}").json()
    assert d["can_refund"] and d["tax"] == 5 and d["invoice_no"]
    assert client().get(f"/api/orders/{o['order_no']}").status_code == 401      # 別人看不到
    assert c.post(f"/api/orders/{o['order_no']}/refund", json={"reason": "買錯了"}).status_code == 200
    assert c.post(f"/api/orders/{o['order_no']}/refund", json={"reason": "再一次"}).status_code == 400

    admin = client()
    assert admin.post("/api/admin/refunds/" + o["order_no"], json={"approve": True}).status_code == 401
    admin.post("/api/admin/login", json={"password": "admin-test-pw"})
    stats = admin.get("/api/admin/stats").json()
    assert any(r["order_no"] == o["order_no"] for r in stats["refund_requests"])
    assert len(stats["daily"]) == 30
    assert admin.post("/api/admin/refunds/" + o["order_no"], json={"approve": True}).status_code == 200
    assert c.get(f"/api/orders/{o['order_no']}").json()["status"] == "refunded"
    assert c.get("/api/me").json()["user"]["plan"] == "free"     # Pro 天數已扣回
    csv_text = admin.get("/api/admin/orders.csv").text
    assert o["order_no"] in csv_text and "訂單編號" in csv_text


def test_admin_coupon_management():
    main.ADMIN_PASSWORD = "admin-test-pw"
    admin = client()
    admin.post("/api/admin/login", json={"password": "admin-test-pw"})
    assert admin.post("/api/admin/coupons", json={"code": "xmas20", "description": "聖誕 8 折", "kind": "percent",
                                                  "value": 20, "max_uses": 1}).status_code == 200
    assert admin.post("/api/admin/coupons", json={"code": "XMAS20", "description": "重複", "kind": "percent",
                                                  "value": 20}).status_code == 409
    c = _new_user("xmasbuyer")
    o = c.post("/api/orders", json={"plan": "pro_month", "coupon": "XMAS20"}).json()
    c.post(f"/api/orders/{o['order_no']}/pay", json={"card": "4242424242424242"})
    c2 = _new_user("xmasbuyer2")
    assert c2.get("/api/coupons/check?code=XMAS20&plan=pro_month").status_code == 400   # 次數用完
    admin.post("/api/admin/coupons/XMAS20/toggle")
    assert c2.get("/api/coupons/check?code=XMAS20&plan=pro_month").json()["detail"] == "優惠碼不存在或已停用"


# ---------------- 評分、自動完成 ----------------
def test_rating_and_suggest():
    c = _new_user("rater")
    assert c.post("/api/titles/1/rating", json={"stars": 6}).status_code == 422
    c.post("/api/titles/1/rating", json={"stars": 4})
    t = c.get("/api/titles/1").json()
    assert t["my_rating"] == 4 and t["rating_count"] >= 1
    c.post("/api/titles/1/rating", json={"stars": 0})
    assert c.get("/api/titles/1").json()["my_rating"] == 0
    assert c.get("/api/suggest?q=哥吉拉").json()[0]["title"] == "哥吉拉-0.0"
    assert c.get("/api/suggest?q=").json() == []


# ---------------- 片單：投票、揪團、分享 ----------------
def test_list_vote_date_share():
    c = _new_user("lister")
    lid = c.post("/api/lists", json={"name": "週末"}).json()["id"]
    c.post(f"/api/lists/{lid}/items", json={"title_id": 3})
    assert c.post(f"/api/lists/{lid}/items/3/vote").status_code == 200
    assert c.get(f"/api/lists/{lid}").json()["items"][0]["votes"] == 1
    c.post(f"/api/lists/{lid}/items/3/vote")   # 再按一次取消
    assert c.get(f"/api/lists/{lid}").json()["items"][0]["votes"] == 0
    assert c.put(f"/api/lists/{lid}/date", json={"watch_date": "nope"}).status_code == 400
    c.put(f"/api/lists/{lid}/date", json={"watch_date": "2026-12-31T21:00"})
    token = c.post(f"/api/lists/{lid}/share").json()["token"]
    pub = client().get(f"/api/shared/{token}").json()
    assert pub["name"] == "週末" and pub["watch_date"].startswith("2026-12-31") and "id" not in pub
    assert _new_user("outsider").post(f"/api/lists/{lid}/items/3/vote").status_code == 403
    c.delete(f"/api/lists/{lid}/share")
    assert client().get(f"/api/shared/{token}").status_code == 404


def test_public_profile():
    p = client().get("/api/profile/bob").json()
    assert p["user"]["username"] == "bob" and len(p["titles"]) == 4
    assert "email" not in p["user"] and "pw_hash" not in str(p)
    assert client().get("/api/profile/nobody_xyz").status_code == 404


# ---------------- 最省訂閱組合 ----------------
def test_plan_savings_picks_cheapest():
    ids = [r["id"] for r in main.rows("SELECT id FROM titles WHERE id IN "
                                      "(SELECT title_id FROM availability WHERE access='sub')")]
    r = main.plan_savings(ids, {"netflix", "disney", "hbogo", "friday", "kktv", "prime", "catchplay"})
    used = {p["code"] for p in r["best_platforms"]}
    assert all(h["kind"] == "sub" and h["via"] in used for h in r["how"])
    assert r["current_missing"] == 0 and r["save"] > 0     # 全部都訂一定比最佳組合貴
    assert "KKTV" in r["cancel"] or "friDay影音" in r["cancel"] or "CATCHPLAY+" in r["cancel"]
    # 暴力法：任何能涵蓋全部的組合都不會更便宜
    import itertools
    plats = {p["code"]: p["price"] for p in main.rows("SELECT * FROM platforms WHERE code != 'cinema'")}
    need = [{a["platform"] for a in main.rows("SELECT platform FROM availability WHERE title_id=? AND access='sub'", i)}
            for i in ids]
    for n in range(len(plats) + 1):
        for combo in itertools.combinations(plats, n):
            if all(set(combo) & s for s in need):
                assert sum(plats[c] for c in combo) >= r["best_cost"]


def test_savings_uses_rent_when_cheaper():
    tid = main.rows("SELECT id FROM titles WHERE id NOT IN (SELECT title_id FROM availability WHERE access='sub') LIMIT 1")[0]["id"]
    main.conn.execute("INSERT OR REPLACE INTO availability VALUES (?,?,?,?,?)", (tid, "catchplay", "rent", 99, None))
    main.conn.commit()
    r = main.plan_savings([tid], set())
    assert r["best_cost"] == 99 and r["how"][0]["kind"] == "rent" and r["best_platforms"] == []
    main.conn.execute("DELETE FROM availability WHERE title_id=? AND platform='catchplay'", (tid,))
    main.conn.commit()


# ---------------- 下架提醒 ----------------
def test_leaving_alerts():
    from datetime import date, timedelta
    c = _new_user("alerted")
    c.put("/api/me/email", json={"email": "alerted@example.com"})
    tid = main.rows("SELECT title_id FROM availability WHERE access='sub' LIMIT 1")[0]["title_id"]
    plat = main.rows("SELECT platform FROM availability WHERE title_id=? AND access='sub'", tid)[0]["platform"]
    main.conn.execute("UPDATE availability SET leaving_on=? WHERE title_id=? AND platform=?",
                      ((date.today() + timedelta(days=3)).isoformat(), tid, plat))
    main.conn.commit()
    c.post(f"/api/titles/{tid}/status", json={"status": "want"})
    assert c.get("/api/alerts").json()[0]["title_id"] == tid
    main.send_leaving_alerts()
    assert any(to == "alerted@example.com" for to, _, _ in sent)
    n = len(sent)
    main.send_leaving_alerts()          # 同一部片不會重複寄
    assert len(sent) == n


# ---------------- PWA ----------------
def test_pwa_files():
    c = client()
    assert c.get("/manifest.webmanifest").json()["short_name"] == "影聚"
    assert c.get("/sw.js").status_code == 200
    assert c.get("/static/icon.svg").status_code == 200


# ---------------- 合併版新增：推薦上限、通知中心、搜尋排序、刪除短評、安全標頭、後台分析 ----------------
def test_referral_reward_capped_at_10():
    inviter = _new_user("capinviter")
    code = inviter.get("/api/me").json()["user"]["referral_code"]
    for i in range(12):
        main._attempts.clear()   # 避開註冊頻率限制（每小時 10 次）
        c = client()
        r = c.post("/api/register", json={"username": f"capfriend{i}", "password": "password123",
                                          "display_name": f"好友{i}", "ref": code})
        assert r.status_code == 200 and r.json()["referral_bonus"] == 7   # 新會員一定拿到獎勵
    me = inviter.get("/api/me").json()["user"]
    assert me["referrals"] == 12 and me["referral_rewarded"] == 10 and me["referral_cap"] == 10
    days = (main.datetime.fromisoformat(me["pro_until"]) - main.datetime.now(main.timezone.utc)).days
    assert 69 <= days <= 70   # 只領到 10 次 × 7 天
    texts = [n["text"] for n in inviter.get("/api/notifications").json()["items"] if n["kind"] == "referral"]
    assert len(texts) == 12 and sum("已達上限" in t for t in texts) == 2


def test_notifications_reaction_comment_and_read():
    a, b = _new_user("notifa"), _new_user("notifb")
    a.post("/api/titles/1/reviews", json={"body": "很好看的一部片", "spoiler": False})
    act = [x for x in a.get("/api/feed").json() if x["kind"] == "review"][0]
    b.post(f"/api/activities/{act['id']}/react", json={"emoji": "hype"})
    lid = a.post("/api/lists", json={"name": "通知測試"}).json()["id"]
    a.post(f"/api/lists/{lid}/members", json={"username": "notifb"})
    b.post(f"/api/lists/{lid}/comments", json={"body": "這週末一起看？"})
    n = a.get("/api/notifications").json()
    kinds = {i["kind"] for i in n["items"]}
    assert {"reaction", "comment"} <= kinds and n["unread"] >= 2
    a.post("/api/notifications/read")
    assert a.get("/api/notifications").json()["unread"] == 0
    assert client().get("/api/notifications").status_code == 401


def test_search_sort_options():
    c = _new_user("sorter")
    c.post("/api/titles/5/rating", json={"stars": 5})
    for sort in ("new", "popular", "rating", "leaving", "bogus; DROP TABLE users"):
        r = c.get("/api/search", params={"sort": sort})
        assert r.status_code == 200 and len(r.json()) == 25
    assert c.get("/api/search?sort=rating").json()[0]["id"] == 5
    assert client().get("/api/search").status_code == 200   # 使用者表還在、沒被注入


def test_delete_own_review_only():
    a, b = _new_user("revowner"), _new_user("revother")
    a.post("/api/titles/2/reviews", json={"body": "我的短評內容", "spoiler": False})
    rid = [r for r in a.get("/api/titles/2").json()["reviews"] if r["username"] == "revowner"][0]["id"]
    assert b.delete(f"/api/reviews/{rid}").status_code == 403
    assert a.delete(f"/api/reviews/{rid}").status_code == 200
    assert all(r["id"] != rid for r in a.get("/api/titles/2").json()["reviews"])
    assert a.delete(f"/api/reviews/{rid}").status_code == 404


def test_security_headers():
    r = client().get("/")
    h = r.headers
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"
    assert "script-src 'self'" in h["content-security-policy"] and "image.tmdb.org" in h["content-security-policy"]
    assert client().get("/api/search").headers["cache-control"] == "no-store"
    # CSP 裡的雜湊要和 index.html 的內嵌腳本一致，否則深色模式會失效
    import base64, hashlib
    html = open(main.BASE / "index.html", encoding="utf-8").read()
    script = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert main.INLINE_THEME_HASH == "sha256-" + digest
    assert not re.search(r"\son(error|click|load)=", open(main.BASE / "app.js", encoding="utf-8").read())


def test_admin_funnel_and_arpu():
    main.ADMIN_PASSWORD = "admin-test-pw"
    admin = client()
    admin.post("/api/admin/login", json={"password": "admin-test-pw"})
    s = admin.get("/api/admin/stats").json()
    assert [f["step"] for f in s["funnel"]] == ["註冊會員", "設定訂閱平台", "建立追劇清單", "點擊導流", "付費 Pro"]
    assert s["funnel"][0]["n"] >= s["funnel"][-1]["n"]
    assert "arpu" in s and "ratings" in s and "coupon_stats" in s and "top_referrers" in s


# ---------------- 喜好選表：推薦串流平台 ----------------
def test_quiz_recommend_for_guest_and_saves_for_user():
    g = client().get("/api/quiz/genres").json()
    assert len(g["genres"]) == 10 and all(x["count"] >= 0 for x in g["genres"])
    r = client().post("/api/quiz/recommend", json={"genres": ["scifi"], "kind": "series"}).json()
    assert r["best"] == "prime" and r["ranking"][0]["code"] == "prime" and r["ranking"][0]["count"] >= 1
    assert all(t["kind"] in ("影集", "實境節目", "紀錄片") for p in r["ranking"] for t in p["titles"])
    assert "cinema" not in [p["code"] for p in r["ranking"]]
    assert client().post("/api/quiz/recommend", json={"genres": ["nope"]}).status_code == 400
    assert client().post("/api/quiz/recommend", json={"genres": []}).status_code == 422
    c = _new_user("quizzer")
    c.put("/api/me/platforms", json={"platforms": ["netflix"]})
    r = c.post("/api/quiz/recommend", json={"genres": ["crime", "crime", "docu"], "kind": "any"}).json()
    assert r["best"] == "netflix" and r["ranking"][0]["owned"] and "已經訂閱" in r["tip"]
    assert c.get("/api/me/prefs").json()["prefs"]["genres"] == ["crime", "docu"]


def test_quiz_no_match_is_honest():
    r = client().post("/api/quiz/recommend", json={"genres": ["romance"], "kind": "series"}).json()
    assert r["best"] is None and "還沒有符合" in r["tip"]


# ---------------- 搜尋頁改版：/api/browse ----------------
def _browse(c=None, **p):
    return (c or client()).get("/api/browse", params=p)


def test_browse_facets_and_platform_counts():
    r = _browse().json()
    assert r["total"] == 25 and r["mode"] is None
    assert [f["value"] for f in r["facets"]["kind"]] == ["電影", "影集", "紀錄片", "綜藝／實境"]
    assert [f["value"] for f in r["facets"]["region"]] == ["台灣", "香港", "日本", "韓國", "歐美"]
    assert len(r["facets"]["genre"]) == 10 and len(r["facets"]["released"]) == 4
    plat = {f["value"]: f["count"] for f in r["facets"]["platform"]}
    assert plat["cinema"] == 18 and plat["hbogo"] == 0   # 沒作品的平台部數為 0（前端變灰）


def test_browse_union_within_and_intersection_across():
    both = _browse(region="台灣,香港").json()
    tw = _browse(region="台灣").json()["total"]
    hk = _browse(region="香港").json()["total"]
    assert both["total"] == tw + hk and both["mode"] == "filters"
    narrowed = _browse(region="台灣,香港", genre="劇情").json()
    assert 0 < narrowed["total"] < both["total"]
    assert all(t["region"] in ("台灣", "香港") and "劇情" in t["genres"] for t in narrowed["results"])
    # 同一類的部數不受自己這類已選條件影響
    assert {f["value"]: f["count"] for f in both["facets"]["region"]}["日本"] == 3


def test_browse_mood_tags_only_and_union():
    r = _browse().json()
    shown = [f["value"] for f in r["facets"]["tags"]]
    assert "全家一起看" in shown and "燒腦推理" in shown and "大銀幕必看" in shown
    assert not any(t in shown for t in ("國片", "港片", "恐怖片", "系列續集", "影展片", "韓綜", "紀錄片"))
    a = _browse(tags="全家一起看").json()["total"]
    b = _browse(tags="燒腦推理").json()["total"]
    both = _browse(tags="全家一起看,燒腦推理").json()
    assert both["mode"] == "tags" and max(a, b) <= both["total"] <= a + b
    assert [t["tag"] for t in client().get("/api/tags?mood=1").json()] == [t["tag"] for t in client().get("/api/tags?mood=1").json() if main.is_mood_tag(t["tag"])]


def test_browse_rejects_tags_and_filters_together():
    assert _browse(tags="爽片", region="台灣").status_code == 400


def test_browse_card_tag_maps_to_filter():
    r = _browse(tag="國片").json()
    assert r["selected"]["region"] == ["台灣"] and r["selected"]["tags"] == [] and r["mode"] == "filters"
    assert _browse(tag="恐怖片").json()["selected"]["genre"] == ["恐怖／驚悚"]
    assert _browse(tag="紀錄片").json()["selected"]["kind"] == ["紀錄片"]
    other = _browse(tag="影展片").json()
    assert other["selected"]["tags"] == ["影展片"] and other["total"] >= 1


def test_browse_keyword_platform_with_filters_and_suggestions():
    r = _browse(q="哥吉拉", platform="cinema", region="日本").json()
    assert r["total"] == 1
    zero = _browse(region="韓國", genre="愛情").json()
    assert zero["total"] == 0 and zero["suggestions"]
    assert {s["value"] for s in zero["suggestions"]} <= {"韓國", "愛情"} and all(s["count"] > 0 for s in zero["suggestions"])


def test_browse_release_buckets_from_today():
    assert main._release_bucket(None) is None
    today = main.datetime.now(main.timezone(main.timedelta(hours=8))).date()
    assert main._release_bucket((today + main.timedelta(days=3)).isoformat()) == "即將上映"
    assert main._release_bucket((today - main.timedelta(days=14)).isoformat()) == "近 2 週"
    assert main._release_bucket((today - main.timedelta(days=15)).isoformat()) == "2 週～1 個月"
    assert main._release_bucket((today - main.timedelta(days=40)).isoformat()) == "1 個月以上"


def test_region_backfilled_for_old_database(tmp_path):
    import sqlite3
    import db as dbm
    old = tmp_path / "old.db"
    conn = sqlite3.connect(old)
    conn.executescript("CREATE TABLE titles (id INTEGER PRIMARY KEY, title TEXT NOT NULL); "
                       "INSERT INTO titles (title) VALUES ('哥吉拉-0.0'), ('黑潮');")
    conn.commit()
    conn.close()
    conn = sqlite3.connect(old)
    conn.executescript(dbm.SCHEMA)
    dbm._migrate(conn)
    got = dict(conn.execute("SELECT title, region FROM titles").fetchall())
    assert got == {"哥吉拉-0.0": "日本", "黑潮": None}
