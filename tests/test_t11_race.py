# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T11 H5: deterministic concurrent-complete interleavings (CI runs 3x).

The H-4 race is forced with explicit barriers on the database hooks instead
of hoping two requests collide.  Two orders are covered:

  1. winner assembles/cleans the partial chunks before the loser checks chunks;
  2. loser checks while the winner has claimed the session (completing).

No interleaving may ever return chunks_missing to the loser.  A loser that
sees the session still completing gets 409 session_busy; a loser arriving
after completion gets the idempotent 201 response for the same upload.
"""

from __future__ import annotations

import io
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import api_login, init_upload, put_chunk


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (40, 120, 180)).save(buf, "JPEG")
    return buf.getvalue()


def _setup(monkeypatch, root: Path):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("CONFIG_DIR", str(root / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(root / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    settings = Settings()
    app = create_app(settings)
    client = TestClient(app)
    api_login(client)
    created = client.post("/api/v1/admin/events", json={"name": "T11 Race"})
    assert created.status_code == 201, created.text
    event_id = created.json()["id"]
    payload = _jpeg()
    init = init_upload(client, event_id, "race.jpg", len(payload), "Alex")
    assert init.status_code == 201, init.text
    session_id = init.json()["session_id"]
    put = put_chunk(client, event_id, session_id, 0, payload)
    assert put.status_code == 200, put.text
    return settings, app, event_id, session_id


def _stop(app) -> None:
    app.state.worker.stop()
    if getattr(app.state.worker, "_thread", None):
        app.state.worker._thread.join(timeout=5)


def _start_request(app, url: str, box: dict, done: threading.Event):
    def run():
        try:
            box["response"] = TestClient(app).post(url)
        except Exception as exc:  # pragma: no cover - surfaced by assertion
            box["error"] = exc
        finally:
            done.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def _complete_url(event_id: str, session_id: str) -> str:
    return f"/api/v1/events/{event_id}/uploads/{session_id}/complete"


def _assert_single_upload(settings, event_id: str) -> None:
    db = Database(settings.db_path, settings.upload_dir)
    rows = [
        row
        for row in db.list_uploads(event_id)
        if row["original_filename"] == "race.jpg"
    ]
    assert len(rows) == 1, rows


def _assert_loser_busy_or_same_upload(loser, winner) -> None:
    assert loser.status_code in (201, 409), loser.text
    if loser.status_code == 201:
        # Loser arrived after the winner finished: completed sessions are
        # idempotent and return the same upload, never a second row.
        assert loser.json()["id"] == winner.json()["id"]
    else:
        assert loser.json()["error"]["code"] == "session_busy", loser.text
    body = loser.json()
    assert body.get("error", {}).get("code") != "chunks_missing"


def test_t11_h5_winner_cleans_before_loser_chunk_check(monkeypatch, tmp_path):
    settings, app, event_id, session_id = _setup(
        monkeypatch, tmp_path / "order1"
    )
    try:
        db: Database = app.state.db
        original_get = db.get_upload_session
        loser_at_top = threading.Event()
        release_loser = threading.Event()
        calls = 0
        guard = threading.Lock()

        def hooked_get(*args, **kwargs):
            nonlocal calls
            row = original_get(*args, **kwargs)
            with guard:
                calls += 1
                call_no = calls
            if call_no == 1:
                # First request (the eventual loser) captured an open session;
                # hold it right after the top-of-endpoint read.
                loser_at_top.set()
                assert release_loser.wait(timeout=15), "winner did not release loser"
            return row

        monkeypatch.setattr(db, "get_upload_session", hooked_get)

        loser_box: dict = {}
        loser_done = threading.Event()
        loser_thread = _start_request(
            app,
            _complete_url(event_id, session_id),
            loser_box,
            loser_done,
        )
        assert loser_at_top.wait(timeout=10), "loser did not reach session read"

        # Winner runs to completion (assembles and cleans the partial chunks)
        # while the loser is still holding its stale open-session snapshot.
        winner = TestClient(app).post(_complete_url(event_id, session_id))
        assert winner.status_code == 201, winner.text
        assert not (settings.upload_dir / "lost-chunks").exists()

        release_loser.set()
        assert loser_done.wait(timeout=15), "loser did not finish"
        loser_thread.join(timeout=5)
        assert "error" not in loser_box, loser_box["error"]
        loser = loser_box["response"]
        _assert_loser_busy_or_same_upload(loser, winner)
        _assert_single_upload(settings, event_id)
    finally:
        _stop(app)


def test_t11_h5_loser_checks_chunks_while_winner_claims(monkeypatch, tmp_path):
    settings, app, event_id, session_id = _setup(
        monkeypatch, tmp_path / "order2"
    )
    try:
        db: Database = app.state.db
        original_claim = db.claim_session_complete
        winner_claimed = threading.Event()
        release_winner = threading.Event()
        successful_claims = 0
        guard = threading.Lock()

        def hooked_claim(*args, **kwargs):
            nonlocal successful_claims
            claimed = original_claim(*args, **kwargs)
            if claimed:
                with guard:
                    successful_claims += 1
                    claim_no = successful_claims
                if claim_no == 1:
                    # Winner holds the completing claim; partial chunks are
                    # still on disk, so the loser checks them before cleanup.
                    winner_claimed.set()
                    assert release_winner.wait(timeout=15), "loser did not release winner"
            return claimed

        monkeypatch.setattr(db, "claim_session_complete", hooked_claim)

        winner_box: dict = {}
        winner_done = threading.Event()
        winner_thread = _start_request(
            app,
            _complete_url(event_id, session_id),
            winner_box,
            winner_done,
        )
        assert winner_claimed.wait(timeout=10), "winner did not claim session"

        loser = TestClient(app).post(_complete_url(event_id, session_id))
        assert loser.status_code == 409, loser.text
        assert loser.json()["error"]["code"] == "session_busy"

        release_winner.set()
        assert winner_done.wait(timeout=15), "winner did not finish"
        winner_thread.join(timeout=5)
        assert "error" not in winner_box, winner_box["error"]
        winner = winner_box["response"]
        assert winner.status_code == 201, winner.text
        _assert_single_upload(settings, event_id)
    finally:
        _stop(app)


@pytest.mark.parametrize("run_no", [1, 2, 3])
def test_t11_h5_race_runs_three_times(monkeypatch, tmp_path, run_no):
    """CI repeat group: both explicit interleavings, three consecutive runs."""
    for name, test_fn in (
        ("winner-cleans-first", test_t11_h5_winner_cleans_before_loser_chunk_check),
        ("loser-checks-while-claiming", test_t11_h5_loser_checks_chunks_while_winner_claims),
    ):
        test_fn(monkeypatch, tmp_path / f"run{run_no}-{name}")
