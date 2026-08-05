from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PureWindowsPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Episode, FolderMediaStatus, Series, Track


@dataclass(slots=True)
class FolderSeries:
    name: str
    audio_files: int = 0
    child_folders: set[str] = field(default_factory=set)
    cover_series_id: int | None = None


@dataclass(slots=True)
class FolderEntry:
    name: str
    path_key: str
    audio_files: int = 0
    cover_episode_id: int | None = None
    mc: bool = False
    lp: bool = False
    cd: bool = False
    cover_path: str | None = None
    cover_source_url: str | None = None
    has_detected_cover: bool = False


@dataclass(slots=True)
class FolderGroup:
    name: str
    audio_files: int = 0
    entries: dict[str, FolderEntry] = field(default_factory=dict)
    cover_episode_id: int | None = None


def _relative_parts(path_text: str) -> tuple[str, tuple[str, ...]] | None:
    path = PureWindowsPath(path_text)
    root_index = 1 if path.drive else 0
    if len(path.parts) <= root_index + 1:
        return None
    return path.parts[root_index], tuple(path.parts[root_index + 1:])


def _track_rows(db: Session):
    return db.execute(
        select(Track.original_path, Episode.id, Episode.cover_path,
               Series.id, Series.cover_path)
        .join(Episode, Episode.id == Track.episode_id)
        .join(Series, Series.id == Episode.series_id)
    )


def folder_series_overview(db: Session, query: str = '') -> list[FolderSeries]:
    grouped: dict[str, FolderSeries] = {}
    for path_text, _, _, series_id, series_cover in _track_rows(db):
        parsed = _relative_parts(path_text)
        if not parsed:
            continue
        name, relative = parsed
        item = grouped.setdefault(name.casefold(), FolderSeries(name=name))
        item.audio_files += 1
        if len(relative) > 1:
            item.child_folders.add(relative[0])
        if item.cover_series_id is None or series_cover:
            item.cover_series_id = series_id
    term = query.strip().casefold()
    rows = [item for item in grouped.values() if not term or term in item.name.casefold()]
    return sorted(rows, key=lambda item: item.name.casefold())


def folder_series_detail(db: Session, series_name: str) -> list[FolderGroup]:
    grouped: dict[str, FolderGroup] = {}
    statuses = {item.path_key: item for item in db.scalars(select(FolderMediaStatus))}
    for path_text, episode_id, episode_cover, _, _ in _track_rows(db):
        parsed = _relative_parts(path_text)
        if not parsed or parsed[0].casefold() != series_name.casefold():
            continue
        root_name, relative = parsed
        if len(relative) == 1:
            group_name = 'Dateien direkt im Serienordner'
            entry_name = PureWindowsPath(relative[0]).stem
            path_key = str(PureWindowsPath(root_name, relative[0])).casefold()
        else:
            group_name = relative[0]
            entry_name = relative[1] if len(relative) > 2 else group_name
            path_parts = relative[:2] if len(relative) > 2 else relative[:1]
            path_key = str(PureWindowsPath(root_name, *path_parts)).casefold()
        group = grouped.setdefault(group_name.casefold(), FolderGroup(name=group_name))
        group.audio_files += 1
        if group.cover_episode_id is None or episode_cover:
            group.cover_episode_id = episode_id
        entry = group.entries.get(path_key)
        if entry is None:
            status = statuses.get(path_key)
            entry = FolderEntry(
                name=entry_name, path_key=path_key, cover_episode_id=episode_id,
                mc=bool(status and status.mc), lp=bool(status and status.lp),
                cd=bool(status and status.cd),
                cover_path=status.cover_path if status else None,
                cover_source_url=status.cover_source_url if status else None,
                has_detected_cover=bool(episode_cover),
            )
            group.entries[path_key] = entry
        entry.audio_files += 1
        if episode_cover:
            entry.cover_episode_id = episode_id
            entry.has_detected_cover = True
    return sorted(grouped.values(), key=lambda item: item.name.casefold())


def find_folder_entry(db: Session, series_name: str, path_key: str) -> FolderEntry | None:
    return next((entry for group in folder_series_detail(db, series_name)
                 for entry in group.entries.values() if entry.path_key == path_key), None)
