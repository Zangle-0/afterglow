# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T5 release-preparation checks (O1/O5)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_release_version_metadata_is_consistent():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    version = pyproject["project"]["version"]
    assert version == "0.9.0"
    description = pyproject["project"]["description"]
    assert "working title" not in description.lower()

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
    first_paragraph = readme.split(">", 1)[0]
    assert "Self-hosted QR photo collection and live wall for gatherings" in first_paragraph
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
    ghcr_compose = (ROOT / "docker-compose.ghcr.yml").read_text(encoding="utf-8")
    assert "ghcr.io/zangle-0/afterglow" in ghcr_compose
    assert "build:" not in ghcr_compose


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
    assert "uses: ./.github/workflows/ci.yml" in release
    assert "needs: ci" in release
    assert "packages: write" in release
    assert "ghcr.io" in release
    assert "docker/setup-qemu-action" in release
    assert "docker/setup-buildx-action" in release
    assert "docker/build-push-action" in release
    assert "linux/amd64,linux/arm64" in release
    assert "type=semver,pattern={{version}}" in release
    assert "type=raw,value=latest" in release
    # Release CI runs before the image build.
    ci_pos = release.index("uses: ./.github/workflows/ci.yml")
    build_pos = release.index("uses: docker/build-push-action")
    assert ci_pos < build_pos
    assert "push: true" in release
