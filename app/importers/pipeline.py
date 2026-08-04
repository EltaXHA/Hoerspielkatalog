from dataclasses import dataclass
from pathlib import PureWindowsPath

from sqlalchemy.orm import Session

from ..models import ImportRun
from ..parser import decode_directory_list, find_covers, parse_audio_path
from .learning_rules import apply_learning_rules
from .releases import get_or_create_release
from .series import get_or_create_series
from .tracks import add_track, track_exists


@dataclass(slots=True)
class ImportResult:
    encoding: str
    imported: int
    skipped: int
    series_count: int
    episode_count: int
    cover_count: int


def import_directory_listing(db: Session, raw: bytes, filename: str | None = None) -> ImportResult:
    text, encoding = decode_directory_list(raw)
    lines = text.splitlines()
    series_covers, folder_covers = find_covers(lines)
    imported = skipped = created_releases = 0
    touched_series: set[int] = set()
    for line in lines:
        parsed = parse_audio_path(line)
        if parsed is None:
            continue
        if track_exists(db, parsed.original_path):
            skipped += 1
            continue
        parsed.series_name = apply_learning_rules(db, parsed.series_name, "series_name")
        series = get_or_create_series(db, parsed, series_covers.get(parsed.series_name))
        folder = str(PureWindowsPath(parsed.original_path).parent).casefold()
        release, created = get_or_create_release(db, series.id, parsed, folder_covers.get(folder))
        created_releases += int(created)
        add_track(db, release.id, parsed)
        touched_series.add(series.id)
        imported += 1
    db.add(ImportRun(filename=filename, encoding=encoding, imported_tracks=imported,
                     skipped_tracks=skipped, created_episodes=created_releases,
                     detected_covers=len(series_covers) + len(folder_covers)))
    db.commit()
    return ImportResult(encoding, imported, skipped, len(touched_series), created_releases,
                        len(series_covers) + len(folder_covers))
