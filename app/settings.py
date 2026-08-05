from __future__ import annotations

import os
from pathlib import PureWindowsPath

from sqlalchemy.orm import Session

from .models import AppSetting

COLLECTION_ROOT_KEY = "collection_root"
DISCOGS_TOKEN_KEY = "discogs_token"
DEFAULT_COLLECTION_ROOT = os.getenv("HOERSPIELARCHIV_COLLECTION_ROOT", "Z:\\")


def normalize_collection_root(value: str) -> str:
    cleaned = value.strip().strip('"')
    path = PureWindowsPath(cleaned)
    if not cleaned or not path.is_absolute():
        raise ValueError("Bitte einen absoluten Windows-Pfad angeben, z. B. Z:\\Hoerspiele.")
    return str(path)


def get_collection_root(db: Session) -> str:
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
    try:
        path = PureWindowsPath(path_text)
        root = PureWindowsPath(root_text)
        path_parts = tuple(part.casefold() for part in path.parts)
        root_parts = tuple(part.casefold() for part in root.parts)
        return path.is_absolute() and path_parts[:len(root_parts)] == root_parts
    except (OSError, ValueError):
        return False
