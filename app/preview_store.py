from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import uuid4

MAX_UPLOAD_BYTES = 100 * 1024 * 1024
PREVIEW_LIFETIME = timedelta(minutes=30)


@dataclass(slots=True)
class PendingImport:
    raw: bytes
    filename: str | None
    created_at: datetime


class PreviewStore:
    """Kurzlebiger, prozesslokaler Speicher; private Listen landen weder in DB noch auf Platte."""

    def __init__(self) -> None:
        self._items: dict[str, PendingImport] = {}
        self._lock = Lock()

    def put(self, raw: bytes, filename: str | None) -> str:
        if not raw:
            raise ValueError("Die ausgewählte Datei ist leer.")
        if len(raw) > MAX_UPLOAD_BYTES:
            raise ValueError("Die Datei ist größer als 100 MB.")
        token = uuid4().hex
        now = datetime.now(timezone.utc)
        with self._lock:
            self._purge(now)
            self._items[token] = PendingImport(raw=raw, filename=filename, created_at=now)
        return token

    def pop(self, token: str) -> PendingImport | None:
        now = datetime.now(timezone.utc)
        with self._lock:
            self._purge(now)
            return self._items.pop(token, None)

    def discard(self, token: str) -> None:
        with self._lock:
            self._items.pop(token, None)

    def _purge(self, now: datetime) -> None:
        expired = [key for key, item in self._items.items()
                   if now - item.created_at > PREVIEW_LIFETIME]
        for key in expired:
            del self._items[key]


preview_store = PreviewStore()
