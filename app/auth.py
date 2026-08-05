from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from hashlib import pbkdf2_hmac
import hmac
import os
import secrets

from sqlalchemy.orm import Session

from .models import AppSetting


AUTH_USERNAME_KEY = "auth_username"
AUTH_PASSWORD_KEY = "auth_password_hash"
AUTH_SECRET_KEY = "auth_session_secret"
SESSION_COOKIE = "hoerspielarchiv_session"
PASSWORD_ITERATIONS = 600_000
SESSION_DAYS = 30


def is_access_configured(db: Session) -> bool:
    setting = db.get(AppSetting, AUTH_PASSWORD_KEY)
    return bool(setting and setting.value)


def configure_access(db: Session, username: str, password: str) -> str:
    username = username.strip()
    if len(username) < 3:
        raise ValueError("Der Benutzername muss mindestens 3 Zeichen lang sein.")
    if len(password) < 12:
        raise ValueError("Das Passwort muss mindestens 12 Zeichen lang sein.")
    salt = secrets.token_bytes(16)
    digest = pbkdf2_hmac("sha256", password.encode("utf-8"), salt,
                         PASSWORD_ITERATIONS)
    password_value = "$".join((
        "pbkdf2_sha256", str(PASSWORD_ITERATIONS),
        _encode(salt), _encode(digest),
    ))
    _set(db, AUTH_USERNAME_KEY, username)
    _set(db, AUTH_PASSWORD_KEY, password_value)
    # Bei jeder Änderung des Zugangs alle vorhandenen Sitzungen ungültig machen.
    _set(db, AUTH_SECRET_KEY, secrets.token_urlsafe(48))
    db.commit()
    return username


def verify_credentials(db: Session, username: str, password: str) -> bool:
    stored_user = db.get(AppSetting, AUTH_USERNAME_KEY)
    stored_password = db.get(AppSetting, AUTH_PASSWORD_KEY)
    if not stored_user or not stored_password:
        return False
    try:
        algorithm, iterations, salt, expected = stored_password.value.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        actual = pbkdf2_hmac("sha256", password.encode("utf-8"), _decode(salt),
                             int(iterations))
    except (TypeError, ValueError):
        return False
    return (hmac.compare_digest(stored_user.value, username.strip())
            and hmac.compare_digest(actual, _decode(expected)))


def create_session(db: Session, username: str) -> str:
    expires = int((datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).timestamp())
    payload = f"{username}|{expires}".encode("utf-8")
    signature = hmac.new(_secret(db), payload, "sha256").digest()
    return f"{_encode(payload)}.{_encode(signature)}"


def verify_session(db: Session, token: str | None) -> bool:
    if not token:
        return False
    try:
        payload_text, signature_text = token.split(".", 1)
        payload = _decode(payload_text)
        expected = hmac.new(_secret(db), payload, "sha256").digest()
        if not hmac.compare_digest(expected, _decode(signature_text)):
            return False
        username, expires = payload.decode("utf-8").rsplit("|", 1)
        stored_user = db.get(AppSetting, AUTH_USERNAME_KEY)
        return bool(stored_user and hmac.compare_digest(stored_user.value, username)
                    and int(expires) > int(datetime.now(timezone.utc).timestamp()))
    except (UnicodeDecodeError, ValueError):
        return False


def cookie_secure() -> bool:
    return os.getenv("HOERSPIELARCHIV_SECURE_COOKIE", "false").casefold() in {
        "1", "true", "yes", "on",
    }


def _secret(db: Session) -> bytes:
    setting = db.get(AppSetting, AUTH_SECRET_KEY)
    return setting.value.encode("utf-8") if setting else b""


def _set(db: Session, key: str, value: str) -> None:
    setting = db.get(AppSetting, key)
    if setting:
        setting.value = value
    else:
        db.add(AppSetting(key=key, value=value))


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
