# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Video probing and transcoding helpers (ffmpeg / ffprobe).

All published previews are transcoded with ``-map_metadata -1`` so
metadata such as location and comment never reaches the output.
Originals stay on disk untouched and are only served to the host
through the authenticated original route.
"""

from __future__ import annotations

import functools
import json
import math
import shutil
import subprocess
from pathlib import Path

# Contract v1.1 scale: fit box by direction, never upscale, even dims.
SCALE = (
    "scale=w='if(gt(iw,ih),min(1280,iw),min(720,iw))'"
    ":h='if(gt(iw,ih),min(720,ih),min(1280,ih))'"
    ":force_original_aspect_ratio=decrease:force_divisible_by=2"
)
PREVIEW_CRF = 23
PREVIEW_PRESET = "medium"
POSTER_SECOND = 1


class VideoError(Exception):
    """Video validation or transcoding failed."""


class AudioError(Exception):
    """Theme music audio probing failed."""


@functools.lru_cache(maxsize=1)
def _ffmpeg_has_libx264() -> bool:
    """Check that the installed ffmpeg actually provides the libx264 encoder."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode != 0:
        return False
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "libx264":
            return True
    return False


def libx264_available() -> bool:
    """Whether the ffmpeg binary is present and provides the libx264 encoder."""
    if shutil.which("ffmpeg") is None:
        return False
    return _ffmpeg_has_libx264()


def missing_media_tools() -> list[str]:
    missing = [
        tool for tool in ("ffmpeg", "ffprobe") if shutil.which(tool) is None
    ]
    if "ffmpeg" not in missing and not _ffmpeg_has_libx264():
        missing.append("libx264")
    return missing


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


def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_number(value) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _has_positive_frame_rate(value) -> bool:
    if value is None:
        return False
    text = str(value).strip()
    if not text:
        return False
    if "/" in text:
        numerator, denominator = text.split("/", 1)
        num = _as_number(numerator.strip())
        den = _as_number(denominator.strip())
        return num is not None and den is not None and den > 0 and num / den > 0
    rate = _as_number(text)
    return rate is not None and rate > 0


def _frame_count(stream: dict) -> float | None:
    if "nb_frames" not in stream:
        return None
    return _as_number(stream.get("nb_frames"))


def _has_frames(stream: dict) -> bool:
    """Whether this is a moving video stream (R4 selection rule).

    A moving stream needs positive duration, a valid positive frame rate,
    and either an unknown frame count or more than one frame. Single-frame
    still tracks (including full-resolution stills carried as video) and
    zero-frame tracks are not moving streams.
    """
    frame_count = _frame_count(stream)
    if frame_count is not None and frame_count <= 1:
        return False
    duration = _as_number(stream.get("duration"))
    if duration is None or duration <= 0:
        return False
    return _has_positive_frame_rate(stream.get("r_frame_rate"))


def _is_attached_pic(stream: dict) -> bool:
    disposition = stream.get("disposition")
    if not isinstance(disposition, dict):
        disposition = {}
    value = disposition.get("attached_pic", stream.get("attached_pic", 0))
    if value in (1, True, "1"):
        return True
    return str(value).strip().lower() in ("true", "yes")


def _select_video_stream(video_streams: list[dict]) -> dict:
    # Prefer regular streams over embedded cover art unless cover art is all
    # that's available.
    candidates = [
        stream for stream in video_streams if not _is_attached_pic(stream)
    ]
    if not candidates:
        candidates = list(video_streams)

    def area_index(stream: dict) -> tuple[int, int]:
        width = max(_as_int(stream.get("width")), 0)
        height = max(_as_int(stream.get("height")), 0)
        index = _as_int(stream.get("index"), 1 << 30)
        return (-(width * height), index)

    # Moving streams always win over single-frame still tracks and empty
    # tracks, regardless of resolution.
    moving = [stream for stream in candidates if _has_frames(stream)]
    if moving:
        return min(moving, key=area_index)

    # No moving stream: prefer tracks that actually carry frames, most
    # frames first, then larger area.
    counted = [
        stream
        for stream in candidates
        if (_frame_count(stream) or 0) > 0
    ]
    if counted:
        return min(
            counted,
            key=lambda stream: (
                -int(_frame_count(stream) or 0),
                *area_index(stream),
            ),
        )

    # No frame count information at all: keep the previous area/index rule.
    return min(candidates, key=area_index)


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
            "format=duration:format_tags=creation_time,location"
            ":stream=codec_type,codec_name,width,height,index,nb_frames,"
            "duration,r_frame_rate"
            ":stream_tags=creation_time,location"
            ":stream_disposition=attached_pic",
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
    video_stream = _select_video_stream(video_streams)
    width = video_stream.get("width")
    height = video_stream.get("height")
    if not width or not height:
        raise VideoError("video stream has no dimensions")
    duration_raw = (payload.get("format") or {}).get("duration")
    try:
        duration_s = float(duration_raw) if duration_raw is not None else None
    except (TypeError, ValueError):
        duration_s = None

    def _creation_time(tags: dict | None) -> str | None:
        for key, value in (tags or {}).items():
            if key.lower() == "creation_time" and value:
                text = str(value).strip()
                if text:
                    return text
        return None

    taken_at = _creation_time((payload.get("format") or {}).get("tags"))
    if taken_at is None:
        for stream in video_streams:
            taken_at = _creation_time(stream.get("tags"))
            if taken_at is not None:
                break

    def _location(*tag_sets: dict | None) -> str | None:
        for tag_set in tag_sets:
            for key, value in (tag_set or {}).items():
                if key.lower() == "location" and value:
                    text = str(value).strip()
                    if text:
                        return text
        return None

    location = _location((payload.get("format") or {}).get("tags"))
    if location is None:
        for stream in video_streams:
            location = _location(stream.get("tags"))
            if location is not None:
                break
    return {
        "duration_s": duration_s,
        "taken_at": taken_at,
        "location": location,
        "width": int(width),
        "height": int(height),
        "video_codec": video_stream.get("codec_name") or "",
        "stream_index": _as_int(video_stream.get("index"), 0),
        "has_audio": any(
            stream.get("codec_type") == "audio" for stream in streams
        ),
    }


def validate_video_file(path: Path) -> dict:
    try:
        return probe_video(path)
    except VideoError as exc:
        raise VideoError(str(exc)) from exc


def transcode_preview(
    src: Path, dst: Path, *, strip_metadata: bool = True
) -> dict:
    """Transcode to an H.264 fit-box preview.

    Default (strip_metadata=True) clears all metadata. With F-2 preserved
    mode only creation_time and location are carried over to the format
    tags; all other container/stream tags stay off the output.
    """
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
        "-map",
        f"0:{info.get('stream_index', 0)}",
    ]
    if info["has_audio"]:
        args += ["-map", "0:a?"]
    args += [
        "-map_metadata",
        "-1",
        "-vf",
        SCALE,
        # 10-bit sources (HDR phone video) must convert before libx264,
        # which is built without 10-bit support in the shipped image.
        "-pix_fmt",
        "yuv420p",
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
    if not strip_metadata:
        if info.get("taken_at"):
            args += ["-metadata", f"creation_time={info['taken_at']}"]
        if info.get("location"):
            args += ["-metadata", f"location={info['location']}"]
    args += ["-movflags", "+faststart", str(dst)]
    result = _run(args)
    if result.returncode != 0 or not dst.is_file() or dst.stat().st_size == 0:
        detail = (result.stderr or "").strip().splitlines()
        message = detail[-1] if detail else "transcode failed"
        raise VideoError(f"ffmpeg transcode failed: {message}")
    return probe_video(dst)


def extract_poster(preview: Path, dst: Path) -> None:
    """Extract the frame at 1s, or the midpoint for clips under 1 second."""
    duration_s = probe_video(preview).get("duration_s")
    if duration_s is not None and 0 < duration_s < POSTER_SECOND:
        candidates = [duration_s / 2]
    else:
        candidates = [POSTER_SECOND]
        if duration_s is not None and duration_s <= POSTER_SECOND + 0.05:
            # Exactly-at-end clips may have no frame at 1.000s.
            candidates.append(duration_s / 2)
    for timestamp in candidates:
        result = _run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{timestamp:.3f}",
                "-i",
                str(preview),
                "-frames:v",
                "1",
                str(dst),
            ],
            timeout=120,
        )
        if (
            result.returncode == 0
            and dst.is_file()
            and dst.stat().st_size > 0
        ):
            return
    raise VideoError("poster frame extraction failed")


def probe_audio(path: Path) -> dict:
    """Probe an uploaded theme-music file and return its duration."""
    if shutil.which("ffprobe") is None:
        raise AudioError("ffprobe not available")
    try:
        result = _run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name",
                "-of",
                "json",
                str(path),
            ],
            timeout=30,
        )
    except VideoError as exc:
        raise AudioError(str(exc)) from exc
    if result.returncode != 0:
        raise AudioError("ffprobe could not read the audio file")
    try:
        payload = json.loads(result.stdout or "{}")
    except (TypeError, json.JSONDecodeError) as exc:
        raise AudioError("ffprobe returned invalid JSON") from exc
    streams = payload.get("streams") or []
    audio_streams = [
        stream for stream in streams if stream.get("codec_type") == "audio"
    ]
    if not audio_streams:
        raise AudioError("no audio stream found")
    raw_duration = (payload.get("format") or {}).get("duration")
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError):
        raise AudioError("audio duration unavailable") from None
    if not math.isfinite(duration) or duration <= 0:
        raise AudioError("audio duration invalid")
    return {
        "duration_s": round(duration, 3),
        "codec": str(audio_streams[0].get("codec_name") or ""),
    }
