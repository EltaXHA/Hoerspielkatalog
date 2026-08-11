from __future__ import annotations

import os
from pathlib import Path, PurePosixPath, PureWindowsPath

from sqlalchemy.orm import Session

from .models import AppSetting

COLLECTION_ROOT_KEY = "collection_root"
DISCOGS_TOKEN_KEY = "discogs_token"
DEFAULT_COLLECTION_ROOT = os.getenv("HOERSPIELARCHIV_COLLECTION_ROOT", "Z:\\")
LEGACY_COLLECTION_ROOT = os.getenv("HOERSPIELARCHIV_LEGACY_COLLECTION_ROOT", "Z:\\")


def normalize_collection_root(value: str) -> str:
    cleaned = value.strip().strip('"')
    windows_path = PureWindowsPath(cleaned)
    posix_path = PurePosixPath(cleaned)
    native_path = Path(cleaned)
    if not cleaned or not (
            windows_path.is_absolute() or posix_path.is_absolute() or native_path.is_absolute()):
        raise ValueError(
            "Bitte einen absoluten Pfad angeben, z. B. Z:\\Hoerspiele oder /collection.")
    if windows_path.is_absolute():
        return str(windows_path)
    return str(posix_path) if posix_path.is_absolute() else str(native_path)


def get_collection_root(db: Session) -> str:
    if os.getenv("HOERSPIELARCHIV_COLLECTION_ROOT"):
        return normalize_collection_root(DEFAULT_COLLECTION_ROOT)
    setting = db.get(AppSetting, COLLECTION_ROOT_KEY)
    return setting.value if setting else normalize_collection_root(DEFAULT_COLLECTION_ROOT)


def set_collection_root(db: Session, value: str) -> str:
    normalized = normalize_collection_root(value)
    setting = db.get(AppSetting, COLLECTION_ROOT_KEY)
    if setting:
        setting.value = normalized
    else:
        db.add(AppSetting(key=COLLECTION_ROOT_KEY, value=normalized))
    db.commit()
    return normalized


def get_discogs_token(db: Session) -> str | None:
    setting = db.get(AppSetting, DISCOGS_TOKEN_KEY)
    return setting.value if setting and setting.value.strip() else None


def set_discogs_token(db: Session, value: str) -> None:
    token = value.strip()
    if not token:
        raise ValueError('Bitte einen Discogs-Zugangsschlüssel eingeben.')
    setting = db.get(AppSetting, DISCOGS_TOKEN_KEY)
    if setting:
        setting.value = token
    else:
        db.add(AppSetting(key=DISCOGS_TOKEN_KEY, value=token))
    db.commit()


def is_within_collection(path_text: str, root_text: str) -> bool:
    if _is_within(path_text, root_text):
        return True
    if (PurePosixPath(root_text).is_absolute()
            and PureWindowsPath(path_text).is_absolute()):
        return _is_within(path_text, LEGACY_COLLECTION_ROOT)
    return False


def _is_within(path_text: str, root_text: str) -> bool:
    try:
        if PureWindowsPath(root_text).is_absolute():
            path = PureWindowsPath(path_text)
            root = PureWindowsPath(root_text)
        elif PurePosixPath(root_text).is_absolute():
            path = PurePosixPath(path_text)
            root = PurePosixPath(root_text)
        else:
            path = Path(path_text)
            root = Path(root_text)
        path_parts = tuple(part.casefold() for part in path.parts)
        root_parts = tuple(part.casefold() for part in root.parts)
        return path.is_absolute() and path_parts[:len(root_parts)] == root_parts
    except (OSError, ValueError):
        return False


def resolve_collection_path(path_text: str, root_text: str) -> Path | None:
    """Map legacy Windows database paths to the mounted NAS collection root."""
    if not is_within_collection(path_text, root_text):
        return None
    native = Path(path_text)
    if (native.is_absolute() or PurePosixPath(path_text).is_absolute()) and _is_within(
            path_text, root_text):
        return native
    windows_path = PureWindowsPath(path_text)
    legacy_root = PureWindowsPath(LEGACY_COLLECTION_ROOT)
    try:
        relative = windows_path.relative_to(legacy_root)
    except ValueError:
        return None
    return Path(root_text, *relative.parts)
