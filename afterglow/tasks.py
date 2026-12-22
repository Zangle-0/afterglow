# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""In-process single-worker durable task queue.

Tasks live in the SQLite ``tasks`` table; a daemon thread claims the
oldest queued task, runs the publish pipeline, and records retries.
There is exactly one worker per app process so video transcoding is
serial and does not fight the host CPU. Leftover running tasks are
reset to queued by Database.__init__ on restart.
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from . import pipeline, sessions
from .db import (
    STATUS_ACTIVE,
    UPLOAD_TASK_DONE,
    UPLOAD_TASK_FAILED,
    Database,
)

log = logging.getLogger("afterglow.tasks")


class TaskWorker:
    def __init__(self, db: Database, data_dir: Path) -> None:
        self.db = db
        self.data_dir = data_dir
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._loop, name="afterglow-task-worker", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def enqueue(self, upload_id: int, task_type: str | None = None) -> int:
        if task_type is None:
            upload = self.db.get_upload(upload_id)
            kind = upload.get("kind", "photo") if upload else "photo"
            task_type = f"{kind}_pipeline"
        task_id = self.db.create_task(upload_id, task_type)
        self.wake()
        return task_id

    def wait_for_upload(self, upload_id: int, timeout: float = 120.0) -> dict:
        """Block until the upload's current task reaches done/failed."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            upload = self.db.get_upload(upload_id)
            if upload is None:
                raise RuntimeError(f"upload {upload_id} disappeared")
            if upload["task_state"] in (UPLOAD_TASK_DONE, UPLOAD_TASK_FAILED):
                return upload
            self.wake()
            time.sleep(0.02)
        upload = self.db.get_upload(upload_id)
        if upload is None:
            raise RuntimeError(f"upload {upload_id} disappeared")
        return upload

    def _loop(self) -> None:
        while not self._stop.is_set():
            # Test temp dirs may vanish; exit quietly instead of spinning.
            if not self.db.db_path.parent.exists():
                return
            try:
                task = self.db.claim_next_task()
            except Exception:
                log.exception("task queue poll failed")
                self._stop.wait(0.5)
                continue
            if task is None:
                self._wake.wait(0.5)
                self._wake.clear()
                continue
            try:
                self._run_task(task)
            finally:
                try:
                    # A post-task sweep must never recover a session that a
                    # guest's upload_complete is still assembling: only the
                    # startup sweep may reset completing sessions.
                    sessions.sweep_expired_sessions(
                        self.db, self.data_dir, recover_completing=False
                    )
                except Exception:
                    log.exception("session sweep after task failed")

    def _run_task(self, task: dict) -> None:
        upload_id = int(task["upload_id"])
        try:
            upload = self.db.get_upload(upload_id)
            if upload is None:
                raise RuntimeError(f"unknown upload {upload_id}")
            result = pipeline.process_upload(self.db, self.data_dir, upload_id)
            status = result.get("status")
            if status in (STATUS_ACTIVE, "deleted"):
                self.db.complete_task(int(task["id"]), upload_id)
                return
            message = result.get("error") or "unknown"
            if message not in pipeline.FAILURE_CODES:
                message = "unknown"
            retried = self.db.record_task_failure(
                int(task["id"]), upload_id, message
            )
            log.warning(
                "task %s upload %s failed (attempt %s/%s): %s",
                task["id"],
                upload_id,
                task["attempts"],
                3,
                message,
            )
            if retried:
                self.wake()
        except Exception as exc:
            log.exception("task %s failed", task.get("id"))
            current = self.db.get_upload(upload_id)
            if current is not None and current["status"] == "deleted":
                self.db.complete_task(int(task["id"]), upload_id)
                return
            retried = self.db.record_task_failure(
                int(task["id"]), upload_id, "unknown"
            )
            if retried:
                self.wake()
