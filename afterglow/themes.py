# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Theme preset identifiers shared by events and global theme music."""

from __future__ import annotations

THEMES = ("afterglow", "party", "birthday", "wedding", "annual")
DEFAULT_THEME = "afterglow"
THEME_MUSIC_MAX_BYTES = 20 * 1024 * 1024
THEME_MUSIC_DIR = "theme-music"


def is_theme(value: str | None) -> bool:
    return value in THEMES
