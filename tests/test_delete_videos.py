"""Unit and endpoint tests for partial and full company video deletion."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

import delete_videos
import web_service


class _MockCursor:
    def __init__(self, fetchall_queue):
        self._queue = list(fetchall_queue)
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchall(self):
        return self._queue.pop(0) if self._queue else []

    def fetchone(self):
        rows = self._queue.pop(0) if self._queue else []
        return rows[0] if rows else None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _MockConn:
    def __init__(self, fetchall_queue):
        self.cursor_obj = _MockCursor(fetchall_queue)
        self.committed = False

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        self.committed = True


def test_build_where_clause_requires_target():
    with pytest.raises(ValueError):
        delete_videos._build_where_clause()


def test_build_where_clause_partial_filters():
    where_sql, params = delete_videos._build_where_clause(
        companies=["Acme GmbH", "Beta"],
        ids=[1, 2],
        pattern="Shop",
    )
    assert "company_name = ANY(%s)" in where_sql
    assert "id = ANY(%s)" in where_sql
    assert "company_name ILIKE %s" in where_sql
    assert params == [["Acme GmbH", "Beta"], [1, 2], "%Shop%"]


def test_build_where_clause_all():
    where_sql, params = delete_videos._build_where_clause(delete_all=True)
    assert where_sql == ""
    assert params == []


def test_delete_videos_in_db_dry_run_and_files(tmp_path):
    orig = tmp_path / "Acme.webm"
    zoomed = tmp_path / "Acme.zoomed.webm"
    sidecar = tmp_path / "Acme.webm.zoom.json"
    for f in (orig, zoomed, sidecar):
        f.write_bytes(b"data")

    row = {
        "id": 7,
        "company_name": "Acme",
        "file_path": str(orig),
        "video_url": "http://localhost:8000/media/Acme.webm",
        "processed_video_url": "http://localhost:8000/media/Acme.zoomed.webm",
        "sidecar_path": str(sidecar),
    }
    conn = _MockConn([[row]])

    res = delete_videos.delete_videos_in_db(
        conn,
        companies=["Acme"],
        delete_files=True,
        dry_run=True,
    )
    assert res["dry_run"] is True
    assert res["matched_count"] == 1
    assert res["deleted_count"] == 0
    assert len(res["removed_files"]) == 3
    assert not conn.committed
    assert orig.exists() and zoomed.exists() and sidecar.exists()


def test_delete_videos_in_db_only_processed_removes_zoomed_only(tmp_path):
    orig = tmp_path / "Acme.webm"
    zoomed = tmp_path / "Acme.zoomed.webm"
    sidecar = tmp_path / "Acme.webm.zoom.json"
    for f in (orig, zoomed, sidecar):
        f.write_bytes(b"data")

    row = {
        "id": 7,
        "company_name": "Acme",
        "file_path": str(orig),
        "video_url": "http://localhost:8000/media/Acme.webm",
        "processed_video_url": "http://localhost:8000/media/Acme.zoomed.webm",
        "sidecar_path": str(sidecar),
    }
    conn = _MockConn([[row], [{"id": 7, "company_name": "Acme"}]])

    res = delete_videos.delete_videos_in_db(
        conn,
        companies=["Acme"],
        only_processed=True,
        delete_files=True,
    )
    assert res["deleted_count"] == 1
    assert res["only_processed"] is True
    assert conn.committed
    sql_update = conn.cursor_obj.executed[1][0]
    assert "UPDATE videos" in sql_update
    assert "processed_video_url = NULL" in sql_update
    assert orig.exists()
    assert sidecar.exists()
    assert not zoomed.exists()


def test_delete_videos_in_db_full_delete_with_files(tmp_path):
    orig = tmp_path / "Beta.webm"
    zoomed = tmp_path / "Beta.zoomed.webm"
    for f in (orig, zoomed):
        f.write_bytes(b"data")

    row = {
        "id": 9,
        "company_name": "Beta",
        "file_path": str(orig),
        "video_url": "http://localhost:8000/media/Beta.webm",
        "processed_video_url": None,
        "sidecar_path": None,
    }
    conn = _MockConn([[row], [{"id": 9, "company_name": "Beta"}]])

    res = delete_videos.delete_videos_in_db(
        conn,
        delete_all=True,
        delete_files=True,
    )
    assert res["deleted_count"] == 1
    assert conn.committed
    sql_delete = conn.cursor_obj.executed[1][0]
    assert "DELETE FROM videos" in sql_delete
    assert not orig.exists()
    assert not zoomed.exists()


def test_web_service_delete_videos_requires_selector():
    client = web_service.app.test_client()
    resp = client.delete("/videos")
    assert resp.status_code == 400


def test_web_service_delete_videos_partial_and_safe_file_removal(tmp_path, monkeypatch):
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    outside = tmp_path / "outside.webm"
    outside.write_bytes(b"keep")
    inside = upload_dir / "Target.webm"
    inside.write_bytes(b"remove")

    monkeypatch.setattr(web_service, "UPLOAD_FOLDER", str(upload_dir))
    web_service.app.config["UPLOAD_FOLDER"] = str(upload_dir)

    mock_db = _MockConn([
        [
            {"id": 1, "company_name": "Target", "file_path": str(inside), "sidecar_path": str(outside)},
        ],
        [{"id": 1, "company_name": "Target"}],
    ])

    with patch("web_service.get_db", return_value=mock_db):
        client = web_service.app.test_client()
        resp = client.delete("/videos?company_name=Target&delete_files=1")

    assert resp.status_code == 200
    data = resp.get_json()
    assert data["deleted_count"] == 1
    assert not inside.exists()
    assert outside.exists()


def test_web_service_delete_single_video_not_found():
    mock_db = _MockConn([[]])
    with patch("web_service.get_db", return_value=mock_db):
        client = web_service.app.test_client()
        resp = client.delete("/videos/999")
    assert resp.status_code == 404
