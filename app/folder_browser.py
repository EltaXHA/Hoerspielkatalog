from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha1
from pathlib import PureWindowsPath
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Episode, FolderMediaStatus, Series, Track


@dataclass(slots=True)
class FolderSeries:
    name: str
    audio_files: int = 0
    child_folders: set[str] = field(default_factory=set)
    cover_series_id: int | None = None
    episode_numbers: set[int] = field(default_factory=set)


@dataclass(slots=True)
class FolderEntry:
    name: str
    path_key: str
    episode_number: str | None = None
    audio_files: int = 0
    cover_episode_id: int | None = None
    mc: bool = False
    lp: bool = False
    cd: bool = False
    cover_path: str | None = None
    cover_source_url: str | None = None
    embedded_cover_path: str | None = None
    embedded_cover_source: str | None = None
    has_detected_cover: bool = False
    target_directory: str | None = None
    track_paths: list[str] = field(default_factory=list)

    @property
    def has_cover(self) -> bool:
        return bool(self.embedded_cover_path or self.cover_path or self.has_detected_cover)

    @property
    def dom_id(self) -> str:
        return f'entry-{sha1(self.path_key.encode("utf-8")).hexdigest()[:12]}'


@dataclass(slots=True)
class FolderGroup:
    name: str
    audio_files: int = 0
    entries: dict[str, FolderEntry] = field(default_factory=dict)
    cover_episode_id: int | None = None


@dataclass(slots=True)
class FolderSummary:
    entries: int
    with_cover: int
    missing_cover: int
    mc: int
    lp: int
    cd: int


def _relative_parts(path_text: str) -> tuple[str, tuple[str, ...]] | None:
    path = PureWindowsPath(path_text)
    root_index = 1 if path.drive else 0
    if len(path.parts) <= root_index + 1:
        return None
    return path.parts[root_index], tuple(path.parts[root_index + 1:])


def _track_rows(db: Session):
    return db.execute(
        select(Track.original_path, Episode.id, Episode.cover_path,
               Episode.manual_number, Episode.episode_number,
               Series.id, Series.cover_path)
        .join(Episode, Episode.id == Track.episode_id)
        .join(Series, Series.id == Episode.series_id)
    )


def _numbered_parent_folder(relative: tuple[str, ...]) -> int | None:
    """Liest die nächste nummerierte Ordnerebene oberhalb einer Audiodatei."""
    for folder in reversed(relative[:-1]):
        match = re.match(r'^(?:folge\s*)?(\d{1,4})\s*[-_.:]\s*.+$', folder, re.I)
        if match:
            return int(match.group(1))
    return None


def folder_series_overview(db: Session, query: str = '') -> list[FolderSeries]:
    grouped: dict[str, FolderSeries] = {}
    for path_text, _, _, manual_number, detected_number, series_id, series_cover in _track_rows(db):
        parsed = _relative_parts(path_text)
        if not parsed:
            continue
        name, relative = parsed
        item = grouped.setdefault(name.casefold(), FolderSeries(name=name))
        item.audio_files += 1
        number_text = manual_number or detected_number
        if number_text and number_text.strip().isdigit():
            item.episode_numbers.add(int(number_text))
        parent_number = _numbered_parent_folder(relative)
        if parent_number is not None:
            # Der Folgenordner ist verlässlicher als Tracknummern. Beispiel:
            # Folge 15 enthält Dateien 1501, 1502 usw.
            item.episode_numbers.add(parent_number)
        elif not number_text and len(relative) == 1:
            # Direkte Einzeldateien wie "Carrera 01 Carrera am Start.mp3"
            # wurden in älteren Importen ohne Folgennummer gespeichert.
            stem = PureWindowsPath(path_text).stem
            match = re.match(r'^.+?\s+(\d{1,4})\s+.+$', stem)
            if not match:
                # Die Pizzabande kennzeichnet EUROPA mit E01 und die getrennte
                # Schneider-Ton-Fassung mit S01. Nur E gehört zu dieser Referenz.
                match = re.match(r'^.+?\s+-\s+E(\d{1,4})\s+-\s+.+$', stem, re.I)
            if not match:
                # Einige CD-Rips schreiben das Medium direkt hinter die Nummer,
                # z. B. "Hexe Schrumpeldei 001CD - ...".
                match = re.match(r'^.+?\s+(\d{1,4})CD\s+-\s+.+$', stem, re.I)
            if match:
                item.episode_numbers.add(int(match.group(1)))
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
    rows = []
    for row in _track_rows(db):
        parsed = _relative_parts(row[0])
        if parsed and parsed[0].casefold() == series_name.casefold():
            rows.append((row, parsed))
    split_direct_folders = {
        relative[0].casefold() for (row, (_, relative)) in rows
        if len(relative) == 2
        and re.match(r'^\d{1,4}[ab]\s+.+$', PureWindowsPath(row[0]).stem, re.I)
    }
    for (path_text, episode_id, episode_cover, manual_number, detected_number,
         _, _), parsed in rows:
        parsed = _relative_parts(path_text)
        root_name, relative = parsed
        side_match = None
        if len(relative) == 1:
            group_name = 'Dateien direkt im Serienordner'
            entry_name = PureWindowsPath(relative[0]).stem
            path_key = str(PureWindowsPath(root_name, relative[0])).casefold()
            target_directory = str(PureWindowsPath(path_text).parent)
        else:
            group_name = relative[0]
            side_match = (re.match(r'^(\d{1,4})(?:[ab])?\s+(.+)$',
                                   PureWindowsPath(path_text).stem, re.I)
                          if len(relative) == 2
                          and group_name.casefold() in split_direct_folders else None)
            if side_match:
                release_number = side_match.group(1).zfill(2)
                part_title = side_match.group(2).strip()
                entry_name = f'Folge {release_number} · {part_title}'
                path_key = str(PureWindowsPath(
                    root_name, group_name, f'folge {release_number}')).casefold()
            else:
                entry_name = relative[1] if len(relative) > 2 else group_name
                path_parts = relative[:2] if len(relative) > 2 else relative[:1]
                path_key = str(PureWindowsPath(root_name, *path_parts)).casefold()
            target_directory = str(PureWindowsPath(path_text).parent)
        group = grouped.setdefault(group_name.casefold(), FolderGroup(name=group_name))
        group.audio_files += 1
        if group.cover_episode_id is None or episode_cover:
            group.cover_episode_id = episode_id
        entry = group.entries.get(path_key)
        if entry is None:
            status = statuses.get(path_key)
            entry = FolderEntry(
                name=entry_name, path_key=path_key,
                episode_number=manual_number or detected_number,
                cover_episode_id=episode_id,
                mc=bool(status and status.mc), lp=bool(status and status.lp),
                cd=bool(status and status.cd),
                cover_path=status.cover_path if status else None,
                cover_source_url=status.cover_source_url if status else None,
                embedded_cover_path=status.embedded_cover_path if status else None,
                embedded_cover_source=status.embedded_cover_source if status else None,
                has_detected_cover=bool(episode_cover),
                target_directory=target_directory,
            )
            group.entries[path_key] = entry
        elif side_match:
            part_title = side_match.group(2).strip()
            if part_title.casefold() not in entry.name.casefold():
                entry.name += f' / {part_title}'
        if entry.episode_number is None:
            entry.episode_number = manual_number or detected_number
        entry.audio_files += 1
        entry.track_paths.append(path_text)
        if episode_cover:
            entry.cover_episode_id = episode_id
            entry.has_detected_cover = True
    return sorted(grouped.values(), key=lambda item: item.name.casefold())


def find_folder_entry(db: Session, series_name: str, path_key: str) -> FolderEntry | None:
    return next((entry for group in folder_series_detail(db, series_name)
                 for entry in group.entries.values() if entry.path_key == path_key), None)


def summarize_folder_groups(groups: list[FolderGroup]) -> FolderSummary:
    entries = [entry for group in groups for entry in group.entries.values()]
    with_cover = sum(entry.has_cover for entry in entries)
    return FolderSummary(
        entries=len(entries), with_cover=with_cover,
        missing_cover=len(entries) - with_cover,
        mc=sum(entry.mc for entry in entries), lp=sum(entry.lp for entry in entries),
        cd=sum(entry.cd for entry in entries),
    )


def filter_folder_groups(groups: list[FolderGroup], query: str = '', cover: str = '',
                         medium: str = '') -> list[FolderGroup]:
    term = query.strip().casefold()
    filtered: list[FolderGroup] = []
    for group in groups:
        group_matches = bool(term and term in group.name.casefold())
        entries = {}
        for key, entry in group.entries.items():
            if term and not group_matches and term not in entry.name.casefold():
                continue
            if cover == 'missing' and entry.has_cover:
                continue
            if cover == 'present' and not entry.has_cover:
                continue
            if cover == 'individual_missing' and (
                    entry.cover_path or entry.embedded_cover_path):
                continue
            if medium in {'mc', 'lp', 'cd'} and not getattr(entry, medium):
                continue
            if medium.startswith('missing_'):
                missing_medium = medium.removeprefix('missing_')
                if missing_medium in {'mc', 'lp', 'cd'} and getattr(entry, missing_medium):
                    continue
            entries[key] = entry
        if entries:
            filtered.append(FolderGroup(
                name=group.name,
                audio_files=sum(entry.audio_files for entry in entries.values()),
                entries=entries,
                cover_episode_id=group.cover_episode_id,
            ))
    return filtered
