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


@dataclass(slots=True)
class PreviewItem:
    path: str
    series_name: str
    episode_number: str | None
    episode_title: str
    confidence: int
    status: str
    already_imported: bool


@dataclass(slots=True)
class ImportPreview:
    encoding: str
    audio_count: int
    importable_count: int
    skipped_count: int
    series_count: int
    episode_count: int
    review_count: int
    cover_count: int
    items: list[PreviewItem]


def _apply_rules(db: Session, parsed) -> None:
    parsed.series_name = apply_learning_rules(db, parsed.series_name, "series_name")
    parsed.episode_title = apply_learning_rules(db, parsed.episode_title, "episode_title")


def preview_directory_listing(db: Session, raw: bytes, item_limit: int = 200) -> ImportPreview:
    """Analysiert einen Import vollständig, ohne die Datenbank zu verändern."""
    text, encoding = decode_directory_list(raw)
    lines = text.splitlines()
    series_covers, folder_covers = find_covers(lines)
    items: list[PreviewItem] = []
    audio_count = skipped = review_count = 0
    series_names: set[str] = set()
    episode_keys: set[tuple[str, str]] = set()
    for line in lines:
        parsed = parse_audio_path(line)
        if parsed is None:
            continue
        audio_count += 1
        _apply_rules(db, parsed)
        exists = track_exists(db, parsed.original_path)
        skipped += int(exists)
        review_count += int(not exists and parsed.recognition_status == "review")
        if not exists:
            series_names.add(parsed.series_name.casefold())
            episode_keys.add((parsed.series_name.casefold(), parsed.episode_key))
        if len(items) < item_limit:
            items.append(PreviewItem(
                path=parsed.original_path,
                series_name=parsed.series_name,
                episode_number=parsed.episode_number,
                episode_title=parsed.episode_title,
                confidence=parsed.confidence,
                status=parsed.recognition_status,
                already_imported=exists,
            ))
    return ImportPreview(
        encoding=encoding,
        audio_count=audio_count,
        importable_count=audio_count - skipped,
        skipped_count=skipped,
        series_count=len(series_names),
        episode_count=len(episode_keys),
        review_count=review_count,
        cover_count=len(series_covers) + len(folder_covers),
        items=items,
    )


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
        _apply_rules(db, parsed)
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
