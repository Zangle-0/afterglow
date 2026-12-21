# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Identifiers, passcode hashing and signed cookies.

There is no account system. The host authenticates with a single
admin password from the environment; guests optionally use a
per-event passcode. Cookies are HMAC-signed so no server-side
session store is needed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

ADMIN_COOKIE = "pa_admin"
GUEST_SECRET_FILENAME = ".guest_cookie_secret"

# ~128 bits of entropy: event ids must not be enumerable.
EVENT_ID_BYTES = 16

_PBKDF2_ROUNDS = 210_000


def new_event_id() -> str:
    return secrets.token_urlsafe(EVENT_ID_BYTES)


def hash_passcode(passcode: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", passcode.encode("utf-8"), salt, _PBKDF2_ROUNDS
    )
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ROUNDS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_passcode(passcode: str, stored: str | None) -> bool:
    if not stored:
        return False
    try:
        scheme, rounds_s, salt_b64, digest_b64 = stored.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        rounds = int(rounds_s)
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(digest_b64)
    except (ValueError, TypeError):
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", passcode.encode("utf-8"), salt, rounds
    )
    return hmac.compare_digest(candidate, expected)


def _sign(secret: str, message: str) -> str:
    mac = hmac.new(
        secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    )
    return mac.hexdigest()


def _cookie_expiry(days: int, now: float | None) -> int:
    base = int(time.time() if now is None else now)
    return base + int(days) * 86400


def _cookie_value(
    secret: str, purpose: str, binding: str, expires_at: int
) -> str:
    expiry = int(expires_at)
    payload = f"afterglow-{purpose}-v2:{binding}:{expiry}" if binding else (
        f"afterglow-{purpose}-v2:{expiry}"
    )
    return f"v2.{expiry}.{_sign(secret, payload)}"


def _valid_cookie(
    secret: str,
    purpose: str,
    binding: str,
    cookie_value: str | None,
    now: float | None,
) -> bool:
    if not secret or not cookie_value:
        return False
    parts = cookie_value.split(".")
    if len(parts) != 3 or parts[0] != "v2":
        return False
    try:
        expiry = int(parts[1])
    except (TypeError, ValueError):
        return False
    current = time.time() if now is None else now
    if expiry <= current:
        return False
    expected = _cookie_value(secret, purpose, binding, expiry).split(".", 2)[2]
    return hmac.compare_digest(parts[2], expected)


def admin_cookie_value(
    admin_password: str,
    expires_at: int | None = None,
    *,
    days: int = 30,
    now: float | None = None,
) -> str:
    expiry = (
        int(expires_at)
        if expires_at is not None
        else _cookie_expiry(days, now)
    )
    return _cookie_value(admin_password, "admin", "", expiry)


def is_admin_cookie(
    admin_password: str,
    cookie_value: str | None,
    *,
    now: float | None = None,
) -> bool:
    return _valid_cookie(
        admin_password, "admin", "", cookie_value, now
    )


def event_cookie_name(event_id: str) -> str:
    return f"pa_ev_{event_id}"


def event_cookie_value(
    admin_password: str,
    event_id: str,
    passcode_hash: str,
    expires_at: int | None = None,
    *,
    days: int = 30,
    now: float | None = None,
) -> str:
    # Bind the cookie to the current passcode hash so changing the
    # passcode invalidates previously issued cookies. v2 also binds
    # expiry and purpose.
    expiry = (
        int(expires_at)
        if expires_at is not None
        else _cookie_expiry(days, now)
    )
    return _cookie_value(
        admin_password,
        "event",
        f"{event_id}:{passcode_hash}",
        expiry,
    )


def is_event_cookie(
    admin_password: str,
    event_id: str,
    passcode_hash: str | None,
    cookie_value: str | None,
    *,
    now: float | None = None,
) -> bool:
    if not passcode_hash:
        return False
    return _valid_cookie(
        admin_password,
        "event",
        f"{event_id}:{passcode_hash}",
        cookie_value,
        now,
    )


def guest_cookie_name(event_id: str) -> str:
    return f"pa_guest_{event_id}"


def load_or_create_guest_secret(config_dir: Path) -> str:
    """Return a persistent random secret for guest identity cookies.

    Stored under CONFIG_DIR/.guest_cookie_secret so guest likes stay
    consistent when ADMIN_PASSWORD is unset or rotated.
    """
    config_dir.mkdir(parents=True, exist_ok=True)
    secret_path = config_dir / GUEST_SECRET_FILENAME
    try:
        existing = secret_path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except FileNotFoundError:
        pass
    candidate = secrets.token_urlsafe(32)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(str(secret_path), flags, 0o600)
        try:
            os.write(fd, candidate.encode("ascii"))
        finally:
            os.close(fd)
        try:
            os.chmod(secret_path, 0o600)
        except OSError:
            pass
        return candidate
    except FileExistsError:
        existing = secret_path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
        # Empty existing file: replace atomically.
        tmp = config_dir / f".guest_cookie_secret.{secrets.token_hex(6)}.tmp"
        fd = os.open(str(tmp), flags, 0o600)
        try:
            os.write(fd, candidate.encode("ascii"))
        finally:
            os.close(fd)
        os.replace(tmp, secret_path)
        return candidate


def new_guest_key() -> str:
    return secrets.token_urlsafe(16)


def guest_cookie_value(
    admin_password: str,
    event_id: str,
    guest_key: str,
    expires_at: int | None = None,
    *,
    days: int = 30,
    now: float | None = None,
) -> str:
    expiry = (
        int(expires_at)
        if expires_at is not None
        else _cookie_expiry(days, now)
    )
    payload = (
        f"afterglow-guest-v2:{event_id}:{guest_key}:{expiry}"
    )
    return f"v2.{expiry}.{guest_key}.{_sign(admin_password, payload)}"


def guest_key_from_cookie(
    admin_password: str,
    event_id: str,
    cookie_value: str | None,
    *,
    now: float | None = None,
) -> str | None:
    if not admin_password or not cookie_value:
        return None
    parts = cookie_value.split(".")
    if len(parts) != 4 or parts[0] != "v2":
        return None
    try:
        expiry = int(parts[1])
    except (TypeError, ValueError):
        return None
    guest_key = parts[2]
    if not guest_key or len(guest_key) > 128:
        return None
    current = time.time() if now is None else now
    if expiry <= current:
        return None
    payload = f"afterglow-guest-v2:{event_id}:{guest_key}:{expiry}"
    if not hmac.compare_digest(parts[3], _sign(admin_password, payload)):
        return None
    return guest_key
