# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Shared helpers for tests: drive the /api/v1 chunk protocol.

The old SSR/admin page endpoints and synchronous /e/{id}/upload route
were retired in T3; tests that exercise pipeline, retry, deletion or
media behaviour go through the contract API instead.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

ADMIN_PASSWORD = "test-admin-password"


class LegacyResponse:
    """Small response shim matching what pre-T3 tests read."""

    def __init__(self, status_code: int, body: dict):
        self.status_code = status_code
        self._body = body

    @property
    def text(self) -> str:
        return json.dumps(self._body, ensure_ascii=False)

    def json(self) -> dict:
        return self._body


def api_login(client, password: str = ADMIN_PASSWORD) -> None:
    resp = client.post("/api/v1/admin/login", json={"password": password})
    assert resp.status_code == 204, resp.text


def api_create_event(client, name: str = "Dinner", passcode: str = "") -> str:
    body = {"name": name}
    if passcode:
        body["passcode"] = passcode
    resp = client.post("/api/v1/admin/events", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def init_upload(client, event_id: str, filename: str, total_size: int, nickname: str = "Alex"):
    return client.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": filename, "total_size": total_size, "nickname": nickname},
    )


def put_chunk(client, event_id: str, session_id: str, index: int, payload: bytes):
    return client.put(
        f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index}",
        content=payload,
        headers={"Content-Type": "application/octet-stream"},
    )


def complete_upload(client, event_id: str, session_id: str):
    return client.post(
        f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
    )


def upload_status(client, event_id: str, upload_id: int):
    return client.get(
        f"/api/v1/events/{event_id}/uploads/{upload_id}/status"
    )


def wait_until(predicate, timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def _fetch_host_upload(client, event_id: str, upload_id: int):
    resp = client.get(
        f"/api/v1/admin/events/{event_id}/uploads",
        params={"limit": 500},
    )
    if resp.status_code != 200:
        return None
    for item in resp.json().get("uploads", []):
        if item.get("id") == upload_id:
            return item
    return None


def wait_for_upload_final(
    client, event_id: str, upload_id: int, timeout: float = 90.0
) -> dict:
    """Wait until done/failed, preferring the host list when available."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        host_row = _fetch_host_upload(client, event_id, upload_id)
        if host_row is not None and host_row.get("task_state") in ("done", "failed"):
            return host_row
        if host_row is None:
            resp = upload_status(client, event_id, upload_id)
            if resp.status_code == 200:
                data = resp.json()
                if data.get("task_state") in ("done", "failed"):
                    return data
            elif resp.status_code == 404:
                return {
                    "id": upload_id,
                    "upload_id": upload_id,
                    "task_state": "failed",
                    "status": "publish_failed",
                }
        time.sleep(0.05)
    raise TimeoutError(f"upload {upload_id} did not finish in {timeout}s")


def upload_bytes(
    client,
    event_id: str,
    payload: bytes,
    *,
    filename: str = "IMG_0001.jpg",
    nickname: str = "Alex",
    wait: bool = True,
) -> LegacyResponse:
    init = init_upload(client, event_id, filename, len(payload), nickname)
    if init.status_code != 201:
        return LegacyResponse(init.status_code, init.json())
    data = init.json()
    session_id = data["session_id"]
    chunk_size = data["chunk_size"]
    index = 0
    for offset in range(0, len(payload), chunk_size):
        resp = put_chunk(
            client,
            event_id,
            session_id,
            index,
            payload[offset : offset + chunk_size],
        )
        if resp.status_code != 200:
            return LegacyResponse(resp.status_code, resp.json())
        index += 1
    done = complete_upload(client, event_id, session_id)
    if done.status_code != 201:
        return LegacyResponse(done.status_code, done.json())
    upload = done.json()
    if not wait:
        body = dict(upload)
        body["ok"] = True
        body["published"] = False
        body["upload_id"] = upload["id"]
        return LegacyResponse(201, body)
    final = wait_for_upload_final(client, event_id, upload["id"])
    body = dict(upload)
    body.update(final)
    body["id"] = upload["id"]
    body["upload_id"] = upload["id"]
    body["ok"] = True
    body["published"] = (
        body.get("status") == "active" and body.get("task_state") == "done"
    )
    return LegacyResponse(200, body)


def upload_path(
    client,
    event_id: str,
    path: Path | bytes,
    *,
    filename: str | None = None,
    ctype: str = "image/jpeg",
    nickname: str = "Alex",
) -> LegacyResponse:
    if isinstance(path, Path):
        payload = path.read_bytes()
        name = filename or path.name
    else:
        payload = bytes(path)
        name = filename or "IMG_0001.jpg"
    return upload_bytes(client, event_id, payload, filename=name, nickname=nickname)
