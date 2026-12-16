# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Runtime configuration, all from environment variables."""

from __future__ import annotations

import os
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


class Settings:
    def __init__(self) -> None:
        self.admin_password: str = _env("ADMIN_PASSWORD")
        self.data_dir: Path = Path(_env("DATA_DIR", "data")).resolve()
        self.db_path: Path = self.data_dir / "afterglow.db"
        self.public_base_url: str = _env("PUBLIC_BASE_URL").rstrip("/")
        self.lan_base_url: str = _env("LAN_BASE_URL").rstrip("/")
        self.port: int = int(_env("PORT", "8000") or "8000")
        max_mb_raw = _env("MAX_UPLOAD_MB", "25") or "25"
        try:
            max_mb = float(max_mb_raw)
        except ValueError:
            max_mb = 25.0
        self.max_upload_bytes: int = int(max_mb * 1024 * 1024)
        max_video_mb_raw = _env("MAX_VIDEO_MB", "500") or "500"
        try:
            max_video_mb = float(max_video_mb_raw)
        except ValueError:
            max_video_mb = 500.0
        self.max_video_bytes: int = int(max_video_mb * 1024 * 1024)

    @property
    def admin_configured(self) -> bool:
        return bool(self.admin_password)


def get_settings() -> Settings:
    return Settings()
