# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T14 guards (R1-R6): reconcile policy, startup sweep, assembly, ZIP, docs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NODE = os.environ.get("T11_NODE") or shutil.which("node") or "node"


# -- R1: gallery reconcile frontend behaviour -----------------------------


def test_r1_reconcile_frontend_behaviour():
    script = ROOT / "tests" / "t14_reconcile_behavior.cjs"
    result = subprocess.run(
        [NODE, str(script)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, (
        f"reconcile behaviour failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    )
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {
        "ok": True,
        "removed": [2],
        "updated": 1,
        "backoff": [21000, 30000],
    }

# -- R2: startup sweep uses the fast variant check ------------------------


def _jpeg_bytes() -> bytes:
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (60, 120, 180)).save(buffer, "JPEG")
    return buffer.getvalue()


def _settings(monkeypatch, tmp_path):
    from afterglow.config import Settings

    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    return Settings()


def _stop_worker(app) -> None:
    worker = app.state.worker
    worker.stop()
    if worker._thread:
        worker._thread.join(timeout=5)


def _uploaded_event(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from afterglow.main import create_app
    from support import api_create_event, api_login, upload_bytes

    settings = _settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        event_id = api_create_event(client, "Startup")
        uploaded = upload_bytes(
            client, event_id, _jpeg_bytes(), filename="startup.jpg"
        )
        assert uploaded.status_code == 200, uploaded.text
    finally:
        _stop_worker(app)
        client.close()
    return settings, event_id, uploaded.json()["id"]


def test_r2_startup_sweep_skips_sha256(monkeypatch, tmp_path):
    from afterglow import pipeline
    from afterglow.main import create_app
    from afterglow.tasks import TaskWorker

    settings, _event_id, _upload_id = _uploaded_event(monkeypatch, tmp_path)
    counter = [0]
    original = pipeline._sha256

    def counting(data):
        counter[0] += 1
        return original(data)

    monkeypatch.setattr(pipeline, "_sha256", counting)
    monkeypatch.setattr(TaskWorker, "start", lambda self: None)
    create_app(settings)
    print(f"[evidence] sha256 calls during startup sweep: {counter[0]}")
    assert counter[0] == 0


def test_r2_startup_sweep_queues_size_mismatch(monkeypatch, tmp_path):
    from afterglow.db import Database
    from afterglow.main import create_app
    from afterglow.tasks import TaskWorker

    settings, _event_id, upload_id = _uploaded_event(monkeypatch, tmp_path)
    db = Database(settings.db_path, settings.upload_dir)
    variant = db.list_variants(upload_id)[0]
    path = settings.upload_dir / variant["path"]
    path.write_bytes(path.read_bytes() + b"x")
    monkeypatch.setattr(TaskWorker, "start", lambda self: None)
    app = create_app(settings)
    tasks = app.state.db.list_tasks(upload_id)
    assert any(task["state"] == "queued" for task in tasks), tasks

# -- R3: assembly resolves the partial directory once --------------------


def test_r3_assembly_resolves_event_once(tmp_path, monkeypatch):
    import hashlib

    from afterglow import api as api_module
    from afterglow import sessions
    from afterglow.db import Database

    db = Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")
    event = db.create_event("ev-r3", "R3", None)
    session_id = "session-r3"
    payloads = [b"a" * 10, b"b" * 10, b"c" * 10, b"d" * 10]
    db.create_upload_session(
        session_id=session_id,
        event_id=event["id"],
        guest_name="guest",
        filename="a.jpg",
        total_size=sum(len(p) for p in payloads),
        chunk_size=256 * 1024,
        expires_at=sessions.new_expiry(),
    )
    for index, payload in enumerate(payloads):
        sessions.write_chunk(
            tmp_path / "data", event["id"], session_id, index, payload, db=db
        )
    assembled = (
        sessions.partial_dir(tmp_path / "data", event["id"], session_id, db=db)
        / ".assembled-test.tmp"
    )

    calls = [0]
    original = Database.get_event

    def counting(self, event_id):
        calls[0] += 1
        return original(self, event_id)

    monkeypatch.setattr(Database, "get_event", counting)
    size, digest = api_module._assemble_chunks(
        tmp_path / "data",
        event["id"],
        session_id,
        len(payloads),
        db,
        assembled,
    )
    print(f"[evidence] get_event calls during 4-chunk assembly: {calls[0]}")
    assert size == sum(len(p) for p in payloads)
    assert digest == hashlib.sha256(b"".join(payloads)).hexdigest()
    assert calls[0] <= 2

# -- R4: release workflow tag/version and latest guards -------------------


def test_r4_release_workflow_verifies_tag_and_guards_latest():
    text = (
        ROOT / ".github" / "workflows" / "release.yml"
    ).read_text(encoding="utf-8")
    # 1) A tag push must match the project version before anything is built.
    assert "Verify tag matches project version" in text
    assert 'TAG_VERSION="${GITHUB_REF_NAME#v}"' in text
    assert "tomllib.load(open('pyproject.toml','rb'))" in text
    # 2) latest only moves when this tag is the highest version tag.
    assert "git tag --list 'v*' --sort=-v:refname" in text
    assert 'if [ "$HIGHEST_TAG" = "$GITHUB_REF_NAME" ]' in text
    assert 'if [ "$LATEST" = "true" ]' in text
    assert "--latest=false" in text

# -- R5: ZIP components avoid Windows reserved device names --------------


def test_r5_zip_component_avoids_windows_reserved_names():
    from afterglow.api import _zip_component

    assert _zip_component("CON.jpg", "file") == "CON_.jpg"
    assert _zip_component("aux", "file") == "aux_"
    assert _zip_component("COM1.png", "file") == "COM1_.png"
    assert _zip_component("lpt9.txt", "file") == "lpt9_.txt"
    assert _zip_component("NUL", "file") == "NUL_"
    assert _zip_component("IMG_0001.jpg", "file") == "IMG_0001.jpg"
    assert _zip_component("console.jpg", "file") == "console.jpg"

# -- R6: deployment docs agree with the Compose uid/gid -------------------


def test_r6_deployment_docs_uid_matches_compose():
    for compose in ("docker-compose.yml", "docker-compose.hub.yml"):
        text = (ROOT / compose).read_text(encoding="utf-8")
        assert "AFTERGLOW_UID:-10001" in text
        assert "AFTERGLOW_GID:-10001" in text
    deployment = (ROOT / "DEPLOYMENT.md").read_text(encoding="utf-8")
    assert "default to `10001:10001`" in deployment
    assert deployment.count("Compose default `10001`") == 2
    assert "Compose default `1000`" not in deployment
    zh = (ROOT / "DEPLOYMENT.zh-CN.md").read_text(encoding="utf-8")
    assert "默认 `10001:10001`" in zh
    assert zh.count("Compose 默认 `10001`") == 2
    assert "Compose 默认 `1000`" not in zh
