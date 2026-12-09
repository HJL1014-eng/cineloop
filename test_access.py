"""私人展示模式（access.py）的測試。"""
import os
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "test.db"))
os.environ["DISABLE_BACKGROUND"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

import access  # noqa: E402


def test_open_when_no_key():
    access.KEY = ""
    c = TestClient(access.app)
    r = c.get("/")
    assert r.status_code == 200 and r.headers["x-robots-tag"] == "noindex, nofollow"
    assert "Disallow: /" in c.get("/robots.txt").text


def test_gate_with_key():
    access.KEY = "secret-demo-key-123"
    access._fails.clear()
    try:
        c = TestClient(access.app)
        assert c.get("/").status_code == 403
        assert c.get("/api/search").status_code == 401
        assert c.get("/?key=wrong").status_code == 403
        r = c.get("/?key=secret-demo-key-123&x=1", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/?x=1"
        assert "secret-demo-key-123" not in r.headers["set-cookie"]
        assert c.get("/").status_code == 200                 # cookie 記住了
        assert c.get("/api/search").status_code == 200
        assert TestClient(access.app).get("/api/search").status_code == 401   # 別人還是進不去
        assert TestClient(access.app).get("/robots.txt").status_code == 200
        # 一直猜錯會被擋
        g = TestClient(access.app)
        codes = [g.get(f"/?key=guess{i}").status_code for i in range(12)]
        assert 429 in codes
    finally:
        access.KEY = ""
