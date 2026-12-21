# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T5 release-preparation checks (O1/O5)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
import io

from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import api_login, upload_bytes

ROOT = Path(__file__).resolve().parent.parent


def test_release_version_metadata_is_consistent():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    parts = version.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts)
    description = pyproject["project"]["description"]
    assert "working title" not in description.lower()

    init_text = (ROOT / "afterglow" / "__init__.py").read_text(encoding="utf-8")
    assert f'__version__ = "{version}"' in init_text

    package = json.loads(
        (ROOT / "frontend" / "package.json").read_text(encoding="utf-8")
    )
    assert package["version"] == version
    lock = json.loads(
        (ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8")
    )
    assert lock["version"] == version
    assert lock["packages"][""]["version"] == version

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"## Status: v{version}" in readme
    head = readme[:2000]
    assert "Self-hosted QR photo collection and live wall for gatherings" in head
    assert "Afterglow — Every moment, one shared memory." in head
    assert description.startswith("Self-hosted QR photo collection and live wall for gatherings")

    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert f"ARG VERSION={version}" in dockerfile
    assert 'ARG SOURCE_URL=""' in dockerfile
    for label in (
        "org.opencontainers.image.title",
        "org.opencontainers.image.version",
        "org.opencontainers.image.licenses",
        "org.opencontainers.image.source",
    ):
        assert label in dockerfile

    base_compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "build:" in base_compose
    hub_compose = (ROOT / "docker-compose.hub.yml").read_text(encoding="utf-8")
    assert "docker.io/zangle/afterglow" in hub_compose
    assert "build:" not in hub_compose


def test_release_workflow_reuses_ci_and_publishes_multi_arch():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "workflow_call:" in ci
    assert "push:" in ci and "pull_request:" in ci
    for required in ("privacy-guard", "tests", "npm ci", "pytest -q"):
        assert required in ci

    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    assert 'tags:' in release and '"v*"' in release
    assert "workflow_dispatch:" in release
    assert "uses: ./.github/workflows/ci.yml" in release
    assert "needs: ci" in release
    assert "packages: write" in release
    assert "ghcr.io" in release
    # Native per-arch runners (no QEMU emulation), one build pushes by
    # digest to every registry, then a merge job assembles manifests.
    assert "docker/setup-qemu-action" not in release
    assert "ubuntu-24.04-arm" in release
    assert "linux/amd64" in release and "linux/arm64" in release
    assert "docker/setup-buildx-action" in release
    assert "docker/build-push-action" in release
    assert "push-by-digest=true" in release
    assert "docker.io/zangle/afterglow" in release
    assert "imagetools create" in release
    assert "imagetools inspect" in release
    assert "needs: build" in release
    # Release CI runs before the image build.
    ci_pos = release.index("uses: ./.github/workflows/ci.yml")
    build_pos = release.index("uses: docker/build-push-action")
    assert ci_pos < build_pos


def _find_bash():
    found = shutil.which("bash")
    if found:
        return found
    if os.name == "nt":
        for base in ("ProgramFiles", "ProgramFiles(x86)"):
            program_files = os.environ.get(base, "")
            if not program_files:
                continue
            candidate = Path(program_files) / "Git" / "bin" / "bash.exe"
            if candidate.is_file():
                return str(candidate)
    return None


def _bash_path(bash, path):
    """Convert a Windows path to an MSYS path for Git Bash CLI tools."""
    if os.name != "nt":
        return str(path)
    result = subprocess.run(
        [bash, "-c", 'cygpath -u "$1"', "_", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    converted = result.stdout.strip()
    return converted or str(path)


def _jpeg_bytes():
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), (30, 120, 200)).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def _stop_worker(app):
    """Stop the task worker and join its thread before deleting data."""
    worker = app.state.worker
    worker.stop()
    thread = getattr(worker, "_thread", None)
    if thread is not None and thread.is_alive():
        thread.join(timeout=5)
        assert not thread.is_alive(), "task worker did not stop cleanly"


def test_backup_script_online_backup_and_restore_roundtrip(tmp_path, monkeypatch):
    bash = _find_bash()
    if not bash:
        pytest.skip("bash is not available on this host")
    for tool in ("tar",):
        if not shutil.which(tool):
            pytest.skip(f"{tool} is not available on this host")

    monkeypatch.delenv("DATA_DIR", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")
    monkeypatch.setenv("MAX_VIDEO_MB", "500")

    # Database methods use `with self._connect() as conn:`. SQLite's own
    # context manager commits/rolls back but does not close, which on Windows
    # keeps afterglow.db locked until GC. Close each connection explicitly in
    # the creating thread so the restore rehearsal can replace the data dir.
    original_connect = Database._connect

    @contextmanager
    def closing_connect(self):
        conn = original_connect(self)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    monkeypatch.setattr(Database, "_connect", closing_connect)

    settings = Settings()
    config_dir = tmp_path / "config"
    data_dir = tmp_path / "data"
    backup_dir = tmp_path / "backups"
    script = ROOT / "scripts" / "backup.sh"
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        api_login(client)
        event = client.post(
            "/api/v1/admin/events", json={"name": "Backup Event"}
        ).json()
        event_id = event["id"]
        payload = _jpeg_bytes()
        upload = upload_bytes(
            client, event_id, payload, filename="backup.jpg", nickname="Alex"
        )
        assert upload.status_code == 200 and upload.json()["status"] == "active"
        upload_id = upload.json()["id"]
        message = client.post(
            f"/api/v1/events/{event_id}/messages",
            json={"nickname": "Alex", "body": "backup message"},
        )
        assert message.status_code == 201

        result = subprocess.run(
            [bash, str(script), str(config_dir), str(data_dir), str(backup_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        assert result.returncode == 0, result.stderr
        archives = sorted(backup_dir.glob("afterglow-backup-*.tar.gz"))
        assert len(archives) == 1
        archive = archives[0]
        checksum = backup_dir / f"{archive.name}.sha256"
        assert checksum.is_file()
        # Source data is untouched by the read-only backup; DB lives in config
        # while originals/variants remain in upload data.
        assert (config_dir / "afterglow.db").is_file()
        db = Database(config_dir / "afterglow.db", data_dir)
        assert db.get_upload(upload_id)["status"] == "active"
        original_rel = db.get_upload(upload_id)["stored_path"]
        variant_rel = db.get_variant(upload_id, "thumb")["path"]
        assert (data_dir / original_rel).read_bytes() == payload

        # Second run in the same second must not overwrite the first archive.
        result2 = subprocess.run(
            [bash, str(script), str(config_dir), str(data_dir), str(backup_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        assert result2.returncode == 0, result2.stderr
        assert len(list(backup_dir.glob("afterglow-backup-*.tar.gz"))) == 2

    # TestClient context exit ran shutdown (worker.stop); join the worker so
    # no request/worker is touching SQLite before replacing the layout.
    _stop_worker(app)
    shutil.rmtree(config_dir)
    shutil.rmtree(data_dir)
    config_dir.mkdir()
    data_dir.mkdir()
    newest = sorted(backup_dir.glob("afterglow-backup-*.tar.gz"))[-1]
    checksum = backup_dir / f"{newest.name}.sha256"
    verify = subprocess.run(
        [
            bash,
            "-c",
            'cd "$1" && sha256sum -c "$2"',
            "_",
            _bash_path(bash, backup_dir),
            checksum.name,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if verify.returncode != 0 and "sha256sum" in verify.stderr:
        verify = subprocess.run(
            [
                bash,
                "-c",
                'cd "$1" && shasum -a 256 -c "$2"',
                "_",
                _bash_path(bash, backup_dir),
                checksum.name,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    assert verify.returncode == 0, verify.stderr
    shutil.rmtree(config_dir)
    shutil.rmtree(data_dir)
    extract = subprocess.run(
        [
            bash,
            "-c",
            'tar -xzf "$1" -C "$2"',
            "_",
            _bash_path(bash, newest),
            _bash_path(bash, tmp_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    assert extract.returncode == 0, extract.stderr
    assert (tmp_path / "layout.txt").is_file()
    assert "layout=split-dir" in (tmp_path / "layout.txt").read_text(encoding="utf-8")

    restored = Database(config_dir / "afterglow.db", data_dir)
    assert restored.get_event(event_id)["name"] == "Backup Event"
    assert restored.get_upload(upload_id)["status"] == "active"
    assert restored.get_upload(upload_id)["stored_path"] == original_rel
    assert (data_dir / original_rel).read_bytes() == payload
    assert (data_dir / variant_rel).is_file()
    assert restored.count_messages(event_id) == 1
    # New app boot on restored data answers healthz and serves the gallery.
    restored_app = create_app(settings)
    with TestClient(restored_app) as restored_client:
        assert restored_client.get("/healthz").json()["status"] == "ok"
        gallery = restored_client.get(f"/api/v1/events/{event_id}/gallery").json()
        assert [row["id"] for row in gallery["uploads"]] == [upload_id]
        msgs = restored_client.get(f"/api/v1/events/{event_id}/messages").json()
        assert [row["body"] for row in msgs["messages"]] == ["backup message"]
    _stop_worker(restored_app)


def test_dockerignore_covers_internal_and_cache_paths():
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    entries = {line.strip() for line in dockerignore.splitlines() if line.strip()}
    for required in (
        ".git",
        ".venv",
        ".pytest_cache",
        "**/__pycache__",
        "data",
        "docs",
        "discuss",
        "demo",
        "AGENTS.md",
        "HANDOVER.md",
        "tests",
        "scripts",
        ".env",
        ".env.*",
        "frontend/node_modules",
        "afterglow/static",
    ):
        assert required in entries, required
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    copy_lines = [
        line.strip() for line in dockerfile.splitlines() if line.strip().startswith("COPY ")
    ]
    for line in copy_lines:
        for forbidden in ("docs", "discuss", "data", ".env", "HANDOVER", "tests"):
            assert forbidden not in line, (line, forbidden)


def test_ci_static_consistency_check_is_ordered_and_actionable():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    build_pos = ci.index("npm run build")
    check_pos = ci.index("git status --porcelain -- afterglow/static")
    test_pos = ci.index("pytest -q")
    assert build_pos < check_pos < test_pos
    assert "afterglow/static differs from a fresh frontend build" in ci
    assert "exit 1" in ci[check_pos:test_pos]


def test_no_debug_markers_or_console_logs_in_product_source():
    paths = list((ROOT / "frontend" / "src").rglob("*")) + list(
        (ROOT / "afterglow").glob("*.py")
    )
    violations = []
    for path in paths:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for marker in ("TODO", "FIXME", "console.log(", "debugger"):
            if marker in text:
                violations.append((str(path.relative_to(ROOT)), marker))
        if path.suffix == ".py" and "print(" in text:
            violations.append((str(path.relative_to(ROOT)), "print("))
    assert violations == []
