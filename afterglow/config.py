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
import math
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

        def parse_number(
            name: str,
            default: str,
            *,
            integer: bool = False,
            minimum: float | None = None,
            maximum: float | None = None,
            exclusive_min: bool = False,
        ):
            raw = env(name, default)
            if raw == "":
                raw = default
            try:
                value = int(raw) if integer else float(raw)
            except ValueError:
                kind = "an integer" if integer else "a number"
                raise ConfigurationError(
                    f"Invalid {name} value {raw!r}: expected {kind}"
                ) from None
            if not integer and not math.isfinite(value):
                raise ConfigurationError(
                    f"Invalid {name} value {raw!r}: expected a finite number"
                )
            if minimum is not None:
                if exclusive_min and not value > minimum:
                    raise ConfigurationError(
                        f"Invalid {name} value {raw!r}: must be greater than {minimum}"
                    )
                if not exclusive_min and value < minimum:
                    raise ConfigurationError(
                        f"Invalid {name} value {raw!r}: must be at least {minimum}"
                    )
            if maximum is not None and value > maximum:
                raise ConfigurationError(
                    f"Invalid {name} value {raw!r}: must be at most {maximum}"
                )
            return value, raw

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
        admin_days, _ = parse_number(
            "ADMIN_SESSION_DAYS", "30", integer=True, minimum=1
        )
        self.admin_session_days: int = admin_days
        cookie_secure = (env("COOKIE_SECURE", "auto") or "auto").lower()
        if cookie_secure not in ("auto", "true", "false"):
            raise ConfigurationError(
                f"Invalid COOKIE_SECURE value {cookie_secure!r}: expected auto, true or false"
            )
        self.cookie_secure: str = cookie_secure
        port, _ = parse_number(
            "PORT", "8000", integer=True, minimum=1, maximum=65535
        )
        self.port: int = port
        max_mb, _ = parse_number(
            "MAX_UPLOAD_MB", "25", minimum=0, exclusive_min=True
        )
        self.max_upload_bytes: int = int(max_mb * 1024 * 1024)
        max_video_mb, max_video_raw = parse_number(
            "MAX_VIDEO_MB", "500", minimum=0, exclusive_min=True
        )
        if max_video_mb < max_mb:
            raise ConfigurationError(
                f"Invalid MAX_VIDEO_MB value {max_video_raw!r}: must be greater"
                f" than or equal to MAX_UPLOAD_MB ({max_mb:g} MB)"
            )
        self.max_video_bytes: int = int(max_video_mb * 1024 * 1024)
        open_sessions, _ = parse_number(
            "MAX_OPEN_SESSIONS_PER_EVENT", "32", integer=True, minimum=1
        )
        self.max_open_sessions_per_event: int = open_sessions
        inflight_mb, _ = parse_number(
            "MAX_INFLIGHT_MB_PER_EVENT", "2048", minimum=0, exclusive_min=True
        )
        self.max_inflight_bytes: int = int(inflight_mb * 1024 * 1024)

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
