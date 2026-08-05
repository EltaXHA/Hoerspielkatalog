from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PureWindowsPath

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .models import Episode, Series


VOLUME_SUFFIX = re.compile(
    r"\s*[-_,]?\s*ultimative\s+sammlung\s+volume\s+\d+\s*$",
    re.IGNORECASE,
)
EPISODE_FOLDER_MARKER = re.compile(r'\b(?:folge|fall|band)\s*\d+', re.IGNORECASE)


@dataclass(slots=True)
class CollectionGroup:
    target_name: str
    episode_ids: list[int]
    track_count: int
    volume_folders: list[str]


@dataclass(slots=True)
class CollectionProposal:
    source_id: int
    source_name: str
    groups: list[CollectionGroup]
    unresolved_episodes: int

    @property
    def movable_episodes(self) -> int:
        return sum(len(group.episode_ids) for group in self.groups)


def collection_name_from_folder(folder_name: str) -> str | None:
    """Liefert nur bei einem ausdrücklich benannten Sammlungs-Volume eine Unterserie."""
    if not VOLUME_SUFFIX.search(folder_name):
        return None
    name = VOLUME_SUFFIX.sub("", folder_name).strip(" -_,")
    return re.sub(r"\s+", " ", name) or None


def _comparable_name(value: str) -> str:
    value = value.casefold().replace('capitain', 'captain')
    return re.sub(r'[^a-z0-9äöüß]+', ' ', value).strip()


def _track_collection_folder(path_text: str, source_name: str) -> tuple[str, str] | None:
    path = PureWindowsPath(path_text)
    root_index = 1 if path.drive else 0
    if len(path.parts) <= root_index + 2:
        return None
    folder = path.parts[root_index + 1]
    target = collection_name_from_folder(folder)
    if target is None:
        # Benannte Unterreihen liegen eine Ebene über ihren Folgenordnern. Der
        # gemeinsame Serienanfang verhindert, dass normale Folgenordner zu
        # eigenen Serien werden. Häufiger Schreibfehler Capitain/Captain ist
        # für den Vergleich gleichwertig, der echte Ordnername bleibt erhalten.
        nested_below_folder = len(path.parts) > root_index + 3
        source_key = _comparable_name(source_name)
        folder_key = _comparable_name(folder)
        if (nested_below_folder and source_key and folder_key.startswith(source_key)
                and not EPISODE_FOLDER_MARKER.search(folder)):
            target = re.sub(r'\s+', ' ', folder).strip(' -_,')
    return (target, folder) if target else None


def analyze_series_collections(db: Session) -> list[CollectionProposal]:
    series_items = db.scalars(
        select(Series)
        .options(selectinload(Series.episodes).selectinload(Episode.tracks))
        .order_by(Series.name.collate("NOCASE"))
    ).all()
    proposals: list[CollectionProposal] = []
    for series in series_items:
        grouped: dict[str, dict] = {}
        recognized_targets: set[str] = set()
        unresolved = 0
        for episode in series.episodes:
            parsed_locations = [_track_collection_folder(track.original_path, series.name)
                                for track in episode.tracks]
            if not parsed_locations or any(item is None for item in parsed_locations):
                unresolved += 1
                continue
            locations = set(parsed_locations)
            targets = {item[0].casefold() for item in locations}
            if len(targets) != 1:
                unresolved += 1
                continue
            target_name = next(iter(locations))[0]
            recognized_targets.add(target_name.casefold())
            if target_name.casefold() == series.name.casefold():
                unresolved += 1
                continue
            matching_locations = [item for item in locations
                                  if item[0].casefold() == target_name.casefold()]
            entry = grouped.setdefault(target_name.casefold(), {
                "target_name": target_name,
                "episode_ids": [],
                "track_count": 0,
                "volume_folders": set(),
            })
            entry["episode_ids"].append(episode.id)
            entry["track_count"] += len(episode.tracks)
            entry["volume_folders"].update(item[1] for item in matching_locations)

        # Erst mehrere unterschiedliche Unterreihen machen den aktuellen Ordner
        # eindeutig zu einem Sammelcontainer. So bleiben normale Serien unangetastet.
        if len(recognized_targets) < 2 or not grouped:
            continue
        groups = [CollectionGroup(
            target_name=item["target_name"],
            episode_ids=sorted(item["episode_ids"]),
            track_count=item["track_count"],
            volume_folders=sorted(item["volume_folders"], key=str.casefold),
        ) for item in grouped.values()]
        groups.sort(key=lambda item: item.target_name.casefold())
        proposals.append(CollectionProposal(series.id, series.name, groups, unresolved))
    return proposals
