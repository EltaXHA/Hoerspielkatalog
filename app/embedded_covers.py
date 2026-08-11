from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from mutagen import MutagenError
from mutagen.id3 import APIC, ID3, ID3NoHeaderError
from sqlalchemy.orm import Session

from .folder_browser import folder_series_detail
from .models import FolderMediaStatus
from .settings import get_collection_root, resolve_collection_path


MAX_COVER_BYTES = 10 * 1024 * 1024
SUPPORTED_MIME_TYPES = {
    'image/jpeg': '.jpg',
    'image/jpg': '.jpg',
    'image/png': '.png',
    'image/webp': '.webp',
}


@dataclass(frozen=True, slots=True)
class EmbeddedCover:
    data: bytes
    mime_type: str
    extension: str


def read_embedded_cover(audio_path: Path) -> EmbeddedCover | None:
    """Read the preferred embedded ID3 picture without changing the audio file."""
    try:
        tags = ID3(audio_path)
    except (ID3NoHeaderError, MutagenError, OSError, ValueError):
        return None
    pictures = [frame for frame in tags.values() if isinstance(frame, APIC)]
    pictures.sort(key=lambda frame: frame.type != 3)
    for picture in pictures:
        mime_type = (picture.mime or '').casefold()
        extension = SUPPORTED_MIME_TYPES.get(mime_type)
        data = bytes(picture.data)
        if extension and data and len(data) <= MAX_COVER_BYTES:
            return EmbeddedCover(data=data, mime_type=mime_type, extension=extension)
    return None


def refresh_embedded_covers(db: Session, series_name: str, cache_dir: Path) -> int:
    """Extract one suitable ID3 cover per visible folder entry into the private cache."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    collection_root = get_collection_root(db)
    found = 0
    for group in folder_series_detail(db, series_name):
        for entry in group.entries.values():
            selected = None
            source_path = None
            for path_text in entry.track_paths:
                path = resolve_collection_path(path_text, collection_root)
                if path is None or path.suffix.casefold() != '.mp3':
                    continue
                selected = read_embedded_cover(path)
                if selected:
                    source_path = path_text
                    break
            if not selected or not source_path:
                continue
            digest = sha256(
                entry.path_key.encode('utf-8') + b'\0' + selected.data
            ).hexdigest()[:24]
            target = cache_dir / f'{digest}{selected.extension}'
            if not target.exists():
                target.write_bytes(selected.data)
            status = db.get(FolderMediaStatus, entry.path_key)
            if status is None:
                status = FolderMediaStatus(path_key=entry.path_key)
                db.add(status)
            status.embedded_cover_path = str(target)
            status.embedded_cover_source = source_path
            found += 1
    db.commit()
    return found
