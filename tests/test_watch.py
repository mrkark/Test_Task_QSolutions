"""Unit tests for Internship Task 6: shareable HTML5 video player & opaque tokens."""

from __future__ import annotations

import hashlib
import hmac
import json
from unittest.mock import MagicMock, patch

import pytest

import make_video_links
import video_links
import web_service


SECRET = "unit-test-secret-key"


class _MockCursor:
    def __init__(self, fetchone_results=None, fetchall_results=None):
        self.executed = []
        self._fetchone = list(fetchone_results or [])
        self._fetchall = list(fetchall_results or [])

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchone(self):
        return self._fetchone.pop(0) if self._fetchone else None

    def fetchall(self):
        return self._fetchall.pop(0) if self._fetchall else []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _MockConn:
    def __init__(self, cursor):
        self.cursor_obj = cursor
        self.commits = 0

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        self.commits += 1

    def close(self):
        pass


@pytest.fixture
def client():
    web_service.app.config["TESTING"] = True
    return web_service.app.test_client()


@pytest.fixture
def secret(monkeypatch):
    monkeypatch.setenv("VIDEO_LINK_SECRET", SECRET)
    return SECRET


# ---------------------------------------------------------------------------
# Token generation / helpers
# ---------------------------------------------------------------------------


def test_generate_link_token_is_keyed_hmac_sha256(secret):
    token = web_service.generate_link_token(123, secret=SECRET)
    expected = hmac.new(SECRET.encode(), b"123", hashlib.sha256).hexdigest()
    assert token == expected
    assert len(token) == 64
    # Must NOT be a plain enumerable SHA256(id).
    assert token != hashlib.sha256(b"123").hexdigest()


def test_generate_link_token_neighbouring_ids_differ_and_need_secret(monkeypatch):
    tokens = {i: web_service.generate_link_token(i, secret=SECRET) for i in (122, 123, 124)}
    assert len(set(tokens.values())) == 3
    assert web_service.generate_link_token(123, secret=SECRET) == tokens[123]

    monkeypatch.delenv("VIDEO_LINK_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        web_service.generate_link_token(123)
    with pytest.raises(RuntimeError):
        web_service.generate_link_token(123, secret="   ")


def test_video_mime_types():
    assert video_links.get_video_mime_type("http://x/media/a.webm") == "video/webm"
    assert video_links.get_video_mime_type("http://x/media/a.mp4?token=1") == "video/mp4"
    assert video_links.get_video_mime_type("/media/A.MP4") == "video/mp4"
    assert video_links.get_video_mime_type("/media/unknown.bin") == "video/webm"


def test_sanitize_watch_seconds():
    assert video_links.sanitize_watch_seconds(0) == 0.0
    assert video_links.sanitize_watch_seconds(12.5) == 12.5
    assert video_links.sanitize_watch_seconds(9999999) == float(video_links.MAX_WATCH_SECONDS)
    for bad in (None, True, False, "12", -1, -0.1, float("nan"), float("inf"), [], {}):
        assert video_links.sanitize_watch_seconds(bad) is None


# ---------------------------------------------------------------------------
# GET /watch
# ---------------------------------------------------------------------------


def test_watch_missing_and_blank_id_returns_400(client, monkeypatch):
    db_mock = MagicMock()
    monkeypatch.setattr(web_service, "get_db", db_mock)

    resp = client.get("/watch")
    assert resp.status_code == 400
    assert "id" in resp.get_data(as_text=True).lower()

    resp_blank = client.get("/watch", query_string={"id": "   "})
    assert resp_blank.status_code == 400
    db_mock.assert_not_called()


def test_watch_unknown_token_returns_generic_404(client, monkeypatch):
    token = "f" * 64
    cursor = _MockCursor(fetchone_results=[None])
    conn = _MockConn(cursor)
    monkeypatch.setattr(web_service, "get_db", lambda: conn)

    resp = client.get("/watch", query_string={"id": token})
    assert resp.status_code == 404
    body = resp.get_data(as_text=True)
    assert "invalid or unknown" in body.lower()
    assert token not in body
    # Lookup uses a single parameterized query with %s placeholders.
    sql, params = cursor.executed[0]
    assert "JOIN videos" in sql
    assert "c.link_token = %s" in sql
    assert params == (token,)
    assert token not in sql


def test_watch_valid_token_renders_native_video_and_endscreen(client, monkeypatch):
    token = "a" * 64
    row = {
        "id": 123,
        "company_name": "ACME GmbH",
        "video_url": "http://localhost:8000/media/ACME_GmbH.webm",
    }
    cursor = _MockCursor(fetchone_results=[row])
    conn = _MockConn(cursor)
    monkeypatch.setattr(web_service, "get_db", lambda: conn)

    resp = client.get("/watch", query_string={"id": token})
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    assert "<video" in html and 'id="player"' in html
    assert "controls" in html
    assert '<source src="http://localhost:8000/media/ACME_GmbH.webm" type="video/webm">' in html
    assert "ACME GmbH" in html
    assert '<div id="endscreen" hidden>' in html
    assert 'href="https://demo.magento.qaddress.com"' in html
    assert "Try our Demo Shop" in html
    assert token in html
    # Raw sequential id is never exposed on the page.
    assert "123" not in html
    # Vanilla JS behaviors: beacon/keepalive reporting + buffering/seek exclusion.
    for marker in (
        "navigator.sendBeacon",
        "keepalive: true",
        "pagehide",
        "beforeunload",
        "seeking",
        "waiting",
        "pause",
        "play",
        "ended",
        "endscreen.hidden = false",
    ):
        assert marker in html


def test_watch_mp4_mime_type(client, monkeypatch):
    token = "b" * 64
    row = {
        "id": 7,
        "company_name": "MP4 Corp",
        "video_url": "http://localhost:8000/media/MP4_Corp.mp4",
    }
    cursor = _MockCursor(fetchone_results=[row])
    monkeypatch.setattr(web_service, "get_db", lambda: _MockConn(cursor))

    resp = client.get("/watch", query_string={"id": token})
    assert resp.status_code == 200
    assert '<source src="http://localhost:8000/media/MP4_Corp.mp4" type="video/mp4">' in resp.get_data(as_text=True)


# ---------------------------------------------------------------------------
# POST /watch_progress
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("seconds", [0, 0.1, 2.5, 5, 5.0, -0])
def test_watch_progress_ignores_views_up_to_five_seconds(client, monkeypatch, seconds):
    db_mock = MagicMock()
    monkeypatch.setattr(web_service, "get_db", db_mock)

    resp = client.post("/watch_progress", json={"token": "a" * 64, "seconds": seconds})
    assert resp.status_code == 200
    assert resp.get_json()["counted"] is False
    db_mock.assert_not_called()


def test_watch_progress_records_longest_view_for_valid_token(client, monkeypatch):
    token = "c" * 64
    cursor = _MockCursor(fetchone_results=[{"video_opened": 12}])
    conn = _MockConn(cursor)
    monkeypatch.setattr(web_service, "get_db", lambda: conn)

    resp = client.post("/watch_progress", json={"token": token, "seconds": 12.5})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["counted"] is True
    assert body["video_opened"] == 12
    sql, params = cursor.executed[0]
    assert "UPDATE companies" in sql
    assert "GREATEST(video_opened, %s)" in sql
    assert "WHERE link_token = %s" in sql
    assert params == (12.5, token)
    assert token not in sql
    assert conn.commits == 1


def test_watch_progress_unknown_token_returns_404(client, monkeypatch):
    cursor = _MockCursor(fetchone_results=[None])
    conn = _MockConn(cursor)
    monkeypatch.setattr(web_service, "get_db", lambda: conn)

    resp = client.post("/watch_progress", json={"token": "d" * 64, "seconds": 9})
    assert resp.status_code == 404
    assert "error" in resp.get_json()


def test_watch_progress_accepts_sendbeacon_text_payload(client, monkeypatch):
    token = "e" * 64
    cursor = _MockCursor(fetchone_results=[{"video_opened": 8}])
    conn = _MockConn(cursor)
    monkeypatch.setattr(web_service, "get_db", lambda: conn)

    payload = json.dumps({"token": token, "seconds": 8.1})
    resp = client.post("/watch_progress", data=payload, content_type="text/plain;charset=UTF-8")
    assert resp.status_code == 200
    assert cursor.executed[0][1] == (8.1, token)


def test_watch_progress_clamps_absurd_seconds_and_rejects_invalid(client, monkeypatch):
    token = "f" * 64
    cursor = _MockCursor(fetchone_results=[{"video_opened": 86400}])
    conn = _MockConn(cursor)
    monkeypatch.setattr(web_service, "get_db", lambda: conn)

    resp = client.post("/watch_progress", json={"token": token, "seconds": 10 ** 9})
    assert resp.status_code == 200
    assert cursor.executed[0][1][0] == float(video_links.MAX_WATCH_SECONDS)

    db_mock = MagicMock()
    monkeypatch.setattr(web_service, "get_db", db_mock)
    for bad in (None, "12", True, -5, float("nan"), float("inf")):
        raw = json.dumps({"token": token, "seconds": bad})
        r = client.post("/watch_progress", data=raw, content_type="application/json")
        assert r.status_code == 400, bad
    assert client.post("/watch_progress", json={"seconds": 7}).status_code == 400
    assert client.post("/watch_progress", data="not-json", content_type="application/json").status_code == 400
    db_mock.assert_not_called()


# ---------------------------------------------------------------------------
# make_video_links.py
# ---------------------------------------------------------------------------


def test_make_video_links_creates_and_skips_existing(secret):
    rows = [
        {"id": 123, "company_name": "ACME GmbH", "link_token": None},
        {"id": 124, "company_name": "Beta Shop", "link_token": "existing-token"},
    ]
    cursor = _MockCursor(fetchall_results=[rows])
    conn = _MockConn(cursor)

    results = make_video_links.generate_video_links(
        conn, base_url="http://localhost:8000/", force=False
    )

    expected_token = hmac.new(SECRET.encode(), b"123", hashlib.sha256).hexdigest()
    assert len(results) == 2
    assert results[0]["action"] == "created"
    assert results[0]["token"] == expected_token
    assert results[0]["url"] == f"http://localhost:8000/watch?id={expected_token}"
    assert results[1]["action"] == "skipped"
    assert results[1]["token"] == "existing-token"
    assert results[1]["url"] == "http://localhost:8000/watch?id=existing-token"

    # ALTER migration + SELECT + only one UPDATE (for the tokenless company).
    sql_statements = [sql for sql, _ in cursor.executed]
    assert any("ADD COLUMN IF NOT EXISTS link_token" in sql for sql in sql_statements)
    assert any("JOIN videos" in sql for sql in sql_statements)
    updates = [(sql, params) for sql, params in cursor.executed if "UPDATE companies SET link_token" in sql]
    assert len(updates) == 1
    assert updates[0][1] == (expected_token, 123)


def test_make_video_links_force_regenerates_and_company_filter(secret, monkeypatch):
    rows = [{"id": 124, "company_name": "Beta Shop", "link_token": "old-token"}]
    cursor = _MockCursor(fetchall_results=[rows])
    conn = _MockConn(cursor)

    results = make_video_links.generate_video_links(
        conn, base_url=None, company="Beta Shop", force=True
    )

    expected_token = hmac.new(SECRET.encode(), b"124", hashlib.sha256).hexdigest()
    assert results[0]["action"] == "regenerated"
    assert results[0]["token"] == expected_token
    assert results[0]["token"] != "old-token"

    select_calls = [(sql, params) for sql, params in cursor.executed if "SELECT c.id" in sql]
    assert select_calls and select_calls[0][1] == ("Beta Shop",)
    updates = [(sql, params) for sql, params in cursor.executed if "UPDATE companies SET link_token" in sql]
    assert updates[0][1] == (expected_token, 124)


def test_make_video_links_base_url_env_fallback(secret, monkeypatch):
    monkeypatch.setenv("VIDEO_BASE_URL", "https://videos.example.test/")
    assert make_video_links.resolve_base_url() == "https://videos.example.test"
    assert make_video_links.resolve_base_url("http://override:8000/") == "http://override:8000"


def test_make_video_links_cli_requires_secret(monkeypatch, capsys):
    monkeypatch.delenv("VIDEO_LINK_SECRET", raising=False)
    rc = make_video_links.main(["--base-url", "http://localhost:8000"])
    assert rc == 1
    assert "VIDEO_LINK_SECRET" in capsys.readouterr().err


def test_make_video_links_cli_prints_links(secret, monkeypatch, capsys):
    rows = [{"id": 5, "company_name": "ACME GmbH", "link_token": None}]
    cursor = _MockCursor(fetchall_results=[rows])
    conn = _MockConn(cursor)
    monkeypatch.setattr(make_video_links, "get_connection", lambda **kwargs: conn)

    rc = make_video_links.main(["--company", "ACME GmbH", "--base-url", "http://localhost:8000"])
    assert rc == 0
    out = capsys.readouterr().out
    expected_token = hmac.new(SECRET.encode(), b"5", hashlib.sha256).hexdigest()
    assert f"http://localhost:8000/watch?id={expected_token}" in out
    assert "ACME GmbH" in out


# ---------------------------------------------------------------------------
# Dashboard / admin share-links endpoints
# ---------------------------------------------------------------------------


def test_dashboard_and_share_links_api(client, secret, monkeypatch):
    video_row = {
        "id": 10,
        "company_name": "O'Reilly GmbH",
        "file_path": "/app/uploads/O_Reilly_GmbH.webm",
        "video_url": "http://localhost:8000/media/O_Reilly_GmbH.webm",
        "processed_video_url": None,
        "sidecar_path": None,
        "created_at": None,
        "updated_at": None,
    }
    share_row = {
        "company_name": "O'Reilly GmbH",
        "web": "https://oreilly.example",
        "company_status": 0,
        "link_token": "a" * 64,
        "video_opened": 18,
        "company_updated_at": None,
        "video_url": "http://localhost:8000/media/O_Reilly_GmbH.webm",
        "processed_video_url": None,
        "video_updated_at": None,
        "in_companies": True,
        "has_video": True,
    }
    cursor = _MockCursor(fetchall_results=[[video_row], [share_row], [share_row]])
    monkeypatch.setattr(web_service, "get_db", lambda: _MockConn(cursor))

    dash = client.get("/")
    assert dash.status_code == 200
    html = dash.get_data(as_text=True)
    for marker in (
        'id="playerSection"',
        'id="playerVideo"',
        'id="queryCompanyInput"',
        "window.closePlayer = closePlayer;",
        'id="linksTableBody"',
        'id="confirmDialog"',
    ):
        assert marker in html
    assert SECRET not in html

    redir = client.get("/links")
    assert redir.status_code == 302
    assert "/?tab=links" in redir.headers["Location"]

    api = client.get("/api/share_links")
    assert api.status_code == 200
    data = api.get_json()
    assert data["secret_configured"] is True
    assert data["stats"]["active_links"] == 1
    assert data["stats"]["watched_count"] == 1
    assert data["items"][0]["watch_url"].endswith(f"/watch?id={'a' * 64}")
    assert data["items"][0]["video_opened"] == 18
    assert "id" not in data["items"][0]


def test_generate_video_links_api_validates_secret_and_hides_id(client, monkeypatch):
    monkeypatch.delenv("VIDEO_LINK_SECRET", raising=False)
    r_missing = client.post("/api/video_links/generate", json={"force": False})
    assert r_missing.status_code == 400
    assert "VIDEO_LINK_SECRET" in r_missing.get_json()["error"]

    monkeypatch.setenv("VIDEO_LINK_SECRET", SECRET)
    cursor = _MockCursor(fetchall_results=[[{"id": 42, "company_name": "ACME GmbH", "link_token": None}]])
    conn = _MockConn(cursor)
    monkeypatch.setattr(web_service, "get_db", lambda: conn)

    resp = client.post("/api/video_links/generate", json={"company_name": "ACME GmbH", "force": False})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["created"] == 1
    assert body["total"] == 1
    assert "id" not in body["items"][0]
    expected = hmac.new(SECRET.encode(), b"42", hashlib.sha256).hexdigest()
    assert body["items"][0]["token"] == expected
    assert body["items"][0]["url"].endswith(f"/watch?id={expected}")
    assert SECRET not in json.dumps(body)
