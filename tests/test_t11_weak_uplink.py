# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T11 H4 guards: weak-uplink upload behaviour (frontend XHR + slow chunks)."""

from __future__ import annotations

import io
import json
import os
import random
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from afterglow import sessions
from afterglow.config import Settings
from afterglow.main import create_app
from support import (
    api_login,
    complete_upload,
    init_upload,
    put_chunk,
    wait_for_upload_final,
)

ROOT = Path(__file__).resolve().parent.parent
NODE = os.environ.get("T11_NODE") or shutil.which("node") or "node"


def test_t11_h4_frontend_weak_uplink_behaviour():
    script = ROOT / "tests" / "t11_upload_behavior.cjs"
    result = subprocess.run(
        [NODE, str(script)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, (
        f"weak-uplink behaviour failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["ok"] is True
    assert payload["attempts"] == {"0": 1, "1": 1, "2": 2}
    assert payload["drops"] == 2
    assert payload["aborts"] == 0
    assert payload["resultId"] == 42


def _noisy_jpeg(size=(1200, 900)) -> bytes:
    width, height = size
    raw = random.Random(20261221).randbytes(width * height * 3)
    image = Image.frombytes("RGB", size, raw)
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=82)
    data = buf.getvalue()
    assert len(data) > 2 * 262144, f"fixture too small: {len(data)} bytes"
    return data


def _settings(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    return Settings()


def test_t11_h4_slow_chunk_gaps_keep_session_and_missing_contract(monkeypatch, tmp_path):
    clock = [datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr(sessions, "utc_now", lambda: clock[0])
    settings = _settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        created = client.post("/api/v1/admin/events", json={"name": "Slow Chunks"})
        assert created.status_code == 201, created.text
        event_id = created.json()["id"]

        payload = _noisy_jpeg()
        init = init_upload(client, event_id, "slow.jpg", len(payload), "Alex")
        assert init.status_code == 201, init.text
        body = init.json()
        # Server weak-uplink fix: new sessions use 256 KB chunks, not 1 MB.
        assert body["chunk_size"] == 262144
        session_id = body["session_id"]
        chunk_size = body["chunk_size"]
        chunks = [
            payload[offset : offset + chunk_size]
            for offset in range(0, len(payload), chunk_size)
        ]
        assert len(chunks) >= 3

        assert put_chunk(client, event_id, session_id, 0, chunks[0]).status_code == 200
        # A 45s per-chunk upload plus long 30-minute gaps: the 24h session
        # stays alive and reports the same missing_chunks contract.
        clock[0] += timedelta(seconds=45)
        clock[0] += timedelta(minutes=30)
        status = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
        assert status.status_code == 200
        assert status.json()["state"] == "open"
        assert status.json()["received_chunks"] == [0]

        missing = complete_upload(client, event_id, session_id)
        assert missing.status_code == 409
        error = missing.json()["error"]
        assert error["code"] == "chunks_missing"
        assert error["missing_chunks"] == list(range(1, len(chunks)))
        assert "missing" not in error
        after_missing = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
        assert after_missing.json()["state"] == "open"
        assert after_missing.json()["received_chunks"] == [0]

        for index in range(1, len(chunks)):
            clock[0] += timedelta(minutes=30)
            info = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
            assert info.status_code == 200
            assert info.json()["state"] == "open"
            assert info.json()["received_chunks"] == list(range(index))
            put = put_chunk(client, event_id, session_id, index, chunks[index])
            assert put.status_code == 200, put.text

        done = complete_upload(client, event_id, session_id)
        assert done.status_code == 201, done.text
        final = wait_for_upload_final(client, event_id, done.json()["id"])
        assert final["status"] == "active"
        assert final["task_state"] == "done"
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
