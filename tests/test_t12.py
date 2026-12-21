# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T12 hardening and hygiene checks (R7-R14)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from afterglow.db import Database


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
