# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Video probing and transcoding helpers (ffmpeg / ffprobe).

All published previews are transcoded with ``-map_metadata -1`` so
metadata such as location and comment never reaches the output.
Originals stay on disk untouched and are only served to the host
through the authenticated original route.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

PREVIEW_HEIGHT = 720
PREVIEW_CRF = 23
PREVIEW_PRESET = "medium"
POSTER_SECOND = 1


class VideoError(Exception):
    """Video validation or transcoding failed."""


def missing_media_tools() -> list[str]:
    return [tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None]


def _run(args: list[str], *, timeout: int = 600) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VideoError(f"{args[0]} failed: {exc}") from exc


def probe_video(path: Path) -> dict:
    """Validate that path has a readable video stream and return metadata."""
    if missing_media_tools():
        raise VideoError("ffmpeg/ffprobe not available")
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height",
            "-of",
            "json",
            str(path),
        ],
        timeout=60,
    )
    if result.returncode != 0:
        raise VideoError("ffprobe could not read the file")
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise VideoError("ffprobe returned invalid JSON") from exc
    streams = payload.get("streams") or []
    video_streams = [
        stream for stream in streams if stream.get("codec_type") == "video"
    ]
    if not video_streams:
        raise VideoError("no video stream found")
    video_stream = video_streams[0]
    width = video_stream.get("width")
    height = video_stream.get("height")
    if not width or not height:
        raise VideoError("video stream has no dimensions")
    duration_raw = (payload.get("format") or {}).get("duration")
    try:
        duration_s = float(duration_raw) if duration_raw is not None else None
    except (TypeError, ValueError):
        duration_s = None
    return {
        "duration_s": duration_s,
        "width": int(width),
        "height": int(height),
        "video_codec": video_stream.get("codec_name") or "",
        "has_audio": any(
            stream.get("codec_type") == "audio" for stream in streams
        ),
    }


def validate_video_file(path: Path) -> dict:
    try:
        return probe_video(path)
    except VideoError as exc:
        raise VideoError(str(exc)) from exc


def transcode_preview(src: Path, dst: Path) -> dict:
    """Transcode to 720p H.264 with all metadata stripped."""
    if missing_media_tools():
        raise VideoError("ffmpeg/ffprobe not available")
    info = probe_video(src)
    args = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-map_metadata",
        "-1",
        "-vf",
        f"scale=-2:{PREVIEW_HEIGHT}",
        "-c:v",
        "libx264",
        "-crf",
        str(PREVIEW_CRF),
        "-preset",
        PREVIEW_PRESET,
    ]
    if info["has_audio"]:
        args += ["-c:a", "aac"]
    else:
        args += ["-an"]
    args += ["-movflags", "+faststart", str(dst)]
    result = _run(args)
    if result.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        detail = (result.stderr or "").strip().splitlines()
        message = detail[-1] if detail else "transcode failed"
        raise VideoError(f"ffmpeg transcode failed: {message}")
    return probe_video(dst)


def extract_poster(preview: Path, dst: Path) -> None:
    """Extract the frame at 1s (falling back to 0s for very short clips)."""
    for second in (POSTER_SECOND, 0):
        result = _run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                str(second),
                "-i",
                str(preview),
                "-frames:v",
                "1",
                str(dst),
            ],
            timeout=120,
        )
        if result.returncode == 0 and dst.is_file() and dst.stat().st_size > 0:
            return
    raise VideoError("poster frame extraction failed")
