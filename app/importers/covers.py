from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..models import Episode, Series
from ..parser import _metadata_from_series_folder, cover_name_rank
from ..settings import resolve_collection_path


def _best_cover(directory: Path, cache: dict[str, Path | None]) -> Path | None:
    key = str(directory).casefold()
    if key in cache:
        return cache[key]
    try:
        candidates = [
            (rank, item.name.casefold(), item)
            for item in directory.iterdir() if item.is_file()
            if (rank := cover_name_rank(item.name)) is not None
        ]
    except OSError:
        candidates = []
    cache[key] = min(candidates, default=(0, '', None))[2]
    return cache[key]


def _episode_cover(episode: Episode, series_dir: Path, collection_root: str,
                   cache: dict[str, Path | None]) -> Path | None:
    choices: list[tuple[int, Path]] = []
    series_key = str(series_dir).casefold()
    for track in episode.tracks:
        resolved = resolve_collection_path(track.original_path, collection_root)
        if resolved is None:
            continue
        directory = resolved.parent
        distance = 0
        while str(directory).casefold().startswith(series_key):
            candidate = _best_cover(directory, cache)
            if candidate:
                choices.append((distance, candidate))
                break
            if str(directory).casefold() == series_key:
                break
            directory = directory.parent
            distance += 1
    return min(choices, key=lambda item: (item[0], str(item[1]).casefold()))[1] if choices else None


def refresh_cover_paths(db: Session, collection_root: str = "Z:\\") -> int:
    root = Path(collection_root)
    if not root.is_dir():
        return 0
    updated = 0
    cache: dict[str, Path | None] = {}
    by_name = {item.name.casefold(): item for item in db.scalars(
        select(Series).options(selectinload(Series.episodes).selectinload(Episode.tracks))
    ).all()}
    try:
        series_directories = [item for item in root.iterdir() if item.is_dir()]
    except OSError:
        return 0
    for series_dir in series_directories:
        clean_name, _, _ = _metadata_from_series_folder(series_dir.name)
        series = by_name.get(clean_name.casefold())
        if not series:
            continue
        series_candidate = _best_cover(series_dir, cache)
        if series_candidate and series.cover_path != str(series_candidate):
            series.cover_path = str(series_candidate)
            updated += 1
        for episode in series.episodes:
            candidate = _episode_cover(episode, series_dir, collection_root, cache)
            if candidate and episode.cover_path != str(candidate):
                episode.cover_path = str(candidate)
                updated += 1
    db.commit()
    return updated
