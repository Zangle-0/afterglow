# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Runtime configuration, all from environment variables.

T6 F-1 adds two storage roots:
- CONFIG_DIR (default ./config): SQLite database and optional afterglow.env.
- UPLOAD_DIR (default ./data): originals, published variants and partial chunks.

Only DATA_DIR (legacy single-directory deployment) keeps the old layout where
both roots are the same directory.  CONFIG_DIR/afterglow.env is a simple
KEY=VALUE file; process environment variables take precedence over it.
"""

from __future__ import annotations

import ipaddress
import os
from pathlib import Path


class ConfigurationError(ValueError):
    """Invalid runtime configuration value (startup should fail clearly)."""


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


class Settings:
    def __init__(self) -> None:
        env_config_dir = os.environ.get("CONFIG_DIR")
        # Locate afterglow.env before reading the rest of the configuration.
        base_config = Path(
            (env_config_dir if env_config_dir is not None else "config").strip()
            or "config"
        ).resolve()
        file_values = _parse_env_file(base_config / "afterglow.env")

        def env(name: str, default: str = "") -> str:
            if name in os.environ:
                return os.environ.get(name, "").strip()
            return file_values.get(name, default).strip()

        self.admin_password: str = env("ADMIN_PASSWORD")
        config_raw = env("CONFIG_DIR", str(base_config))
        self.config_dir: Path = Path(config_raw or str(base_config)).resolve()

        legacy_data = env("DATA_DIR")
        config_explicit = env("CONFIG_DIR")
        upload_explicit = env("UPLOAD_DIR")
        if legacy_data and not config_explicit and not upload_explicit:
            # Legacy single-directory layout: database and uploads together.
            legacy_root = Path(legacy_data).resolve()
            self.config_dir = legacy_root
            self.upload_dir = legacy_root
            self.legacy_single_dir = True
        else:
            self.upload_dir = Path(upload_explicit or "data").resolve()
            self.legacy_single_dir = False

        self.db_path: Path = self.config_dir / "afterglow.db"
        self.public_base_url: str = env("PUBLIC_BASE_URL").rstrip("/")
        self.lan_base_url: str = env("LAN_BASE_URL").rstrip("/")
        trusted_raw = env("TRUSTED_PROXY_CIDRS")
        trusted_networks = []
        if trusted_raw:
            for token in trusted_raw.split(","):
                part = token.strip()
                if not part:
                    continue
                try:
                    trusted_networks.append(
                        ipaddress.ip_network(part, strict=False)
                    )
                except ValueError:
                    raise ConfigurationError(
                        f"Invalid TRUSTED_PROXY_CIDRS value {trusted_raw!r}: "
                        f"{part!r} is not a valid CIDR"
                    ) from None
        self.trusted_proxy_cidrs: tuple = tuple(trusted_networks)
        admin_days_raw = env("ADMIN_SESSION_DAYS", "30") or "30"
        try:
            self.admin_session_days: int = int(admin_days_raw)
        except ValueError:
            raise ConfigurationError(
                f"Invalid ADMIN_SESSION_DAYS value {admin_days_raw!r}: expected an integer"
            ) from None
        cookie_secure = (env("COOKIE_SECURE", "auto") or "auto").lower()
        if cookie_secure not in ("auto", "true", "false"):
            raise ConfigurationError(
                f"Invalid COOKIE_SECURE value {cookie_secure!r}: expected auto, true or false"
            )
        self.cookie_secure: str = cookie_secure
        self.port: int = int(env("PORT", "8000") or "8000")
        max_mb_raw = env("MAX_UPLOAD_MB", "25") or "25"
        try:
            max_mb = float(max_mb_raw)
        except ValueError:
            max_mb = 25.0
        self.max_upload_bytes: int = int(max_mb * 1024 * 1024)
        max_video_mb_raw = env("MAX_VIDEO_MB", "500") or "500"
        try:
            max_video_mb = float(max_video_mb_raw)
        except ValueError:
            max_video_mb = 500.0
        self.max_video_bytes: int = int(max_video_mb * 1024 * 1024)
        open_sessions_raw = (
            env("MAX_OPEN_SESSIONS_PER_EVENT", "32") or "32"
        )
        try:
            self.max_open_sessions_per_event: int = int(open_sessions_raw)
        except ValueError:
            self.max_open_sessions_per_event = 32
        inflight_mb_raw = env("MAX_INFLIGHT_MB_PER_EVENT", "2048") or "2048"
        try:
            self.max_inflight_bytes: int = int(
                float(inflight_mb_raw) * 1024 * 1024
            )
        except ValueError:
            self.max_inflight_bytes = 2048 * 1024 * 1024

    @property
    def data_dir(self) -> Path:
        """Backward-compatible alias for the upload/originals directory."""
        return self.upload_dir

    @property
    def admin_configured(self) -> bool:
        return bool(self.admin_password)

    @property
    def cookie_secure_enabled(self) -> bool:
        if self.cookie_secure == "true":
            return True
        if self.cookie_secure == "false":
            return False
        return self.public_base_url.lower().startswith("https://")


def get_settings() -> Settings:
    return Settings()
