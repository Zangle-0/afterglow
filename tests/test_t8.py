# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T8 hardening tests: H-1 through H-6."""

from __future__ import annotations

import ipaddress
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from afterglow.config import ConfigurationError, Settings
from afterglow.main import create_app


def _settings(monkeypatch, tmp_path, **env_values):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    for key, value in env_values.items():
        monkeypatch.setenv(key, value)
    return Settings()


def test_h1_invalid_trusted_proxy_cidr_fails_at_startup(monkeypatch, tmp_path):
    with pytest.raises(ConfigurationError) as exc:
        _settings(monkeypatch, tmp_path, TRUSTED_PROXY_CIDRS="not-a-cidr")
    assert "TRUSTED_PROXY_CIDRS" in str(exc.value)
    assert "not-a-cidr" in str(exc.value)


def test_h1_untrusted_peer_cannot_spoof_xff_rate_bucket(monkeypatch, tmp_path):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "")
    settings = _settings(monkeypatch, tmp_path, TRUSTED_PROXY_CIDRS="")
    app = create_app(settings)
    admin = TestClient(app, client=("198.51.100.30", 5000))
    assert (
        admin.post(
            "/api/v1/admin/login",
            json={"password": "test-admin-password"},
        ).status_code
        == 204
    )
    event = admin.post(
        "/api/v1/admin/events",
        json={"name": "Proxy Boundary", "passcode": "secret"},
    ).json()
    event_id = event["id"]
    guest = TestClient(app, client=("198.51.100.31", 5000))
    for index in range(10):
        resp = guest.post(
            f"/api/v1/events/{event_id}/unlock",
            json={"passcode": "wrong"},
            headers={"X-Forwarded-For": f"203.0.113.{index + 1}"},
        )
        assert resp.status_code == 401
    eleventh = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.200"},
    )
    assert eleventh.status_code == 429
    assert eleventh.json()["error"]["code"] == "rate_limited"


def test_h1_trusted_peer_uses_xff_first_hop(monkeypatch, tmp_path):
    settings = _settings(
        monkeypatch, tmp_path, TRUSTED_PROXY_CIDRS="198.51.100.0/24"
    )
    assert settings.trusted_proxy_cidrs == (
        ipaddress.ip_network("198.51.100.0/24"),
    )
    app = create_app(settings)
    admin = TestClient(app, client=("198.51.100.40", 5000))
    assert (
        admin.post(
            "/api/v1/admin/login",
            json={"password": "test-admin-password"},
        ).status_code
        == 204
    )
    event = admin.post(
        "/api/v1/admin/events",
        json={"name": "Trusted Proxy", "passcode": "secret"},
    ).json()
    event_id = event["id"]
    guest = TestClient(app, client=("198.51.100.41", 5000))
    for _ in range(10):
        resp = guest.post(
            f"/api/v1/events/{event_id}/unlock",
            json={"passcode": "wrong"},
            headers={"X-Forwarded-For": "203.0.113.50, 198.51.100.41"},
        )
        assert resp.status_code == 401
    other_hop = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.51, 198.51.100.41"},
    )
    assert other_hop.status_code == 401
    exhausted = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.50"},
    )
    assert exhausted.status_code == 429
