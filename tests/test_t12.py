# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T12 hardening and hygiene checks (R7-R14)."""

from __future__ import annotations

import io
import sqlite3
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import api_login, upload_bytes


def test_r7_sqlite_wal_and_busy_timeout(tmp_path: Path):
    db = Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")
    with db._connect() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        timeout_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert str(mode).lower() == "wal"
    assert int(timeout_ms) == 30000


def test_r7_sqlite_connection_closed_after_use(tmp_path: Path):
    db = Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")
    with db._connect() as conn:
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_r7_concurrent_writes_no_locked_error(tmp_path: Path):
    db = Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")
    event = db.create_event("ev-wal", "WAL Test", None)
    assert event["id"] == "ev-wal"
    errors: list[Exception] = []
    threads = []

    def worker(idx: int) -> None:
        try:
            for n in range(15):
                db.add_message("ev-wal", f"Guest{idx}", f"msg-{idx}-{n}")
        except Exception as exc:  # pragma: no cover - surfaced by assertion
            errors.append(exc)

    for i in range(6):
        t = threading.Thread(target=worker, args=(i,))
        t.start()
        threads.append(t)
    for t in threads:
        t.join(timeout=20)
    assert not errors, errors
    assert db.count_messages("ev-wal") == 90


def _make_settings(monkeypatch, root: Path, *, admin_password: str = "test-admin-password") -> Settings:
    if admin_password:
        monkeypatch.setenv("ADMIN_PASSWORD", admin_password)
    else:
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("CONFIG_DIR", str(root / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(root / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    return Settings()


def _jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (60, 120, 180)).save(buf, "JPEG")
    return buf.getvalue()


def test_r8_security_headers_on_spa_api_and_media(monkeypatch, tmp_path: Path):
    settings = _make_settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        created = client.post("/api/v1/admin/events", json={"name": "Headers"})
        assert created.status_code == 201, created.text
        event_id = created.json()["id"]
        uploaded = upload_bytes(
            client, event_id, _jpeg_bytes(), filename="h.jpg", nickname="Alex"
        )
        assert uploaded.status_code == 200, uploaded.text
        media_url = uploaded.json()["media"]["thumb"]

        for path in ("/healthz", f"/e/{event_id}", f"/e/{event_id}/screen", media_url):
            resp = client.get(path)
            assert resp.status_code == 200, (path, resp.status_code)
            assert resp.headers.get("referrer-policy") == "no-referrer", path
            assert resp.headers.get("x-frame-options") == "DENY", path
            assert resp.headers.get("x-content-type-options") == "nosniff", path
            csp = resp.headers.get("content-security-policy", "")
            assert "frame-ancestors 'none'" in csp, (path, csp)
            assert "base-uri 'self'" in csp, (path, csp)
            assert "default-src 'self'" in csp, (path, csp)
            assert "img-src 'self' data: blob:" in csp, (path, csp)
            assert "media-src 'self' blob:" in csp, (path, csp)
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
