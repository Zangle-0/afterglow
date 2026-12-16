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

ADMIN_COOKIE = "pa_admin"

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


def admin_cookie_value(admin_password: str) -> str:
    return _sign(admin_password, "afterglow-admin-v1")


def is_admin_cookie(admin_password: str, cookie_value: str | None) -> bool:
    if not admin_password or not cookie_value:
        return False
    return hmac.compare_digest(
        cookie_value, admin_cookie_value(admin_password)
    )


def event_cookie_name(event_id: str) -> str:
    return f"pa_ev_{event_id}"


def event_cookie_value(admin_password: str, event_id: str, passcode_hash: str) -> str:
    # Bind the cookie to the current passcode hash so changing the
    # passcode invalidates previously issued cookies.
    return _sign(admin_password, f"afterglow-event-v1:{event_id}:{passcode_hash}")


def is_event_cookie(
    admin_password: str,
    event_id: str,
    passcode_hash: str | None,
    cookie_value: str | None,
) -> bool:
    if not passcode_hash or not cookie_value:
        return False
    return hmac.compare_digest(
        cookie_value, event_cookie_value(admin_password, event_id, passcode_hash)
    )
